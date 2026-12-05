"""openGym Tracker: workouts, streaks and rewards from openGym in Home Assistant."""

from __future__ import annotations

from homeassistant.const import CONF_API_TOKEN, CONF_URL, CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .api import OpenGymClient
from .const import CONF_WEBHOOK_ID, CONF_WEBHOOK_SECRET, DOMAIN, STORAGE_VERSION
from .coordinator import OpenGymConfigEntry, OpenGymCoordinator
from .services import async_setup_services
from .webhook import async_register_webhook, async_unregister_webhook

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.EVENT, Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration (actions are registered once)."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: OpenGymConfigEntry) -> bool:
    """Set up one openGym profile."""
    session = async_get_clientsession(hass, entry.data.get(CONF_VERIFY_SSL, True))
    client = OpenGymClient(session, entry.data[CONF_URL], entry.data[CONF_API_TOKEN])
    coordinator = OpenGymCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if secret := entry.options.get(CONF_WEBHOOK_SECRET):
        webhook_id = entry.data[CONF_WEBHOOK_ID]
        async_register_webhook(hass, entry, webhook_id, secret)
        entry.async_on_unload(lambda: async_unregister_webhook(hass, webhook_id))
    entry.async_on_unload(coordinator.async_shutdown_timers)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OpenGymConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_flush()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: OpenGymConfigEntry) -> None:
    """Forget what we stored for a removed entry."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
