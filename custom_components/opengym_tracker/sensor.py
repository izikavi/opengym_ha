"""Sensors for openGym Tracker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfMass, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import OpenGymConfigEntry, OpenGymCoordinator, OpenGymData
from .entity import OpenGymEntity
from .fun import comparison
from .messages import exercise_label

PARALLEL_UPDATES = 0
MAX_STATE_LENGTH = 255


@dataclass(frozen=True, kw_only=True)
class OpenGymSensorDescription(SensorEntityDescription):
    """Describes an openGym sensor."""

    value_fn: Callable[[OpenGymData, OpenGymCoordinator], Any]
    attrs_fn: Callable[[OpenGymData, OpenGymCoordinator], dict[str, Any]] | None = None
    weight: bool = False
    resets: str | None = None  # "week" or "month"


def _local_midnight(day: date) -> datetime:
    return dt_util.as_local(datetime.combine(day, time.min, tzinfo=dt_util.get_default_time_zone()))


def _fun(data: OpenGymData, value: float) -> dict[str, Any]:
    return {"comparison": comparison(data.stats.to_kg(value))}


def _week_attrs(data: OpenGymData, _: OpenGymCoordinator) -> dict[str, Any]:
    stats = data.stats
    return {
        "goal": stats.weekly_goal,
        "remaining": max(0, stats.weekly_goal - stats.workouts_this_week),
        "last_week": stats.workouts_last_week,
        "week_start": stats.week_start.isoformat(),
    }


def _volume_week_attrs(data: OpenGymData, _: OpenGymCoordinator) -> dict[str, Any]:
    stats = data.stats
    attrs = {**_fun(data, stats.volume_this_week), "last_week": stats.volume_last_week}
    if stats.volume_last_week:
        attrs["change_vs_last_week_pct"] = round(
            100 * (stats.volume_this_week - stats.volume_last_week) / stats.volume_last_week
        )
    return attrs


def _streak_attrs(data: OpenGymData, _: OpenGymCoordinator) -> dict[str, Any]:
    stats = data.stats
    return {
        "best": stats.best_week_streak,
        "freezes_available": stats.freezes_available,
        "this_week_counts": stats.this_week_counts,
        "recent_weeks": [
            {
                "week": week.start.isoformat(),
                "workouts": week.workouts,
                "counted": week.counts,
                "frozen": week.frozen,
                "goal_met": week.goal_met,
            }
            for week in data.stats.weeks[-8:]
        ],
    }


def _prs_week_attrs(data: OpenGymData, coordinator: OpenGymCoordinator) -> dict[str, Any]:
    stats = data.stats
    names = coordinator.names
    records = [
        {"exercise": exercise_label(x, names), "date": w.day.isoformat(), "workout": w.name}
        for w in stats.workouts_between(stats.week_start, stats.today)
        for x in w.prs
    ]
    return {"records": records}


def _last_workout_value(data: OpenGymData, _: OpenGymCoordinator) -> datetime | None:
    workout = data.stats.last_workout
    if workout is None:
        return None
    return workout.end or workout.start or _local_midnight(workout.day)


def _last_workout_attrs(data: OpenGymData, coordinator: OpenGymCoordinator) -> dict[str, Any]:
    workout = data.stats.last_workout
    if workout is None:
        return {}
    names = coordinator.names
    return {
        "name": workout.name,
        "date": workout.day.isoformat(),
        "duration_min": round(workout.minutes) if workout.minutes else None,
        "volume": workout.volume,
        "unit": data.stats.unit,
        "sets": workout.sets,
        "reps": workout.reps,
        "exercises": len(workout.exercises),
        "records": [exercise_label(x, names) for x in workout.prs],
        **_fun(data, workout.volume),
    }


def _body_weight_attrs(data: OpenGymData, _: OpenGymCoordinator) -> dict[str, Any]:
    body = data.stats.body_weight
    if body is None:
        return {}
    return {
        "date": body.day.isoformat(),
        "change_7d": body.change_7d,
        "change_30d": body.change_30d,
    }


def _message_value(_: OpenGymData, coordinator: OpenGymCoordinator) -> str | None:
    message = coordinator.message
    if not message:
        return None
    text = str(message.get("message", ""))
    if len(text) > MAX_STATE_LENGTH:
        text = text[: MAX_STATE_LENGTH - 1] + "…"
    return text


def _message_attrs(_: OpenGymData, coordinator: OpenGymCoordinator) -> dict[str, Any]:
    return dict(coordinator.message or {})


def _next_reward_value(data: OpenGymData, _: OpenGymCoordinator) -> str | None:
    return data.upcoming[0]["title"] if data.upcoming else None


def _next_reward_attrs(data: OpenGymData, _: OpenGymCoordinator) -> dict[str, Any]:
    if not data.upcoming:
        return {}
    return {**data.upcoming[0], "all": data.upcoming}


def _latest_reward_value(_: OpenGymData, coordinator: OpenGymCoordinator) -> str | None:
    reward = coordinator.latest_reward
    return reward["title"] if reward else None


def _webhook_value(_: OpenGymData, coordinator: OpenGymCoordinator) -> datetime | None:
    return coordinator.last_webhook


SENSORS: tuple[OpenGymSensorDescription, ...] = (
    OpenGymSensorDescription(
        key="workouts_this_week",
        native_unit_of_measurement="workouts",
        state_class=SensorStateClass.TOTAL,
        resets="week",
        value_fn=lambda d, _: d.stats.workouts_this_week,
        attrs_fn=_week_attrs,
    ),
    OpenGymSensorDescription(
        key="weekly_goal_progress",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d, _: d.stats.goal_progress,
        attrs_fn=lambda d, _: {
            "goal": d.stats.weekly_goal,
            "done": d.stats.workouts_this_week,
        },
    ),
    OpenGymSensorDescription(
        key="workouts_this_month",
        native_unit_of_measurement="workouts",
        state_class=SensorStateClass.TOTAL,
        resets="month",
        value_fn=lambda d, _: d.stats.workouts_this_month,
    ),
    OpenGymSensorDescription(
        key="total_workouts",
        native_unit_of_measurement="workouts",
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d, _: d.stats.total_workouts,
    ),
    OpenGymSensorDescription(
        key="volume_this_week",
        device_class=SensorDeviceClass.WEIGHT,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=0,
        weight=True,
        resets="week",
        value_fn=lambda d, _: d.stats.volume_this_week,
        attrs_fn=_volume_week_attrs,
    ),
    OpenGymSensorDescription(
        key="volume_this_month",
        device_class=SensorDeviceClass.WEIGHT,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=0,
        weight=True,
        resets="month",
        value_fn=lambda d, _: d.stats.volume_this_month,
        attrs_fn=lambda d, _: _fun(d, d.stats.volume_this_month),
    ),
    OpenGymSensorDescription(
        key="total_volume",
        device_class=SensorDeviceClass.WEIGHT,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=0,
        weight=True,
        value_fn=lambda d, _: d.stats.volume_total,
        attrs_fn=lambda d, _: _fun(d, d.stats.volume_total),
    ),
    OpenGymSensorDescription(
        key="training_time_this_week",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.TOTAL,
        resets="week",
        value_fn=lambda d, _: d.stats.minutes_this_week,
    ),
    OpenGymSensorDescription(
        key="total_training_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d, _: d.stats.minutes_total,
    ),
    OpenGymSensorDescription(
        key="week_streak",
        native_unit_of_measurement="weeks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d, _: d.stats.week_streak,
        attrs_fn=_streak_attrs,
    ),
    OpenGymSensorDescription(
        key="best_week_streak",
        native_unit_of_measurement="weeks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d, _: d.stats.best_week_streak,
    ),
    OpenGymSensorDescription(
        key="personal_records_this_week",
        native_unit_of_measurement="PRs",
        state_class=SensorStateClass.TOTAL,
        resets="week",
        value_fn=lambda d, _: d.stats.prs_this_week,
        attrs_fn=_prs_week_attrs,
    ),
    OpenGymSensorDescription(
        key="total_personal_records",
        native_unit_of_measurement="PRs",
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d, _: d.stats.prs_total,
    ),
    OpenGymSensorDescription(
        key="last_workout",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_last_workout_value,
        attrs_fn=_last_workout_attrs,
    ),
    OpenGymSensorDescription(
        key="body_weight",
        device_class=SensorDeviceClass.WEIGHT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        weight=True,
        value_fn=lambda d, _: d.stats.body_weight.weight if d.stats.body_weight else None,
        attrs_fn=_body_weight_attrs,
    ),
    OpenGymSensorDescription(
        key="todays_plan",
        value_fn=lambda d, _: d.stats.plan_label,
        attrs_fn=lambda d, _: {"routine_id": d.stats.plan_routine_id},
    ),
    OpenGymSensorDescription(
        key="rewards_earned",
        native_unit_of_measurement="rewards",
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d, _: len(d.earned),
        attrs_fn=lambda d, _: {"rewards": d.earned[:50]},
    ),
    OpenGymSensorDescription(
        key="latest_reward",
        value_fn=_latest_reward_value,
        attrs_fn=lambda _, c: dict(c.latest_reward or {}),
    ),
    OpenGymSensorDescription(
        key="next_reward",
        value_fn=_next_reward_value,
        attrs_fn=_next_reward_attrs,
    ),
    OpenGymSensorDescription(
        key="coach_message",
        value_fn=_message_value,
        attrs_fn=_message_attrs,
    ),
    OpenGymSensorDescription(
        key="last_webhook",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=_webhook_value,
        attrs_fn=lambda _, c: {"event": c.last_webhook_event},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OpenGymConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(OpenGymSensor(coordinator, desc) for desc in SENSORS)


class OpenGymSensor(OpenGymEntity, SensorEntity):
    """An openGym sensor."""

    entity_description: OpenGymSensorDescription
    # Lists that change rarely but are big: keep them out of the history database.
    _unrecorded_attributes = frozenset({"rewards", "all", "recent_weeks", "records"})

    def __init__(
        self, coordinator: OpenGymCoordinator, description: OpenGymSensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        """Return the state."""
        return self.entity_description.value_fn(self.coordinator.data, self.coordinator)

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit; weights follow the profile's kg/lb setting."""
        if self.entity_description.weight:
            if self.coordinator.data.stats.unit == "lb":
                return UnitOfMass.POUNDS
            return UnitOfMass.KILOGRAMS
        return self.entity_description.native_unit_of_measurement

    @property
    def last_reset(self) -> datetime | None:
        """Return when a weekly or monthly total last started from zero."""
        stats = self.coordinator.data.stats
        if self.entity_description.resets == "week":
            return _local_midnight(stats.week_start)
        if self.entity_description.resets == "month":
            return _local_midnight(stats.month_start)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes."""
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data, self.coordinator)
