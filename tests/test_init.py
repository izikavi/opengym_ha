"""Tests for setup, sensors, activity detection and actions."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceResponse
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.opengym_tracker.const import (
    CONF_AI_TASK_ENTITY,
    DOMAIN,
    EVENT_MESSAGE,
    EVENT_PERSONAL_RECORD,
    EVENT_REWARD,
    EVENT_WEIGH_IN,
    EVENT_WORKOUT_FINISHED,
)

from .conftest import NOW, URL, FakeServer, make_state, make_workout


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up the config entry."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    """Return the entity id for a key."""
    registry = er.async_get(hass)
    found = registry.async_get_entity_id(platform, DOMAIN, f"gym.example.com_u_1_{key}")
    assert found, key
    return found


@pytest.fixture(autouse=True)
def frozen_now(freezer: FrozenDateTimeFactory) -> FrozenDateTimeFactory:
    """Freeze time on Saturday 5 Dec 2026, 18:00."""
    freezer.move_to(NOW)
    return freezer


async def test_setup_and_sensors(
    hass: HomeAssistant, config_entry: MockConfigEntry, server: FakeServer
) -> None:
    """The entry loads and sensors show the profile's numbers."""
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    def state(platform: str, key: str):
        return hass.states.get(entity_id(hass, platform, key))

    assert state("sensor", "workouts_this_week").state == "2"
    assert state("sensor", "workouts_this_week").attributes["remaining"] == 1
    assert state("sensor", "weekly_goal_progress").state == "67"
    assert state("sensor", "total_workouts").state == "17"
    volume = state("sensor", "volume_this_week")
    assert volume.state == "6000.0"
    assert volume.attributes["unit_of_measurement"] == "kg"
    assert volume.attributes["comparison"] == "about the weight of an African elephant"
    assert state("sensor", "total_volume").state == "51000.0"
    assert state("sensor", "week_streak").state == "8"
    assert state("sensor", "week_streak").attributes["freezes_available"] == 1
    assert state("sensor", "body_weight").state == "80.0"
    assert state("sensor", "todays_plan").state == "Legs"
    assert state("sensor", "rewards_earned").state == "10"
    assert state("sensor", "latest_reward").state == "Fifty Tonnes"
    assert state("sensor", "next_reward").state != "unknown"
    assert state("sensor", "last_workout").attributes["name"] == "Push"
    assert state("binary_sensor", "trained_today").state == "off"
    assert state("binary_sensor", "weekly_goal_met").state == "off"
    assert state("binary_sensor", "workout_in_progress").state == "off"
    device_name = "openGym Izik"
    assert state("sensor", "week_streak").name == f"{device_name} Week streak"

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_first_sync_announces_nothing(
    hass: HomeAssistant, config_entry: MockConfigEntry, server: FakeServer
) -> None:
    """History is not replayed as events."""
    events = async_capture_events(hass, EVENT_WORKOUT_FINISHED)
    rewards = async_capture_events(hass, EVENT_REWARD)
    await setup_entry(hass, config_entry)
    assert events == []
    assert rewards == []


