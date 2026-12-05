"""Event entities: workouts, personal records, weigh-ins, rewards, messages."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.event import EventEntity, EventEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import OpenGymConfigEntry, OpenGymCoordinator
from .entity import OpenGymEntity

PARALLEL_UPDATES = 0

# Activity kind -> (entity key, event type)
KIND_TO_EVENT: dict[str, tuple[str, str]] = {
    "workout_started": ("workout", "started"),
    "workout_finished": ("workout", "finished"),
    "personal_record": ("personal_record", "personal_record"),
    "weigh_in": ("weigh_in", "weigh_in"),
    "reward": ("reward", "earned"),
}


@dataclass(frozen=True, kw_only=True)
class OpenGymEventDescription(EventEntityDescription):
    """Describes an openGym event entity."""


EVENTS: tuple[OpenGymEventDescription, ...] = (
    OpenGymEventDescription(key="workout", event_types=["started", "finished"]),
    OpenGymEventDescription(key="personal_record", event_types=["personal_record"]),
    OpenGymEventDescription(key="weigh_in", event_types=["weigh_in"]),
    OpenGymEventDescription(key="reward", event_types=["earned"]),
    OpenGymEventDescription(key="message", event_types=["workout", "reward"]),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OpenGymConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the event entities."""
    coordinator = entry.runtime_data
    async_add_entities(OpenGymEvent(coordinator, desc) for desc in EVENTS)


class OpenGymEvent(OpenGymEntity, EventEntity):
    """Fires when something happens in openGym."""

    entity_description: OpenGymEventDescription

    def __init__(
        self, coordinator: OpenGymCoordinator, description: OpenGymEventDescription
    ) -> None:
        """Initialize the event entity."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_added_to_hass(self) -> None:
        """Listen for activity."""
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_activity_listener(self._handle_activity))

    @callback
    def _handle_activity(self, kind: str, data: dict[str, Any]) -> None:
        if kind == "message":
            if self.entity_description.key != "message":
                return
            event_type = data.get("kind", "")
            if event_type not in self.event_types:
                return
        else:
            key, event_type = KIND_TO_EVENT.get(kind, (None, ""))
            if key != self.entity_description.key:
                return
        attributes = {k: v for k, v in data.items() if k != "config_entry_id"}
        self._trigger_event(event_type, attributes)
        self.async_write_ha_state()
