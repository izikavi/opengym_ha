"""Tests for openGym's signed webhooks."""

from __future__ import annotations

from datetime import date, timedelta
import hashlib
import hmac
import json
import time
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.opengym_tracker.const import (
    CONF_WEBHOOK_SECRET,
    DOMAIN,
    EVENT_MESSAGE,
    EVENT_PERSONAL_RECORD,
    EVENT_REWARD,
    EVENT_WORKOUT_FINISHED,
    EVENT_WORKOUT_STARTED,
)

from .conftest import NOW, FakeServer, make_state, make_workout

SECRET = "ogwh_test-secret"
WEBHOOK_URL = "/api/webhook/test-webhook-id"


def signed(body: dict[str, Any], secret: str = SECRET) -> tuple[bytes, dict[str, str]]:
    """Return a body and headers signed like openGym does."""
    raw = json.dumps(body).encode()
    stamp = str(int(time.time()))
    sig = hmac.new(secret.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return raw, {
        "Content-Type": "application/json",
        "X-OpenGym-Signature": f"t={stamp},v1={sig}",
        "X-OpenGym-Event": body.get("type", ""),
        "X-OpenGym-Delivery": body.get("id", ""),
    }


@pytest.fixture(autouse=True)
def frozen_now(freezer: FrozenDateTimeFactory) -> FrozenDateTimeFactory:
    """Freeze time on Saturday 5 Dec 2026, 18:00."""
    freezer.move_to(NOW)
    return freezer


@pytest.fixture
async def client(
    hass: HomeAssistant, hass_client_no_auth, config_entry: MockConfigEntry, server: FakeServer
):
    """Set up the entry with webhooks on and return an HTTP client."""
    assert await async_setup_component(hass, "webhook", {})
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, CONF_WEBHOOK_SECRET: SECRET}
    )
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return await hass_client_no_auth()


def entity_state(hass: HomeAssistant, platform: str, key: str):
    """Return the state for a key."""
    registry = er.async_get(hass)
    found = registry.async_get_entity_id(platform, DOMAIN, f"gym.example.com_u_1_{key}")
    return hass.states.get(found)


async def test_bad_signature_is_rejected(hass: HomeAssistant, client) -> None:
    """Unsigned or wrongly signed deliveries get 401."""
    events = async_capture_events(hass, EVENT_WORKOUT_STARTED)
    raw, headers = signed({"type": "workout.started", "id": "evt_1"}, secret="wrong")
    resp = await client.post(WEBHOOK_URL, data=raw, headers=headers)
    assert resp.status == 401
    resp = await client.post(WEBHOOK_URL, data=raw)
    assert resp.status == 401
    await hass.async_block_till_done()
    assert events == []


