"""Data coordinator: polls openGym, computes stats, detects news, hands out rewards."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    OpenGymAuthError,
    OpenGymClient,
    OpenGymError,
    OpenGymRateLimitError,
    OpenGymScopeError,
)
from .const import (
    ANNOUNCE_WINDOW_HOURS,
    CONF_AI_PERSONA,
    CONF_AI_TASK_ENTITY,
    CONF_AUTO_MESSAGES,
    CONF_SCAN_INTERVAL,
    CONF_STREAK_FREEZES,
    CONF_STREAK_REQUIRES_GOAL,
    CONF_WEEK_START,
    CONF_WEEKLY_GOAL,
    DEFAULT_AI_PERSONA,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STREAK_FREEZES,
    DEFAULT_WEEK_START,
    DEFAULT_WEEKLY_GOAL,
    DOMAIN,
    EVENT_MESSAGE,
    EVENT_PERSONAL_RECORD,
    EVENT_REWARD,
    EVENT_WEIGH_IN,
    EVENT_WORKOUT_FINISHED,
    EVENT_WORKOUT_STARTED,
    STORAGE_VERSION,
    WEBHOOK_WEIGHIN,
    WEBHOOK_WORKOUT_FINISHED,
    WEBHOOK_WORKOUT_PR,
    WEBHOOK_WORKOUT_STARTED,
    WEEK_STARTS,
    WORKOUT_IN_PROGRESS_TIMEOUT_HOURS,
)
from .fun import comparison
from .messages import async_compose, exercise_label, period_facts, workout_facts
from .rewards import REWARDS_BY_ID, EarnedReward, evaluate_rewards, next_rewards
from .stats import Stats, StreakSettings, Workout, compute_stats, exercise_names

_LOGGER = logging.getLogger(__name__)

MAX_KNOWN_IDS = 5000
MAX_NAMES = 2000

EVENT_NAMES = {
    "workout_started": EVENT_WORKOUT_STARTED,
    "workout_finished": EVENT_WORKOUT_FINISHED,
    "personal_record": EVENT_PERSONAL_RECORD,
    "weigh_in": EVENT_WEIGH_IN,
    "reward": EVENT_REWARD,
    "message": EVENT_MESSAGE,
}

type ActivityListener = Callable[[str, dict[str, Any]], None]
type OpenGymConfigEntry = ConfigEntry[OpenGymCoordinator]


@dataclass(slots=True)
class OpenGymData:
    """What the entities read."""

    stats: Stats
    earned: list[dict[str, Any]] = field(default_factory=list)
    upcoming: list[dict[str, Any]] = field(default_factory=list)
    has_state: bool = True


class OpenGymCoordinator(DataUpdateCoordinator[OpenGymData]):
    """Keeps one openGym profile in sync."""

    config_entry: OpenGymConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: OpenGymConfigEntry, client: OpenGymClient
    ) -> None:
        """Initialize the coordinator."""
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(minutes=minutes),
        )
        self.client = client
        self.user_name: str = entry.title
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._persist: dict[str, Any] = {}
        self._state: dict[str, Any] | None = None
        self._rev: tuple[Any, Any] | None = None
        self._listeners_activity: list[ActivityListener] = []
        self._webhook_facts: dict[str, dict[str, Any]] = {}
        self._recent_deliveries: list[str] = []
        self._in_progress_timer: CALLBACK_TYPE | None = None
        self.workout_in_progress: dict[str, Any] | None = None
        self.last_webhook: datetime | None = None
        self.last_webhook_event: str | None = None

    # ------------------------------------------------------------------ setup

    @property
    def streak_settings(self) -> StreakSettings:
        """Return streak settings from the options."""
        options = self.config_entry.options
        return StreakSettings(
            weekly_goal=int(options.get(CONF_WEEKLY_GOAL, DEFAULT_WEEKLY_GOAL)),
            first_weekday=WEEK_STARTS.get(options.get(CONF_WEEK_START, DEFAULT_WEEK_START), 0),
            max_freezes=int(options.get(CONF_STREAK_FREEZES, DEFAULT_STREAK_FREEZES)),
            requires_goal=bool(options.get(CONF_STREAK_REQUIRES_GOAL, False)),
        )

    async def _async_setup(self) -> None:
        """Load what we remember and who we are."""
        self._persist = await self._store.async_load() or {}
        try:
            me = await self.client.async_get_me()
        except OpenGymAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except OpenGymError as err:
            raise UpdateFailed(f"Error talking to openGym: {err}") from err
        name = me.get("user", {}).get("name")
        if name:
            self.user_name = str(name)

    @callback
    def async_shutdown_timers(self) -> None:
        """Cancel pending timers."""
        if self._in_progress_timer:
            self._in_progress_timer()
            self._in_progress_timer = None

    async def async_flush(self) -> None:
        """Write the store now."""
        await self._store.async_save(self._persist)

    @callback
    def _schedule_save(self) -> None:
        self._store.async_delay_save(lambda: self._persist, 10)

    # ------------------------------------------------------------ properties

    @property
    def names(self) -> dict[str, str]:
        """Exercise names: learned from webhooks plus custom exercises."""
        names = dict(self._persist.get("names", {}))
        if self._state:
            names.update(exercise_names(self._state))
        return names

    @property
    def message(self) -> dict[str, Any] | None:
        """Return the latest motivational message."""
        return self._persist.get("message")

    @property
    def latest_reward(self) -> dict[str, Any] | None:
        """Return the latest earned reward."""
        return self._persist.get("latest_reward")

    @property
    def ai_entity(self) -> str | None:
        """Return the AI Task entity, if configured."""
        return self.config_entry.options.get(CONF_AI_TASK_ENTITY) or None

    @property
    def persona(self) -> str:
        """Return the AI persona."""
        return self.config_entry.options.get(CONF_AI_PERSONA) or DEFAULT_AI_PERSONA

    # -------------------------------------------------------------- listeners

    @callback
    def async_add_activity_listener(self, listener: ActivityListener) -> CALLBACK_TYPE:
        """Listen for activity (used by event entities)."""
        self._listeners_activity.append(listener)

        @callback
        def remove() -> None:
            self._listeners_activity.remove(listener)

        return remove

    @callback
    def _fire(self, kind: str, data: dict[str, Any]) -> None:
        payload = {
            "config_entry_id": self.config_entry.entry_id,
            "profile": self.user_name,
            **data,
        }
        self.hass.bus.async_fire(EVENT_NAMES[kind], payload)
        for listener in list(self._listeners_activity):
            listener(kind, payload)

    # ---------------------------------------------------------------- update

    async def _async_update_data(self) -> OpenGymData:
        try:
            rev = await self.client.async_get_rev()
            if self._state is None or rev != self._rev:
                document = await self.client.async_get_document()
                self._state = document.state
                self._rev = (document.rev, document.wid)
        except (OpenGymAuthError, OpenGymScopeError) as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except OpenGymRateLimitError as err:
            raise UpdateFailed(
                f"openGym rate limit reached: {err}", retry_after=err.retry_after
            ) from err
        except OpenGymError as err:
            raise UpdateFailed(f"Error talking to openGym: {err}") from err
        return self._process(dt_util.now())

    def _process(self, now: datetime) -> OpenGymData:
        """Compute stats and announce anything new."""
        settings = self.streak_settings
        stats = compute_stats(self._state, now, settings)
        initialized = bool(self._persist.get("initialized"))
        announced = self._detect_activity(stats, now, announce=initialized)
        earned_now, announced["rewards"] = self._detect_rewards(
            stats, settings, announce=initialized
        )
        if not initialized:
            self._persist["initialized"] = True
            if earned_now:
                latest = earned_now[-1]
                self._persist["latest_reward"] = latest.as_dict(stats.unit)
        self._schedule_save()

        earned_ids = set(self._persist.get("rewards", {}))
        earned = self._earned_list(stats.unit)
        if announced["workouts"] or announced["rewards"]:
            self._queue_auto_message(stats, announced)
        return OpenGymData(
            stats=stats,
            earned=earned,
            upcoming=next_rewards(stats, earned_ids),
            has_state=self._state is not None,
        )

    # -------------------------------------------------------- detect activity

    def _known(self, key: str) -> list[str]:
        return self._persist.setdefault(key, [])

    def _remember(self, key: str, item_id: str) -> None:
        known = self._known(key)
        if item_id not in known:
            known.append(item_id)
            del known[:-MAX_KNOWN_IDS]

    def _detect_activity(
        self, stats: Stats, now: datetime, *, announce: bool
    ) -> dict[str, list[Any]]:
        announced: dict[str, list[Any]] = {"workouts": [], "rewards": []}
        known = set(self._known("workouts"))
        known_prs = set(self._known("prs"))
        cutoff = now - timedelta(hours=ANNOUNCE_WINDOW_HOURS)
        for workout in stats.workouts:
            is_new = workout.id not in known
            pr_new = bool(workout.prs) and workout.id not in known_prs
            if not is_new and not pr_new:
                continue
            recent = announce and _workout_moment(workout) >= cutoff
            facts = self._webhook_facts.pop(workout.id, None)
            if is_new:
                self._remember("workouts", workout.id)
                if recent:
                    extra = {k: v for k, v in (facts or {}).items() if k != "record_details"}
                    details = workout_facts(workout, stats, self.names, extra)
                    self._fire("workout_finished", {"workout_id": workout.id, **details})
                    announced["workouts"].append((workout, details))
            if pr_new:
                self._remember("prs", workout.id)
                if recent:
                    self._fire_pr(workout, stats.unit, facts)
        self._detect_weigh_in(stats, announce=announce)
        return announced

    def _fire_pr(self, workout: Workout, unit: str, facts: dict[str, Any] | None) -> None:
        records = (facts or {}).get("record_details") or [
            {"id": x, "name": exercise_label(x, self.names)} for x in workout.prs
        ]
        self._fire(
            "personal_record",
            {
                "workout_id": workout.id,
                "workout_name": workout.name,
                "date": workout.day.isoformat(),
                "unit": unit,
                "records": records,
                "exercises": [r["name"] for r in records],
            },
        )

    def _detect_weigh_in(self, stats: Stats, *, announce: bool) -> None:
        if not stats.weigh_ins:
            return
        latest = stats.weigh_ins[-1]
        key = f"{latest.day.isoformat()}:{latest.weight}"
        if key == self._persist.get("last_weighin"):
            return
        self._persist["last_weighin"] = key
        if announce and latest.day >= stats.today - timedelta(days=2):
            self._fire_weigh_in(latest.day, latest.weight, stats.unit, stats)

    def _fire_weigh_in(self, day: date, weight: float, unit: str, stats: Stats | None) -> None:
        data: dict[str, Any] = {"date": day.isoformat(), "weight": weight, "unit": unit}
        if stats and stats.body_weight and stats.body_weight.day == day:
            data["change_7d"] = stats.body_weight.change_7d
            data["change_30d"] = stats.body_weight.change_30d
        self._fire("weigh_in", data)

    # ---------------------------------------------------------------- rewards

    def _detect_rewards(
        self, stats: Stats, settings: StreakSettings, *, announce: bool
    ) -> tuple[list[EarnedReward], list[dict[str, Any]]]:
        """Return (all earned rewards, rewards announced now)."""
        stored: dict[str, str | None] = self._persist.setdefault("rewards", {})
        fired: list[dict[str, Any]] = []
        earned_now = evaluate_rewards(stats, settings)
        recent_day = stats.today - timedelta(days=2)
        for item in earned_now:
            if item.reward.id in stored:
                continue
            stored[item.reward.id] = item.achieved_on.isoformat() if item.achieved_on else None
            if not announce:
                continue
            info = item.as_dict(stats.unit)
            self._persist["latest_reward"] = info
            if item.achieved_on is None or item.achieved_on >= recent_day:
                self._fire("reward", info)
                fired.append(info)
        return earned_now, fired

    def _earned_list(self, unit: str) -> list[dict[str, Any]]:
        items = []
        for reward_id, day in self._persist.get("rewards", {}).items():
            reward = REWARDS_BY_ID.get(reward_id)
            if reward is None:
                continue
            items.append(
                EarnedReward(reward, date.fromisoformat(day) if day else None).as_dict(unit)
            )
        items.sort(key=lambda r: (r["achieved_on"] or "", r["id"]), reverse=True)
        return items

    # --------------------------------------------------------------- messages

    @callback
    def _queue_auto_message(self, stats: Stats, announced: dict[str, list[Any]]) -> None:
        rewards = announced["rewards"]
        if not self.config_entry.options.get(CONF_AUTO_MESSAGES, True):
            return
        if announced["workouts"]:
            _, facts = announced["workouts"][-1]
            kind = "workout"
            facts = {**facts, "rewards": rewards} if rewards else facts
        elif rewards:
            kind = "reward"
            facts = {"rewards": rewards, "week_streak": stats.week_streak}
        else:
            return
        self.config_entry.async_create_background_task(
            self.hass,
            self._async_publish_message(kind, facts),
            f"{DOMAIN} message",
        )

    async def _async_publish_message(self, kind: str, facts: dict[str, Any]) -> None:
        text, source = await async_compose(
            self.hass, kind, facts, ai_entity=self.ai_entity, persona=self.persona
        )
        self._set_message(text, kind, source)
        self._fire("message", {"kind": kind, "message": text, "source": source})

    @callback
    def _set_message(self, text: str, kind: str, source: str) -> None:
        self._persist["message"] = {
            "message": text,
            "kind": kind,
            "source": source,
            "generated_at": dt_util.utcnow().isoformat(),
        }
        self._schedule_save()
        self.async_update_listeners()

    async def async_generate_message(
        self,
        period: str,
        *,
        use_ai: bool = True,
        extra_instructions: str | None = None,
    ) -> dict[str, Any]:
        """Write a message for a period on demand (the generate_message action)."""
        if self.data is None:
            await self.async_refresh()
        stats = self.data.stats
        if period == "last_workout":
            if stats.last_workout is None:
                facts = period_facts(stats, "all_time", self.names)
                kind = "summary"
            else:
                facts = workout_facts(stats.last_workout, stats, self.names)
                kind = "workout"
        else:
            facts = period_facts(stats, period, self.names)
            kind = "summary"
        text, source = await async_compose(
            self.hass,
            kind,
            facts,
            ai_entity=self.ai_entity if use_ai else None,
            persona=self.persona,
            extra_instructions=extra_instructions,
        )
        self._set_message(text, kind if kind != "summary" else period, source)
        return {"message": text, "source": source, "period": period, "facts": facts}

    # ---------------------------------------------------------------- webhook

    @callback
    def async_handle_webhook(
        self,
        event_type: str | None,
        payload: dict[str, Any],
        delivery_id: str | None,
        *,
        test: bool = False,
    ) -> None:
        """Handle a verified webhook delivery from openGym."""
        self.last_webhook = dt_util.utcnow()
        self.last_webhook_event = f"{event_type} (test)" if test else event_type
        if delivery_id:
            if delivery_id in self._recent_deliveries:
                return
            self._recent_deliveries.append(delivery_id)
            del self._recent_deliveries[:-200]
        if test:
            _LOGGER.info("Received openGym test webhook (%s)", event_type)
            self.async_update_listeners()
            return
        workout = payload.get("workout") if isinstance(payload.get("workout"), dict) else {}
        self._learn_names(workout.get("exercises"))
        self._learn_names(payload.get("records"))
        self._learn_names(workout.get("records"))

        if event_type == WEBHOOK_WORKOUT_STARTED:
            self._workout_started(workout)
            return
        if event_type == WEBHOOK_WORKOUT_FINISHED:
            self._clear_in_progress()
            if workout.get("id"):
                self._webhook_facts.setdefault(str(workout["id"]), {}).update(
                    _finished_facts(workout, self.names)
                )
        elif event_type == WEBHOOK_WORKOUT_PR:
            if workout.get("id") and isinstance(payload.get("records"), list):
                details = [
                    {
                        "id": str(r.get("id")),
                        "name": r.get("name") or exercise_label(str(r.get("id")), self.names),
                        "weight": r.get("weight"),
                        "reps": r.get("reps"),
                    }
                    for r in payload["records"]
                    if isinstance(r, dict)
                ]
                self._webhook_facts.setdefault(str(workout["id"]), {})["record_details"] = details
        elif event_type != WEBHOOK_WEIGHIN:
            _LOGGER.debug("Ignoring openGym webhook event %s", event_type)
            self.async_update_listeners()
            return
        self.config_entry.async_create_background_task(
            self.hass,
            self._async_after_webhook(event_type, workout, payload),
            f"{DOMAIN} webhook refresh",
        )

    async def _async_after_webhook(
        self, event_type: str, workout: dict[str, Any], payload: dict[str, Any]
    ) -> None:
        """Refresh, then announce anything the refresh did not pick up."""
        await self.async_refresh()
        stats = self.data.stats if self.data else None
        workout_id = str(workout.get("id") or "")
        if event_type == WEBHOOK_WORKOUT_FINISHED and workout_id:
            if workout_id not in self._known("workouts"):
                # Not in the synced document yet: announce from the webhook.
                self._remember("workouts", workout_id)
                facts = self._webhook_facts.pop(workout_id, {})
                facts = {k: v for k, v in facts.items() if k != "record_details"}
                details = {"workout_id": workout_id, "unit": workout.get("unit"), **facts}
                if facts.get("volume") and stats:
                    details["comparison"] = comparison(stats.to_kg(facts["volume"]))
                self._fire("workout_finished", details)
                if self.config_entry.options.get(CONF_AUTO_MESSAGES, True):
                    await self._async_publish_message("workout", details)
        elif event_type == WEBHOOK_WORKOUT_PR and workout_id:
            if workout_id not in self._known("prs"):
                self._remember("prs", workout_id)
                facts = self._webhook_facts.pop(workout_id, {})
                records = facts.get("record_details", [])
                self._fire(
                    "personal_record",
                    {
                        "workout_id": workout_id,
                        "workout_name": workout.get("name"),
                        "date": workout.get("date"),
                        "unit": payload.get("unit"),
                        "records": records,
                        "exercises": [r["name"] for r in records],
                    },
                )
        elif event_type == WEBHOOK_WEIGHIN:
            weighin = payload.get("weighin") if isinstance(payload.get("weighin"), dict) else {}
            day_text, weight = weighin.get("date"), weighin.get("weight")
            if isinstance(day_text, str) and isinstance(weight, (int, float)):
                key = f"{day_text[:10]}:{float(weight)}"
                if key != self._persist.get("last_weighin"):
                    # The token cannot read body weight, or it is not synced yet.
                    self._persist["last_weighin"] = key
                    try:
                        day = date.fromisoformat(day_text[:10])
                    except ValueError:
                        return
                    self._fire_weigh_in(day, float(weight), weighin.get("unit") or "kg", stats)
        if workout_id:
            self._webhook_facts.pop(workout_id, None)
        self._schedule_save()

    def _learn_names(self, items: Any) -> None:
        if not isinstance(items, list):
            return
        names: dict[str, str] = self._persist.setdefault("names", {})
        for item in items:
            if isinstance(item, dict) and item.get("id") and item.get("name"):
                names[str(item["id"])] = str(item["name"])
        if len(names) > MAX_NAMES:
            for key in list(names)[: len(names) - MAX_NAMES]:
                names.pop(key)

    @callback
    def _workout_started(self, workout: dict[str, Any]) -> None:
        routine = workout.get("routine") if isinstance(workout.get("routine"), dict) else None
        self.workout_in_progress = {
            "workout_id": workout.get("id"),
            "name": workout.get("name"),
            "started_at": workout.get("startedAt"),
            "routine": routine.get("name") if routine else None,
            "exercises": [
                e.get("name") for e in workout.get("exercises", []) if isinstance(e, dict)
            ],
        }
        self._fire("workout_started", dict(self.workout_in_progress))
        if self._in_progress_timer:
            self._in_progress_timer()
        self._in_progress_timer = async_call_later(
            self.hass,
            timedelta(hours=WORKOUT_IN_PROGRESS_TIMEOUT_HOURS),
            self._in_progress_timeout,
        )
        self.async_update_listeners()

    @callback
    def _in_progress_timeout(self, _now: datetime) -> None:
        self._in_progress_timer = None
        self.workout_in_progress = None
        self.async_update_listeners()

    @callback
    def _clear_in_progress(self) -> None:
        if self._in_progress_timer:
            self._in_progress_timer()
            self._in_progress_timer = None
        self.workout_in_progress = None
        self.async_update_listeners()


def _workout_moment(workout: Workout) -> datetime:
    moment = workout.end or workout.start
    if moment is not None:
        return moment
    return dt_util.as_local(
        datetime.combine(workout.day, time(12, 0), tzinfo=dt_util.get_default_time_zone())
    )


def _finished_facts(workout: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    """Facts from a workout.finished webhook payload."""
    totals = workout.get("totals") if isinstance(workout.get("totals"), dict) else {}
    records = workout.get("records") if isinstance(workout.get("records"), list) else []
    facts: dict[str, Any] = {
        "name": workout.get("name"),
        "date": workout.get("date"),
        "duration_min": workout.get("durationMin"),
        "sets": totals.get("sets"),
        "reps": totals.get("reps"),
        "exercises": totals.get("exercises"),
        "volume": totals.get("volume"),
        "records": [
            r.get("name") or exercise_label(str(r.get("id")), names)
            for r in records
            if isinstance(r, dict)
        ],
    }
    return {k: v for k, v in facts.items() if v not in (None, [], "")}
