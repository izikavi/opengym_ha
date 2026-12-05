"""Binary sensors for openGym Tracker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import OpenGymConfigEntry, OpenGymCoordinator
from .entity import OpenGymEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class OpenGymBinarySensorDescription(BinarySensorEntityDescription):
    """Describes an openGym binary sensor."""

    is_on_fn: Callable[[OpenGymCoordinator], bool]
    attrs_fn: Callable[[OpenGymCoordinator], dict[str, Any] | None] = lambda _: None


BINARY_SENSORS: tuple[OpenGymBinarySensorDescription, ...] = (
    OpenGymBinarySensorDescription(
        key="trained_today",
        is_on_fn=lambda c: c.data.stats.trained_today,
        attrs_fn=lambda c: {"workouts": c.data.stats.workouts_today},
    ),
    OpenGymBinarySensorDescription(
        key="weekly_goal_met",
        is_on_fn=lambda c: c.data.stats.goal_met,
        attrs_fn=lambda c: {
            "goal": c.data.stats.weekly_goal,
            "done": c.data.stats.workouts_this_week,
        },
    ),
    OpenGymBinarySensorDescription(
        key="workout_in_progress",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on_fn=lambda c: c.workout_in_progress is not None,
        attrs_fn=lambda c: dict(c.workout_in_progress or {}),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OpenGymConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    coordinator = entry.runtime_data
    async_add_entities(OpenGymBinarySensor(coordinator, desc) for desc in BINARY_SENSORS)


class OpenGymBinarySensor(OpenGymEntity, BinarySensorEntity):
    """An openGym binary sensor."""

    entity_description: OpenGymBinarySensorDescription

    def __init__(
        self,
        coordinator: OpenGymCoordinator,
        description: OpenGymBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool:
        """Return true if on."""
        return self.entity_description.is_on_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes."""
        return self.entity_description.attrs_fn(self.coordinator)
