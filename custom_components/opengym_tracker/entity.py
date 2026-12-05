"""Base entity for openGym Tracker."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import OpenGymCoordinator


class OpenGymEntity(CoordinatorEntity[OpenGymCoordinator]):
    """An entity that belongs to one openGym profile."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: OpenGymCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        base_id = entry.unique_id or entry.entry_id
        self._attr_unique_id = f"{base_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, base_id)},
            name=f"openGym {coordinator.user_name}",
            manufacturer=MANUFACTURER,
            model="Workout profile",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=coordinator.client.base_url,
        )
