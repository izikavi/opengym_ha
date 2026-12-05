"""Actions for openGym Tracker."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_EXTRA_INSTRUCTIONS,
    ATTR_PERIOD,
    ATTR_USE_AI,
    DOMAIN,
    PERIODS,
    SERVICE_GENERATE_MESSAGE,
)
from .coordinator import OpenGymCoordinator

GENERATE_MESSAGE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_PERIOD, default="week"): vol.In(PERIODS),
        vol.Optional(ATTR_USE_AI, default=True): cv.boolean,
        vol.Optional(ATTR_EXTRA_INSTRUCTIONS): cv.string,
    }
)


def _coordinator(hass: HomeAssistant, entry_id: str | None) -> OpenGymCoordinator:
    entries = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]
    if entry_id:
        entries = [entry for entry in entries if entry.entry_id == entry_id]
        if not entries:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="entry_not_loaded",
                translation_placeholders={"entry_id": entry_id},
            )
    if not entries:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_entries")
    if len(entries) > 1 and not entry_id:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="choose_entry")
    return entries[0].runtime_data


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""

    async def generate_message(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
        if coordinator.data is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_data")
        result: dict[str, Any] = await coordinator.async_generate_message(
            call.data[ATTR_PERIOD],
            use_ai=call.data[ATTR_USE_AI],
            extra_instructions=call.data.get(ATTR_EXTRA_INSTRUCTIONS),
        )
        return result if call.return_response else None

    hass.services.async_register(
        DOMAIN,
        SERVICE_GENERATE_MESSAGE,
        generate_message,
        schema=GENERATE_MESSAGE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
