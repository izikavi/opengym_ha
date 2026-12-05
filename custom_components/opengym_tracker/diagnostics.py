"""Diagnostics for openGym Tracker."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import HomeAssistant

from .const import CONF_WEBHOOK_ID, CONF_WEBHOOK_SECRET
from .coordinator import OpenGymConfigEntry

TO_REDACT = {CONF_API_TOKEN, CONF_WEBHOOK_ID, CONF_WEBHOOK_SECRET}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: OpenGymConfigEntry
) -> dict[str, Any]:
    """Return diagnostics (counts only: no workout contents)."""
    coordinator = entry.runtime_data
    data = coordinator.data
    stats = data.stats if data else None
    state = coordinator._state or {}
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "state_keys": sorted(state),
        "counts": {
            key: len(value) for key, value in state.items() if isinstance(value, (list, dict))
        },
        "unit": stats.unit if stats else None,
        "total_workouts": stats.total_workouts if stats else None,
        "week_streak": stats.week_streak if stats else None,
        "rewards_earned": len(data.earned) if data else None,
        "last_webhook": coordinator.last_webhook.isoformat() if coordinator.last_webhook else None,
        "last_webhook_event": coordinator.last_webhook_event,
        "webhook_enabled": bool(entry.options.get(CONF_WEBHOOK_SECRET)),
        "ai_messages": bool(coordinator.ai_entity),
        "last_update_success": coordinator.last_update_success,
    }
