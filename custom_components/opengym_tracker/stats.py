"""Turn an openGym state document into numbers Home Assistant can show.

Everything here is pure Python (no Home Assistant imports) so it is easy to
test. The openGym state format is documented as "representative, not
enforced", so every field is read defensively.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

from .const import KG_PER_LB

# openGym's own streak badges are at these week counts.
FREEZE_EVERY_WEEKS = 4
# Ignore obviously broken durations (a workout left open overnight, clock skew).
MAX_WORKOUT_MINUTES = 6 * 60


def _num(value: Any) -> float | None:
    """Return value as a float, or None if it is not a number."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _parse_day(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _ms_to_dt(value: Any, tz: tzinfo) -> datetime | None:
    ms = _num(value)
    if ms is None or ms <= 0:
        return None
    try:
        return datetime.fromtimestamp(ms / 1000, tz)
    except (OverflowError, OSError, ValueError):
        return None


def _removed_ids(state: dict[str, Any], key: str) -> set[str]:
    """Return ids that the state marks as removed from list `key`.

    openGym keeps tombstones as {"deleted": {"workouts": {<id>: ms}}}; a
    negative stamp means the entry was added back after a removal.
    """
    deleted = state.get("deleted")
    if not isinstance(deleted, dict):
        return set()
    stamps = deleted.get(key)
    if not isinstance(stamps, dict):
        return set()
    removed = set()
    for item_id, stamp in stamps.items():
        value = _num(stamp)
        if value is not None and value > 0:
            removed.add(str(item_id))
    return removed


@dataclass(slots=True)
class Workout:
    """One finished workout."""

    id: str
    day: date
    name: str
    routine_id: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    volume: float = 0.0
    sets: int = 0
    reps: int = 0
    exercises: list[str] = field(default_factory=list)
    prs: list[str] = field(default_factory=list)
    bodyweight: float | None = None

    @property
    def minutes(self) -> float | None:
        """Duration in minutes, if known and plausible."""
        if self.start is None or self.end is None:
            return None
        minutes = (self.end - self.start).total_seconds() / 60
        if minutes <= 0 or minutes > MAX_WORKOUT_MINUTES:
            return None
        return minutes

    def sort_key(self) -> tuple[date, float]:
        """Chronological sort key."""
        moment = self.end or self.start
        return (self.day, moment.timestamp() if moment else 0.0)


def parse_workout(raw: Any, tz: tzinfo) -> Workout | None:
    """Parse one workout from the state document."""
    if not isinstance(raw, dict) or raw.get("id") in (None, ""):
        return None
    start = _ms_to_dt(raw.get("start"), tz)
    end = _ms_to_dt(raw.get("end"), tz)
    day = _parse_day(raw.get("d"))
    if day is None:
        moment = start or end
        if moment is None:
            return None
        day = moment.date()

    sets = 0
    reps = 0
    computed_volume = 0.0
    exercises: list[str] = []
    entries = raw.get("entries")
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        if entry.get("id") not in (None, ""):
            exercises.append(str(entry["id"]))
        entry_sets = entry.get("sets")
        for item in entry_sets if isinstance(entry_sets, list) else []:
            if not isinstance(item, dict):
                continue
            if item.get("done") is False or item.get("warmup") is True:
                continue
            sets += 1
            rep_count = _num(item.get("r"))
            weight = _num(item.get("w"))
            if rep_count:
                reps += int(rep_count)
            if rep_count and weight:
                computed_volume += weight * rep_count

    volume = _num(raw.get("vol"))
    if volume is None or volume < 0:
        volume = computed_volume

    prs_raw = raw.get("prs")
    prs = [str(x) for x in prs_raw if x not in (None, "")] if isinstance(prs_raw, list) else []
    name = raw.get("name")
    routine_id = raw.get("routineId")
    return Workout(
        id=str(raw["id"]),
        day=day,
        name=str(name) if name else "Workout",
        routine_id=str(routine_id) if routine_id else None,
        start=start,
        end=end,
        volume=round(volume, 2),
        sets=sets,
        reps=reps,
        exercises=exercises,
        prs=prs,
        bodyweight=_num(raw.get("bw")),
    )


