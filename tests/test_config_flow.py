"""Tests for the config and options flows."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.const import CONF_API_TOKEN, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.opengym_tracker.const import (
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
    DOMAIN,
)

from .conftest import TOKEN, URL, FakeServer

USER_INPUT = {CONF_URL: f"{URL}/api/", CONF_API_TOKEN: f" {TOKEN} ", CONF_VERIFY_SSL: True}


@pytest.fixture(autouse=True)
def no_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not set the entry up after the flow."""

    async def fake_setup(hass, entry) -> bool:
        return True

    monkeypatch.setattr("custom_components.opengym_tracker.async_setup_entry", fake_setup)
    monkeypatch.setattr("custom_components.opengym_tracker.async_unload_entry", fake_setup)


async def test_user_flow(hass: HomeAssistant, server: FakeServer) -> None:
    """A valid token creates an entry named after the profile."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Izik"
    assert result["data"][CONF_URL] == URL
    assert result["data"][CONF_API_TOKEN] == TOKEN
    assert len(result["data"][CONF_WEBHOOK_ID]) == 64
    assert result["options"][CONF_WEEKLY_GOAL] == 3
    assert result["result"].unique_id == "gym.example.com_u_1"


async def test_duplicate(hass: HomeAssistant, server: FakeServer, config_entry) -> None:
    """The same profile cannot be added twice."""
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("status", "json", "exc", "error"),
    [
        (401, {"error": "token not accepted"}, None, "invalid_auth"),
        (403, {"error": "scope"}, None, "missing_scope"),
        (200, {"unexpected": True}, None, "not_opengym"),
        (None, None, TimeoutError(), "cannot_connect"),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status,
    json,
    exc,
    error: str,
) -> None:
    """Errors are shown on the form."""
    if exc is not None:
        aioclient_mock.get(f"{URL}/api/token/me", exc=exc)
    else:
        aioclient_mock.get(f"{URL}/api/token/me", status=status, json=json)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}


async def test_token_without_workout_scope(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A token that cannot see workouts is refused."""
    aioclient_mock.get(
        f"{URL}/api/token/me",
        json={"user": {"id": "u_1", "name": "Izik"}, "token": {"scopes": {"bodyweight": "view"}}},
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["errors"] == {"base": "missing_scope"}


async def test_invalid_url(hass: HomeAssistant) -> None:
    """A garbage address is refused."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_URL: "https://"}
    )
    assert result["errors"] == {"base": "invalid_url"}


async def test_reauth(
    hass: HomeAssistant, server: FakeServer, config_entry: MockConfigEntry
) -> None:
    """A new token replaces the old one."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: "ogt_new"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_API_TOKEN] == "ogt_new"


async def test_reauth_wrong_account(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A token of another profile is refused."""
    aioclient_mock.get(f"{URL}/api/token/me", json={"user": {"id": "u_2", "name": "Someone"}})
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: "ogt_other"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"


async def test_reconfigure(
    hass: HomeAssistant, server: FakeServer, config_entry: MockConfigEntry
) -> None:
    """The connection can be changed."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: URL, CONF_API_TOKEN: "ogt_2", CONF_VERIFY_SSL: False}
    )
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_VERIFY_SSL] is False
    assert config_entry.data[CONF_API_TOKEN] == "ogt_2"


async def test_options(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Each options page saves its own fields."""
    config_entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "settings"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_WEEKLY_GOAL: 4,
            CONF_WEEK_START: "sunday",
            CONF_STREAK_FREEZES: "1",
            CONF_STREAK_REQUIRES_GOAL: True,
            CONF_SCAN_INTERVAL: 10,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options[CONF_WEEKLY_GOAL] == 4
    assert config_entry.options[CONF_STREAK_FREEZES] == 1
    assert config_entry.options[CONF_WEEK_START] == "sunday"

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "messages"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_AI_TASK_ENTITY: "ai_task.gemini",
            CONF_AI_PERSONA: "a drill sergeant",
            CONF_AUTO_MESSAGES: False,
        },
    )
    assert config_entry.options[CONF_AI_TASK_ENTITY] == "ai_task.gemini"
    assert config_entry.options[CONF_WEEKLY_GOAL] == 4  # kept

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "webhook"}
    )
    assert "/api/webhook/test-webhook-id" in result["description_placeholders"]["urls"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_WEBHOOK_SECRET: " ogwh_abc "}
    )
    assert config_entry.options[CONF_WEBHOOK_SECRET] == "ogwh_abc"

    # Clearing the AI entity removes it.
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "messages"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_AUTO_MESSAGES: True}
    )
    assert CONF_AI_TASK_ENTITY not in config_entry.options
