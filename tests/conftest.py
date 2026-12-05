"""Shared fixtures for openGym Tracker tests."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.const import CONF_API_TOKEN, CONF_URL, CONF_VERIFY_SSL
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.opengym_tracker.const import (
    CONF_AUTO_MESSAGES,
    CONF_SCAN_INTERVAL,
    CONF_STREAK_FREEZES,
    CONF_WEBHOOK_ID,
    CONF_WEEK_START,
    CONF_WEEKLY_GOAL,
    DOMAIN,
)

TZ = ZoneInfo("US/Pacific")
# Saturday 5 December 2026, 18:00 in the test time zone.
NOW = datetime(2026, 12, 5, 18, 0, tzinfo=TZ)
URL = "https://gym.example.com"
TOKEN = "ogt_test-token"

# Workouts per week, weeks starting Monday 5 Oct 2026; week 5 is missed.
WEEKS = [
    (date(2026, 10, 5), [0, 2]),
    (date(2026, 10, 12), [1]),
    (date(2026, 10, 19), [0, 2, 4]),
    (date(2026, 10, 26), [3]),
    (date(2026, 11, 2), []),
    (date(2026, 11, 9), [0, 1, 3]),
    (date(2026, 11, 16), [1, 4]),
    (date(2026, 11, 23), [0, 2, 4]),
    (date(2026, 11, 30), [0, 2]),
]
PR_WORKOUTS = {"w_2026-10-19", "w_2026-11-09", "w_2026-11-25"}


def ms(moment: datetime) -> int:
    """Return epoch milliseconds."""
    return int(moment.timestamp() * 1000)


def make_workout(
    day: date, *, volume: float = 3000, prs: list[str] | None = None, hour: int = 17
) -> dict[str, Any]:
    """Return a workout in openGym's state format."""
    start = datetime(day.year, day.month, day.day, hour, 0, tzinfo=TZ)
    end = start + timedelta(minutes=60)
    return {
        "id": f"w_{day.isoformat()}",
        "d": day.isoformat(),
        "start": ms(start),
        "end": ms(end),
        "routineId": "r_push",
        "name": "Push",
        "bw": 80,
        "vol": volume,
        "prs": prs or [],
        "entries": [
            {
                "id": "0025",
                "topW": 80,
                "sets": [
                    {"w": 40, "r": 10, "done": True, "warmup": True},
                    {"w": 80, "r": 6, "done": True, "rir": 2},
                    {"w": 80, "r": 6, "done": True},
                    {"w": 80, "r": 5, "done": False},
                ],
            },
            {"id": "c_curl", "topW": 20, "sets": [{"w": 20, "r": 12, "done": True}]},
        ],
        "_ts": ms(end),
    }


def make_state() -> dict[str, Any]:
    """Return a profile document with 17 workouts over 9 weeks."""
    workouts = []
    for monday, offsets in WEEKS:
        for offset in offsets:
            day = monday + timedelta(days=offset)
            workout_id = f"w_{day.isoformat()}"
            workouts.append(make_workout(day, prs=["0025"] if workout_id in PR_WORKOUTS else None))
    deleted = make_workout(date(2026, 12, 1))
    deleted["id"] = "w_deleted"
    workouts.append(deleted)
    return {
        "_rev": 41,
        "unit": "kg",
        "workouts": workouts,
        "routines": [
            {"id": "r_push", "name": "Push"},
            {"id": "r_pull", "name": "Pull"},
            {"id": "r_legs", "name": "Legs"},
        ],
        "week": {"1": "r_push", "3": "r_pull", "5": "r_legs", "6": "rest"},
        "dayPlan": {"2026-12-05": "r_legs"},
        "bodyweight": [
            {"d": "2026-11-01", "w": 82.0, "t": 1},
            {"d": "2026-11-28", "w": 80.5, "t": 1},
            {"d": "2026-12-05", "w": 80.0, "t": 1},
        ],
        "customEx": [{"id": "c_curl", "name": "Cable curl"}],
        "deleted": {"workouts": {"w_deleted": 1764000000000, "w_back": -5}},
    }


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading custom integrations in all tests."""


@pytest.fixture
def state() -> dict[str, Any]:
    """Return a fresh profile document."""
    return make_state()


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Return a config entry for the test profile."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Izik",
        unique_id="gym.example.com_u_1",
        data={
            CONF_URL: URL,
            CONF_API_TOKEN: TOKEN,
            CONF_VERIFY_SSL: True,
            CONF_WEBHOOK_ID: "test-webhook-id",
        },
        options={
            CONF_SCAN_INTERVAL: 5,
            CONF_WEEKLY_GOAL: 3,
            CONF_WEEK_START: "monday",
            CONF_STREAK_FREEZES: 2,
            CONF_AUTO_MESSAGES: True,
        },
    )


class FakeServer:
    """Serves the openGym token API from an in-memory document."""

    def __init__(self, aioclient_mock: AiohttpClientMocker, state: dict[str, Any]) -> None:
        """Initialize."""
        self.mock = aioclient_mock
        self.state = state
        self.rev = 41
        self.register()

    def register(self) -> None:
        """(Re)register the mocked routes."""
        self.mock.clear_requests()
        self.mock.get(
            f"{URL}/api/token/me",
            json={
                "user": {"id": "u_1", "name": "Izik"},
                "token": {
                    "id": "t_1",
                    "name": "Home Assistant",
                    "scopes": {"workouts": "view", "bodyweight": "view"},
                    "exp": 0,
                },
            },
        )
        self.mock.get(f"{URL}/api/token/data/rev", json={"rev": self.rev, "wid": "dev1"})
        self.mock.get(
            f"{URL}/api/token/data",
            json={"state": self.state, "rev": self.rev, "wid": "dev1"},
        )

    def update(self, state: dict[str, Any]) -> None:
        """Publish a new document revision."""
        self.state = state
        self.rev += 1
        self.register()


@pytest.fixture
def server(aioclient_mock: AiohttpClientMocker, state: dict[str, Any]) -> FakeServer:
    """Return a fake openGym server."""
    return FakeServer(aioclient_mock, state)