def parse_workouts(state: dict[str, Any], tz: tzinfo) -> list[Workout]:
    """Return the profile's workouts, oldest first."""
    raw_workouts = state.get("workouts")
    if not isinstance(raw_workouts, list):
        return []
    removed = _removed_ids(state, "workouts")
    seen: set[str] = set()
    workouts: list[Workout] = []
    for raw in raw_workouts:
        workout = parse_workout(raw, tz)
        if workout is None or workout.id in removed or workout.id in seen:
            continue
        seen.add(workout.id)
        workouts.append(workout)
    workouts.sort(key=Workout.sort_key)
    return workouts


@dataclass(slots=True)
class WeighIn:
    """The day's body weight."""

    day: date
    weight: float


def parse_bodyweight(state: dict[str, Any]) -> list[WeighIn]:
    """Return weigh-ins, oldest first (one per day)."""
    raw_entries = state.get("bodyweight")
    if not isinstance(raw_entries, list):
        return []
    removed = _removed_ids(state, "bodyweight")
    by_day: dict[date, float] = {}
    for raw in raw_entries:
        if not isinstance(raw, dict):
            continue
        day = _parse_day(raw.get("d"))
        weight = _num(raw.get("w"))
        if day is None or weight is None or weight <= 0:
            continue
        if day.isoformat() in removed:
            continue
        by_day[day] = weight
    return [WeighIn(day, weight) for day, weight in sorted(by_day.items())]


@dataclass(slots=True)
class BodyWeight:
    """Latest body weight and how it moved."""

    day: date
    weight: float
    change_7d: float | None
    change_30d: float | None


def body_weight_summary(weigh_ins: list[WeighIn]) -> BodyWeight | None:
    """Summarize the latest weigh-in."""
    if not weigh_ins:
        return None
    latest = weigh_ins[-1]

    def change(days: int) -> float | None:
        cutoff = latest.day - timedelta(days=days)
        older = [w for w in weigh_ins if w.day <= cutoff]
        if not older:
            return None
        return round(latest.weight - older[-1].weight, 2)

    return BodyWeight(latest.day, latest.weight, change(7), change(30))


def exercise_names(state: dict[str, Any]) -> dict[str, str]:
    """Return names of the profile's custom exercises (best effort)."""
    names: dict[str, str] = {}
    custom = state.get("customEx")
    if isinstance(custom, list):
        for item in custom:
            if isinstance(item, dict) and item.get("id") and item.get("name"):
                names[str(item["id"])] = str(item["name"])
    elif isinstance(custom, dict):
        for item_id, item in custom.items():
            if isinstance(item, dict) and item.get("name"):
                names[str(item_id)] = str(item["name"])
            elif isinstance(item, str):
                names[str(item_id)] = item
    return names


def routine_names(state: dict[str, Any]) -> dict[str, str]:
    """Return routine id -> name."""
    names: dict[str, str] = {}
    routines = state.get("routines")
    for item in routines if isinstance(routines, list) else []:
        if isinstance(item, dict) and item.get("id"):
            names[str(item["id"])] = str(item.get("name") or item["id"])
    return names