async def test_workout_started_and_finished(
    hass: HomeAssistant, client, server: FakeServer
) -> None:
    """Started turns the in-progress sensor on; finished announces with names."""
    started = async_capture_events(hass, EVENT_WORKOUT_STARTED)
    finished = async_capture_events(hass, EVENT_WORKOUT_FINISHED)
    records = async_capture_events(hass, EVENT_PERSONAL_RECORD)
    messages = async_capture_events(hass, EVENT_MESSAGE)

    body = {
        "version": 1,
        "id": "evt_start",
        "type": "workout.started",
        "createdAt": "2026-12-06T01:30:00.000Z",
        "data": {
            "workout": {
                "id": "w_2026-12-05",
                "name": "Legs",
                "date": "2026-12-05",
                "startedAt": "2026-12-06T01:30:00.000Z",
                "routine": {"id": "r_legs", "name": "Legs"},
                "unit": "kg",
                "exercises": [{"id": "0043", "name": "barbell full squat"}],
            }
        },
    }
    raw, headers = signed(body)
    resp = await client.post(WEBHOOK_URL, data=raw, headers=headers)
    assert resp.status == 200
    await hass.async_block_till_done()
    assert len(started) == 1
    assert started[0].data["name"] == "Legs"
    in_progress = entity_state(hass, "binary_sensor", "workout_in_progress")
    assert in_progress.state == "on"
    assert in_progress.attributes["routine"] == "Legs"

    # The same delivery again is ignored.
    resp = await client.post(WEBHOOK_URL, data=raw, headers=headers)
    await hass.async_block_till_done()
    assert len(started) == 1

    # The workout syncs, then the finished webhook arrives (bare payload form).
    state = make_state()
    workout = make_workout(date(2026, 12, 5), volume=8420, prs=["0043"])
    state["workouts"].append(workout)
    server.update(state)
    body = {
        "type": "workout.finished",
        "id": "evt_finish",
        "workout": {
            "id": "w_2026-12-05",
            "name": "Legs",
            "date": "2026-12-05",
            "durationMin": 61,
            "unit": "kg",
            "totals": {"exercises": 5, "sets": 17, "reps": 140, "volume": 8420},
            "exercises": [{"id": "0043", "name": "barbell full squat", "sets": []}],
            "records": [{"id": "0043", "name": "barbell full squat"}],
        },
    }
    raw, headers = signed(body)
    resp = await client.post(WEBHOOK_URL, data=raw, headers=headers)
    assert resp.status == 200
    await hass.async_block_till_done()

    assert entity_state(hass, "binary_sensor", "workout_in_progress").state == "off"
    assert len(finished) == 1
    data = finished[0].data
    assert data["name"] == "Legs"
    assert data["duration_min"] == 61
    assert data["sets"] == 17
    assert data["records"] == ["barbell full squat"]
    assert data["comparison"] == "about the weight of a T. rex"
    assert len(records) == 1
    assert records[0].data["exercises"] == ["barbell full squat"]
    assert len(messages) == 1
    assert "T. rex" in messages[0].data["message"]

    webhook_sensor = entity_state(hass, "sensor", "last_webhook")
    assert webhook_sensor is None  # disabled by default


async def test_finished_before_sync(
    hass: HomeAssistant, client, server: FakeServer, frozen_now: FrozenDateTimeFactory
) -> None:
    """A finished workout not yet in the document is announced from the webhook."""
    finished = async_capture_events(hass, EVENT_WORKOUT_FINISHED)
    body = {
        "type": "workout.finished",
        "id": "evt_x",
        "data": {
            "workout": {
                "id": "w_new",
                "name": "Pull",
                "date": "2026-12-05",
                "durationMin": 45,
                "unit": "kg",
                "totals": {"sets": 12, "volume": 975},
            }
        },
    }
    raw, headers = signed(body)
    resp = await client.post(WEBHOOK_URL, data=raw, headers=headers)
    assert resp.status == 200
    await hass.async_block_till_done()
    assert len(finished) == 1
    assert finished[0].data["comparison"] == "about the weight of a small car"

    # When the workout syncs later it is not announced again, but the reward
    # it earns is, with its own message.
    rewards = async_capture_events(hass, EVENT_REWARD)
    messages = async_capture_events(hass, EVENT_MESSAGE)
    state = make_state()
    late = make_workout(date(2026, 12, 5), volume=5200)
    late["id"] = "w_new"
    state["workouts"].append(late)
    server.update(state)
    frozen_now.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(finished) == 1
    assert {event.data["title"] for event in rewards} == {"Heavy Day", "Consistent"}
    assert len(messages) == 1
    assert messages[0].data["kind"] == "reward"
    assert "Heavy Day" in messages[0].data["message"]


async def test_test_delivery(hass: HomeAssistant, client) -> None:
    """A test delivery is accepted without firing activity."""
    started = async_capture_events(hass, EVENT_WORKOUT_STARTED)
    raw, headers = signed({"type": "workout.started", "id": "evt_t", "test": True, "data": {}})
    resp = await client.post(WEBHOOK_URL, data=raw, headers=headers)
    assert resp.status == 200
    await hass.async_block_till_done()
    assert started == []
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.runtime_data.last_webhook_event == "workout.started (test)"

    # Unloading removes the webhook.
    assert await hass.config_entries.async_unload(entry.entry_id)
    resp = await client.post(WEBHOOK_URL, data=raw, headers=headers)
    assert resp.status == 200  # HA answers unknown webhooks with 200 and ignores them
    assert entry.state.value == "not_loaded"
