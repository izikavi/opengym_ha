"""Config flow for openGym Tracker."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any
from urllib.parse import urlsplit

from homeassistant.components import webhook
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_TOKEN, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from .api import (
    OpenGymAuthError,
    OpenGymClient,
    OpenGymConnectionError,
    OpenGymError,
    OpenGymScopeError,
    normalize_url,
    token_can_read_workouts,
)
from .const import (
    CONF_AI_PERSONA,
    CONF_AI_TASK_ENTITY,
    CONF_AUTO_MESSAGES,
    CONF_SCAN_INTERVAL,
    CONF_STREAK_FREEZES,
    CONF_STREAK_REQUIRES_GOAL,
    CONF_WEBHOOK_ID,
    CONF_WEBHOOK_SECRET,
    CONF_WEEK_START,
    CONF_WEEKLY_GOAL,
    DEFAULT_AI_PERSONA,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STREAK_FREEZES,
    DEFAULT_WEEK_START,
    DEFAULT_WEEKLY_GOAL,
    DOMAIN,
    WEEK_STARTS,
)

_LOGGER = logging.getLogger(__name__)

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


async def _validate(
    hass: HomeAssistant, url: str, token: str, verify_ssl: bool
) -> tuple[str, dict[str, Any]]:
    """Return (normalized url, /api/token/me answer) or raise."""
    url = normalize_url(url)
    client = OpenGymClient(async_get_clientsession(hass, verify_ssl), url, token)
    me = await client.async_get_me()
    if not token_can_read_workouts(me.get("token")):
        raise OpenGymScopeError("token cannot read workouts")
    return url, me


def _unique_id(url: str, me: dict[str, Any]) -> str:
    return f"{urlsplit(url).netloc.lower()}_{me['user'].get('id')}"


def _errors_for(err: Exception) -> str:
    if isinstance(err, ValueError):
        return "invalid_url"
    if isinstance(err, OpenGymAuthError):
        return "invalid_auth"
    if isinstance(err, OpenGymScopeError):
        return "missing_scope"
    if isinstance(err, OpenGymConnectionError):
        return "cannot_connect"
    if isinstance(err, OpenGymError):
        _LOGGER.warning("openGym answered unexpectedly: %s", err)
        return "not_opengym"
    _LOGGER.exception("Unexpected error while connecting to openGym")
    return "unknown"


class OpenGymConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for openGym Tracker."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: Any) -> OpenGymOptionsFlow:
        """Return the options flow."""
        return OpenGymOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the server address and an API token."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                url, me = await _validate(
                    self.hass,
                    user_input[CONF_URL],
                    user_input[CONF_API_TOKEN],
                    user_input[CONF_VERIFY_SSL],
                )
            except Exception as err:
                errors["base"] = _errors_for(err)
            else:
                await self.async_set_unique_id(_unique_id(url, me))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=me["user"].get("name") or "openGym",
                    data={
                        CONF_URL: url,
                        CONF_API_TOKEN: user_input[CONF_API_TOKEN].strip(),
                        CONF_VERIFY_SSL: user_input[CONF_VERIFY_SSL],
                        CONF_WEBHOOK_ID: webhook.async_generate_id(),
                    },
                    options={
                        CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
                        CONF_WEEKLY_GOAL: DEFAULT_WEEKLY_GOAL,
                        CONF_WEEK_START: DEFAULT_WEEK_START,
                        CONF_STREAK_FREEZES: DEFAULT_STREAK_FREEZES,
                        CONF_STREAK_REQUIRES_GOAL: False,
                        CONF_AUTO_MESSAGES: True,
                    },
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_URL): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
                vol.Required(CONF_API_TOKEN): PASSWORD,
                vol.Required(CONF_VERIFY_SSL, default=True): BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The token expired or was revoked."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new token."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                url, me = await _validate(
                    self.hass,
                    entry.data[CONF_URL],
                    user_input[CONF_API_TOKEN],
                    entry.data.get(CONF_VERIFY_SSL, True),
                )
            except Exception as err:
                errors["base"] = _errors_for(err)
            else:
                await self.async_set_unique_id(_unique_id(url, me))
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={CONF_API_TOKEN: user_input[CONF_API_TOKEN].strip()},
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_TOKEN): PASSWORD}),
            description_placeholders={"url": entry.data[CONF_URL]},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the server address or token."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                url, me = await _validate(
                    self.hass,
                    user_input[CONF_URL],
                    user_input[CONF_API_TOKEN],
                    user_input[CONF_VERIFY_SSL],
                )
            except Exception as err:
                errors["base"] = _errors_for(err)
            else:
                await self.async_set_unique_id(_unique_id(url, me))
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_URL: url,
                        CONF_API_TOKEN: user_input[CONF_API_TOKEN].strip(),
                        CONF_VERIFY_SSL: user_input[CONF_VERIFY_SSL],
                    },
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_URL): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
                vol.Required(CONF_API_TOKEN): PASSWORD,
                vol.Required(CONF_VERIFY_SSL): BooleanSelector(),
            }
        )
        suggested = user_input or {
            CONF_URL: entry.data[CONF_URL],
            CONF_VERIFY_SSL: entry.data.get(CONF_VERIFY_SSL, True),
        }
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )


def _webhook_urls(hass: HomeAssistant, webhook_id: str) -> str:
    path = webhook.async_generate_path(webhook_id)
    urls: list[str] = []
    for kwargs in ({"allow_external": False}, {"allow_internal": False}):
        try:
            url = f"{get_url(hass, **kwargs)}{path}"
        except NoURLAvailableError:
            continue
        if url not in urls:
            urls.append(url)
    if not urls:
        return f"`<your Home Assistant address>{path}`"
    return "\n".join(f"- `{url}`" for url in urls)


class OpenGymOptionsFlow(OptionsFlowWithReload):
    """Options: goals and streak rules, AI messages, webhooks."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options menu."""
        return self.async_show_menu(
            step_id="init", menu_options=["settings", "messages", "webhook"]
        )

    def _save(self, user_input: dict[str, Any], keys: list[str]) -> ConfigFlowResult:
        options = dict(self.config_entry.options)
        for key in keys:
            value = user_input.get(key)
            if value in (None, ""):
                options.pop(key, None)
            else:
                options[key] = value
        return self.async_create_entry(data=options)

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Goals, streak rules and polling."""
        if user_input is not None:
            user_input[CONF_SCAN_INTERVAL] = int(user_input[CONF_SCAN_INTERVAL])
            user_input[CONF_WEEKLY_GOAL] = int(user_input[CONF_WEEKLY_GOAL])
            user_input[CONF_STREAK_FREEZES] = int(user_input[CONF_STREAK_FREEZES])
            return self._save(
                user_input,
                [
                    CONF_WEEKLY_GOAL,
                    CONF_WEEK_START,
                    CONF_STREAK_FREEZES,
                    CONF_STREAK_REQUIRES_GOAL,
                    CONF_SCAN_INTERVAL,
                ],
            )
        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_WEEKLY_GOAL,
                    default=options.get(CONF_WEEKLY_GOAL, DEFAULT_WEEKLY_GOAL),
                ): NumberSelector(
                    NumberSelectorConfig(min=1, max=14, step=1, mode=NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_WEEK_START,
                    default=options.get(CONF_WEEK_START, DEFAULT_WEEK_START),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=list(WEEK_STARTS),
                        translation_key=CONF_WEEK_START,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_STREAK_FREEZES,
                    default=str(options.get(CONF_STREAK_FREEZES, DEFAULT_STREAK_FREEZES)),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=["0", "1", "2"],
                        translation_key=CONF_STREAK_FREEZES,
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Required(
                    CONF_STREAK_REQUIRES_GOAL,
                    default=options.get(CONF_STREAK_REQUIRES_GOAL, False),
                ): BooleanSelector(),
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=60,
                        step=1,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="settings", data_schema=schema)

    async def async_step_messages(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """AI messages."""
        if user_input is not None:
            return self._save(
                user_input, [CONF_AI_TASK_ENTITY, CONF_AI_PERSONA, CONF_AUTO_MESSAGES]
            )
        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(CONF_AI_TASK_ENTITY): EntitySelector(
                    EntitySelectorConfig(domain="ai_task")
                ),
                vol.Optional(CONF_AI_PERSONA): TextSelector(),
                vol.Required(
                    CONF_AUTO_MESSAGES, default=options.get(CONF_AUTO_MESSAGES, True)
                ): BooleanSelector(),
            }
        )
        suggested = {
            CONF_AI_TASK_ENTITY: options.get(CONF_AI_TASK_ENTITY),
            CONF_AI_PERSONA: options.get(CONF_AI_PERSONA, DEFAULT_AI_PERSONA),
        }
        return self.async_show_form(
            step_id="messages",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
        )

    async def async_step_webhook(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Signed webhooks from openGym for instant updates."""
        if user_input is not None:
            if secret := user_input.get(CONF_WEBHOOK_SECRET):
                user_input[CONF_WEBHOOK_SECRET] = secret.strip()
            return self._save(user_input, [CONF_WEBHOOK_SECRET])
        schema = vol.Schema({vol.Optional(CONF_WEBHOOK_SECRET): PASSWORD})
        return self.async_show_form(
            step_id="webhook",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                {CONF_WEBHOOK_SECRET: self.config_entry.options.get(CONF_WEBHOOK_SECRET)},
            ),
            description_placeholders={
                "urls": _webhook_urls(self.hass, self.config_entry.data[CONF_WEBHOOK_ID])
            },
        )