def todays_plan(state: dict[str, Any], today: date) -> tuple[str | None, str | None]:
    """Return (label, routine id) planned for today, or (None, None).

    A one-off plan for the day (``dayPlan``) wins over the weekly plan
    (``week``, keyed by weekday with 0 = Sunday).
    """
    routine_id: Any = None
    day_plan = state.get("dayPlan")
    if isinstance(day_plan, dict) and today.isoformat() in day_plan:
        routine_id = day_plan[today.isoformat()]
    else:
        week = state.get("week")
        js_weekday = (today.weekday() + 1) % 7
        if isinstance(week, dict):
            routine_id = week.get(str(js_weekday), week.get(js_weekday))  # type: ignore[call-overload]
        elif isinstance(week, list) and len(week) > js_weekday:
            routine_id = week[js_weekday]
    if routine_id in (None, "", False) or isinstance(routine_id, (dict, list)):
        return None, None
    routine_id = str(routine_id)
    if routine_id == "rest":
        return "Rest", "rest"
    return routine_names(state).get(routine_id, routine_id), routine_id


def week_start_of(day: date, first_weekday: int) -> date:
    """Return the first day of the week containing `day`."""
    return day - timedelta(days=(day.weekday() - first_weekday) % 7)


@dataclass(slots=True)
class WeekSummary:
    """One calendar week."""

    start: date
    workouts: int = 0
    volume: float = 0.0
    minutes: float = 0.0
    prs: int = 0
    counts: bool = False
    goal_met: bool = False
    frozen: bool = False
    streak: int = 0
    complete: bool = True


@dataclass(slots=True)
class StreakSettings:
    """How the week streak is counted."""

    weekly_goal: int = 3
    first_weekday: int = 0
    max_freezes: int = 2
    requires_goal: bool = False


def build_weeks(
    workouts: list[Workout], today: date, settings: StreakSettings
) -> tuple[list[WeekSummary], int, int, int]:
    """Return week summaries plus (current streak, best streak, freezes left).

    Mirrors openGym's rules as described in its changelog: a week with a
    workout counts; every 4 counted weeks earn a freeze (at most two by
    default); a missed week spends a freeze instead of breaking the streak.
    The current week never breaks the streak while it is still running.
    """
    if not workouts:
        return [], 0, 0, 0
    this_week = week_start_of(today, settings.first_weekday)
    weeks: dict[date, WeekSummary] = {}
    for workout in workouts:
        if workout.day > today:
            continue
        start = week_start_of(workout.day, settings.first_weekday)
        week = weeks.setdefault(start, WeekSummary(start))
        week.workouts += 1
        week.volume += workout.volume
        week.minutes += workout.minutes or 0
        week.prs += len(workout.prs)
    if not weeks:
        return [], 0, 0, 0

    summaries: list[WeekSummary] = []
    cursor = min(weeks)
    streak = best = freezes = counted_in_run = 0
    while cursor <= this_week:
        week = weeks.get(cursor) or WeekSummary(cursor)
        week.complete = cursor < this_week
        week.goal_met = week.workouts >= settings.weekly_goal
        week.counts = week.goal_met if settings.requires_goal else week.workouts > 0
        if week.counts:
            streak += 1
            counted_in_run += 1
            if counted_in_run % FREEZE_EVERY_WEEKS == 0 and freezes < settings.max_freezes:
                freezes += 1
        elif week.complete:
            if streak > 0 and freezes > 0:
                freezes -= 1
                week.frozen = True
            else:
                streak = 0
                counted_in_run = 0
                freezes = 0
        week.streak = streak
        best = max(best, streak)
        summaries.append(week)
        cursor += timedelta(days=7)
    return summaries, streak, best, freezes