async def test_new_workout_is_announced(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    server: FakeServer,
    frozen_now: FrozenDateTimeFactory,
) -> None:
    """A new workout fires events, rewards and a message."""
    await setup_entry(hass, config_entry)
    finished = async_capture_events(hass, EVENT_WORKOUT_FINISHED)
    records = async_capture_events(hass, EVENT_PERSONAL_RECORD)
    rewards = async_capture_events(hass, EVENT_REWARD)
    messages = async_capture_events(hass, EVENT_MESSAGE)
    weigh_ins = async_capture_events(hass, EVENT_WEIGH_IN)

    state = make_state()
    state["workouts"].append(make_workout(date(2026, 12, 5), volume=6000, prs=["c_curl"]))
    state["bodyweight"].append({"d": "2026-12-05", "w": 79.6})
    # An old workout typed in late is remembered but not announced.
    state["workouts"].append(make_workout(date(2026, 11, 3)))
    server.update(state)

    frozen_now.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert len(finished) == 1
    data = finished[0].data
    assert data["workout_id"] == "w_2026-12-05"
    assert data["volume"] == 6000
    assert data["comparison"] == "about the weight of an African elephant"
    assert data["records"] == ["Cable curl"]
    assert data["week_streak"] == 9  # the late workout fills the missed week
    assert data["profile"] == "Izik"

    assert len(records) == 1
    assert records[0].data["exercises"] == ["Cable curl"]

    titles = {event.data["title"] for event in rewards}
    assert titles == {"Heavy Day", "Consistent"}

    assert len(weigh_ins) == 1
    assert weigh_ins[0].data["weight"] == 79.6

    assert len(messages) == 1
    assert messages[0].data["source"] == "builtin"
    assert "Heavy Day" in messages[0].data["message"]

    trained = hass.states.get(entity_id(hass, "binary_sensor", "trained_today"))
    assert trained.state == "on"
    goal = hass.states.get(entity_id(hass, "binary_sensor", "weekly_goal_met"))
    assert goal.state == "on"
    coach = hass.states.get(entity_id(hass, "sensor", "coach_message"))
    assert coach.attributes["kind"] == "workout"
    workout_event = hass.states.get(entity_id(hass, "event", "workout"))
    assert workout_event.attributes["event_type"] == "finished"
    reward_event = hass.states.get(entity_id(hass, "event", "reward"))
    assert reward_event.attributes["event_type"] == "earned"

    # Nothing new on the next poll.
    frozen_now.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(finished) == 1
    assert len(rewards) == 2


async def test_generate_message_builtin(
    hass: HomeAssistant, config_entry: MockConfigEntry, server: FakeServer
) -> None:
    """The action returns a recap and updates the coach sensor."""
    await setup_entry(hass, config_entry)
    response: ServiceResponse = await hass.services.async_call(
        DOMAIN, "generate_message", {"period": "week"}, blocking=True, return_response=True
    )
    assert response is not None
    assert response["source"] == "builtin"
    assert "This week you did 2 workouts" in response["message"]
    assert response["facts"]["comparison"] == "about the weight of an African elephant"
    coach = hass.states.get(entity_id(hass, "sensor", "coach_message"))
    assert coach.state.startswith("📊 This week")


async def test_generate_message_ai(
    hass: HomeAssistant, config_entry: MockConfigEntry, server: FakeServer
) -> None:
    """With an AI Task entity the message comes from ai_task.generate_data."""
    calls: list[dict[str, Any]] = []

    async def fake_generate(call):
        calls.append(dict(call.data))
        return {"conversation_id": "1", "data": "You lifted an elephant! 🐘"}

    from homeassistant.core import SupportsResponse

    hass.services.async_register(
        "ai_task", "generate_data", fake_generate, supports_response=SupportsResponse.ONLY
    )
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, CONF_AI_TASK_ENTITY: "ai_task.gemini"}
    )
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    response = await hass.services.async_call(
        DOMAIN,
        "generate_message",
        {"period": "last_workout", "extra_instructions": "Mention leg day."},
        blocking=True,
        return_response=True,
    )
    assert response["message"] == "You lifted an elephant! 🐘"
    assert response["source"] == "ai"
    assert calls[0]["entity_id"] == "ai_task.gemini"
    assert "Mention leg day." in calls[0]["instructions"]
    assert '"name": "Push"' in calls[0]["instructions"]


async def test_auth_failure_starts_reauth(
    hass: HomeAssistant, config_entry: MockConfigEntry, aioclient_mock
) -> None:
    """A refused token asks the user for a new one."""
    aioclient_mock.get(f"{URL}/api/token/me", status=401, json={"error": "token not accepted"})
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(flow["context"]["source"] == "reauth" for flow in flows)


async def test_server_down_retries(
    hass: HomeAssistant, config_entry: MockConfigEntry, aioclient_mock
) -> None:
    """An unreachable server retries setup later."""
    aioclient_mock.get(f"{URL}/api/token/me", exc=TimeoutError())
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_diagnostics(
    hass: HomeAssistant, config_entry: MockConfigEntry, server: FakeServer
) -> None:
    """Diagnostics redact secrets."""
    from custom_components.opengym_tracker.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    await setup_entry(hass, config_entry)
    diag = await async_get_config_entry_diagnostics(hass, config_entry)
    assert diag["entry"]["data"]["api_token"] == "**REDACTED**"
    assert diag["total_workouts"] == 17
