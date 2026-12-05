"""Milestone rewards computed from the workout history.

openGym shows its own badges in the app but does not expose them in its API,
so this integration keeps its own catalog of milestones. Everything is
derived from the workout history, so the earned date of a reward is the day
the milestone was actually crossed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from .const import KG_PER_LB
from .fun import comparison, format_weight
from .stats import Stats, StreakSettings, week_start_of


@dataclass(frozen=True, slots=True)
class RewardDefinition:
    """One milestone."""

    id: str
    category: str
    threshold: float
    title: str
    icon: str
    description: str = ""

    def describe(self, unit: str) -> str:
        """Return a human description, in the profile's weight unit."""
        if self.description:
            return self.description
        if self.category in ("volume", "session"):
            amount = self.threshold if unit == "kg" else self.threshold / KG_PER_LB
            what = "in total" if self.category == "volume" else "in a single workout"
            text = f"Lifted {format_weight(amount, unit)} {what}"
            if fun := comparison(self.threshold):
                text += f", {fun}"
            return text + "."
        return ""


@dataclass(frozen=True, slots=True)
class Category:
    """A family of rewards measured by one number."""

    key: str
    name: str
    unit: str


CATEGORIES: dict[str, Category] = {
    "workouts": Category("workouts", "Workouts", "workouts"),
    "streak": Category("streak", "Week streak", "weeks"),
    "goal": Category("goal", "Weekly goal", "weeks"),
    "records": Category("records", "Personal records", "PRs"),
    "volume": Category("volume", "Total lifted", "kg"),
    "session": Category("session", "Biggest session", "kg"),
    "time": Category("time", "Training time", "hours"),
}


def _r(
    category: str, threshold: float, title: str, icon: str, description: str = ""
) -> RewardDefinition:
    slug = f"{threshold:g}".replace(".", "_")
    return RewardDefinition(f"{category}_{slug}", category, threshold, title, icon, description)


REWARDS: tuple[RewardDefinition, ...] = (
    _r("workouts", 1, "First Rep", "🎉", "Logged your very first workout."),
    _r("workouts", 10, "Warmed Up", "🙌", "10 workouts logged."),
    _r("workouts", 25, "Regular", "💪", "25 workouts logged."),
    _r("workouts", 50, "Half Century", "🎯", "50 workouts logged."),
    _r("workouts", 100, "Centurion", "💯", "100 workouts logged."),
    _r("workouts", 250, "Iron Habit", "🏗️", "250 workouts logged."),
    _r("workouts", 500, "Gym Legend", "🦸", "500 workouts logged."),
    _r("workouts", 1000, "Thousand Club", "👑", "1,000 workouts logged."),
    _r("streak", 4, "On Fire", "🔥", "Trained 4 weeks in a row."),
    _r("streak", 12, "Quarter Strong", "🔥", "Trained 12 weeks in a row."),
    _r("streak", 26, "Half-Year Hero", "🔥", "Trained 26 weeks in a row."),
    _r("streak", 52, "Year of Iron", "🔥", "Trained every week for a whole year!"),
    _r("streak", 104, "Unstoppable", "🔥", "Two years without breaking the chain."),
    _r("goal", 1, "Goal Getter", "✅", "Hit your weekly goal for the first time."),
    _r("goal", 4, "Consistent", "✅", "Hit your weekly goal in 4 weeks."),
    _r("goal", 12, "Dedicated", "✅", "Hit your weekly goal in 12 weeks."),
    _r("goal", 26, "Committed", "✅", "Hit your weekly goal in 26 weeks."),
    _r("goal", 52, "Goal Machine", "✅", "Hit your weekly goal in 52 weeks."),
    _r("records", 1, "Personal Best", "🏆", "Set your first personal record."),
    _r("records", 10, "Record Breaker", "🏆", "Set 10 personal records."),
    _r("records", 25, "PR Machine", "🏆", "Set 25 personal records."),
    _r("records", 50, "Limit Pusher", "🏆", "Set 50 personal records."),
    _r("records", 100, "Record Collector", "🏆", "Set 100 personal records."),
    _r("volume", 1_000, "First Tonne", "🚗"),
    _r("volume", 10_000, "Ten Tonnes", "🐘"),
    _r("volume", 50_000, "Fifty Tonnes", "🚌"),
    _r("volume", 100_000, "Whale Lifter", "🐋"),
    _r("volume", 250_000, "Jumbo Jet", "✈️"),
    _r("volume", 500_000, "Space Station", "🛰️"),
    _r("volume", 1_000_000, "Megalifter", "🗼"),
    _r("session", 2_500, "Big Session", "🏋️"),
    _r("session", 5_000, "Heavy Day", "🦏"),
    _r("session", 10_000, "Ten-Tonne Session", "🐘"),
    _r("session", 20_000, "Beast Mode", "🦖"),
    _r("time", 10, "Ten Hours", "⏱️", "Spent 10 hours training."),
    _r("time", 50, "Fifty Hours", "⏱️", "Spent 50 hours training."),
    _r("time", 100, "Hundred Hours", "⏱️", "Spent 100 hours training."),
    _r("time", 250, "Iron Lungs", "⏱️", "Spent 250 hours training."),
    _r("time", 500, "Five Hundred Hours", "⏱️", "Spent 500 hours training."),
)
REWARDS_BY_ID: dict[str, RewardDefinition] = {r.id: r for r in REWARDS}