@dataclass(slots=True)
class Stats:
    """Everything the sensors show."""

    unit: str
    today: date
    week_start: date
    month_start: date
    weekly_goal: int
    workouts: list[Workout]
    weeks: list[WeekSummary]
    total_workouts: int = 0
    workouts_today: int = 0
    workouts_this_week: int = 0
    workouts_last_week: int = 0
    workouts_this_month: int = 0
    volume_today: float = 0.0
    volume_this_week: float = 0.0
    volume_last_week: float = 0.0
    volume_this_month: float = 0.0
    volume_total: float = 0.0
    minutes_this_week: float = 0.0
    minutes_total: float = 0.0
    prs_this_week: int = 0
    prs_total: int = 0
    week_streak: int = 0
    best_week_streak: int = 0
    freezes_available: int = 0
    this_week_counts: bool = False
    goal_weeks: int = 0
    best_session_volume: float = 0.0
    last_workout: Workout | None = None
    body_weight: BodyWeight | None = None
    weigh_ins: list[WeighIn] = field(default_factory=list)
    plan_label: str | None = None
    plan_routine_id: str | None = None

    @property
    def trained_today(self) -> bool:
        """Return True if a workout was logged today."""
        return self.workouts_today > 0

    @property
    def goal_met(self) -> bool:
        """Return True if this week's goal is reached."""
        return self.workouts_this_week >= self.weekly_goal

    @property
    def goal_progress(self) -> int:
        """Return this week's goal progress in percent (capped at 100)."""
        if self.weekly_goal <= 0:
            return 100
        return min(100, round(100 * self.workouts_this_week / self.weekly_goal))

    def to_kg(self, value: float) -> float:
        """Convert a weight in the profile unit to kilograms."""
        return value * KG_PER_LB if self.unit == "lb" else value

    def workouts_between(self, first: date, last: date) -> list[Workout]:
        """Return workouts with first <= day <= last."""
        return [w for w in self.workouts if first <= w.day <= last]


def compute_stats(
    state: dict[str, Any] | None,
    now: datetime,
    settings: StreakSettings,
) -> Stats:
    """Compute all statistics for the profile at time `now` (aware, local)."""
    state = state or {}
    tz = now.tzinfo
    assert tz is not None
    today = now.date()
    unit = "lb" if state.get("unit") == "lb" else "kg"
    workouts = parse_workouts(state, tz)
    weeks, streak, best, freezes = build_weeks(workouts, today, settings)

    week_start = week_start_of(today, settings.first_weekday)
    last_week_start = week_start - timedelta(days=7)
    month_start = today.replace(day=1)
    stats = Stats(
        unit=unit,
        today=today,
        week_start=week_start,
        month_start=month_start,
        weekly_goal=settings.weekly_goal,
        workouts=workouts,
        weeks=weeks,
        week_streak=streak,
        best_week_streak=best,
        freezes_available=freezes,
    )
    for workout in workouts:
        stats.total_workouts += 1
        stats.volume_total += workout.volume
        stats.minutes_total += workout.minutes or 0
        stats.prs_total += len(workout.prs)
        stats.best_session_volume = max(stats.best_session_volume, workout.volume)
        if workout.day == today:
            stats.workouts_today += 1
            stats.volume_today += workout.volume
        if week_start <= workout.day <= today:
            stats.workouts_this_week += 1
            stats.volume_this_week += workout.volume
            stats.minutes_this_week += workout.minutes or 0
            stats.prs_this_week += len(workout.prs)
        elif last_week_start <= workout.day < week_start:
            stats.workouts_last_week += 1
            stats.volume_last_week += workout.volume
        if month_start <= workout.day <= today:
            stats.workouts_this_month += 1
            stats.volume_this_month += workout.volume
    if workouts:
        stats.last_workout = workouts[-1]
    if weeks:
        stats.this_week_counts = weeks[-1].start == week_start and weeks[-1].counts
    stats.goal_weeks = sum(1 for week in weeks if week.goal_met)

    stats.weigh_ins = parse_bodyweight(state)
    stats.body_weight = body_weight_summary(stats.weigh_ins)
    stats.plan_label, stats.plan_routine_id = todays_plan(state, today)
    for attr in (
        "volume_today",
        "volume_this_week",
        "volume_last_week",
        "volume_this_month",
        "volume_total",
    ):
        setattr(stats, attr, round(getattr(stats, attr), 1))
    stats.minutes_this_week = round(stats.minutes_this_week)
    stats.minutes_total = round(stats.minutes_total)
    return stats