@dataclass(slots=True)
class EarnedReward:
    """A reward and when it was earned."""

    reward: RewardDefinition
    achieved_on: date | None

    def as_dict(self, unit: str) -> dict[str, Any]:
        """Return a JSON-friendly description."""
        return {
            "id": self.reward.id,
            "title": self.reward.title,
            "description": self.reward.describe(unit),
            "category": self.reward.category,
            "icon": self.reward.icon,
            "achieved_on": self.achieved_on.isoformat() if self.achieved_on else None,
        }


Series = list[tuple[date, float]]


def _cumulative(stats: Stats, value: Callable[[Any], float]) -> Series:
    total = 0.0
    series: Series = []
    for workout in stats.workouts:
        total += value(workout)
        series.append((workout.day, total))
    return series


def _running_max(stats: Stats, value: Callable[[Any], float]) -> Series:
    best = 0.0
    series: Series = []
    for workout in stats.workouts:
        best = max(best, value(workout))
        series.append((workout.day, best))
    return series


def _week_series(stats: Stats, settings: StreakSettings) -> tuple[Series, Series]:
    """Return (streak series, goal weeks series) dated by the deciding workout."""
    days_by_week: dict[date, list[date]] = {}
    for workout in stats.workouts:
        start = week_start_of(workout.day, settings.first_weekday)
        days_by_week.setdefault(start, []).append(workout.day)
    streak: Series = []
    goal: Series = []
    best = 0
    goal_weeks = 0
    need_for_count = settings.weekly_goal if settings.requires_goal else 1
    for week in stats.weeks:
        days = sorted(days_by_week.get(week.start, []))
        if week.counts and len(days) >= need_for_count:
            best = max(best, week.streak)
            streak.append((days[need_for_count - 1], best))
        if week.goal_met and len(days) >= settings.weekly_goal:
            goal_weeks += 1
            goal.append((days[max(settings.weekly_goal, 1) - 1], goal_weeks))
    return streak, goal


def metric_series(stats: Stats, settings: StreakSettings) -> dict[str, Series]:
    """Return, per category, a non-decreasing series of (day, value)."""
    streak, goal = _week_series(stats, settings)
    return {
        "workouts": _cumulative(stats, lambda w: 1),
        "volume": _cumulative(stats, lambda w: stats.to_kg(w.volume)),
        "records": _cumulative(stats, lambda w: len(w.prs)),
        "time": _cumulative(stats, lambda w: (w.minutes or 0) / 60),
        "session": _running_max(stats, lambda w: stats.to_kg(w.volume)),
        "streak": streak,
        "goal": goal,
    }


def current_values(stats: Stats) -> dict[str, float]:
    """Return the value each category is measured by right now."""
    return {
        "workouts": stats.total_workouts,
        "volume": round(stats.to_kg(stats.volume_total), 1),
        "records": stats.prs_total,
        "time": round(stats.minutes_total / 60, 1),
        "session": round(stats.to_kg(stats.best_session_volume), 1),
        "streak": stats.week_streak,
        "goal": stats.goal_weeks,
    }


def evaluate_rewards(stats: Stats, settings: StreakSettings) -> list[EarnedReward]:
    """Return every reward the history qualifies for, oldest first."""
    series = metric_series(stats, settings)
    earned: list[EarnedReward] = []
    for reward in REWARDS:
        for day, value in series[reward.category]:
            if value >= reward.threshold:
                earned.append(EarnedReward(reward, day))
                break
    earned.sort(key=lambda e: (e.achieved_on or date.min, e.reward.threshold))
    return earned


def next_rewards(stats: Stats, earned_ids: set[str]) -> list[dict[str, Any]]:
    """Return the next reward to aim for in each category, closest first."""
    values = current_values(stats)
    upcoming: list[dict[str, Any]] = []
    for key, category in CATEGORIES.items():
        candidates = [r for r in REWARDS if r.category == key and r.id not in earned_ids]
        if not candidates:
            continue
        target = min(candidates, key=lambda r: r.threshold)
        current = values[key]
        progress = min(99, int(100 * current / target.threshold)) if target.threshold else 0
        unit = category.unit
        shown_current, shown_target = current, target.threshold
        if unit == "kg" and stats.unit == "lb":
            unit = "lb"
            shown_current = round(current / KG_PER_LB, 1)
            shown_target = round(target.threshold / KG_PER_LB)
        upcoming.append(
            {
                "id": target.id,
                "title": target.title,
                "description": target.describe(stats.unit),
                "category": key,
                "icon": target.icon,
                "current": shown_current,
                "target": shown_target,
                "unit": unit,
                "progress": max(progress, 0),
            }
        )
    upcoming.sort(key=lambda item: -item["progress"])
    return upcoming
