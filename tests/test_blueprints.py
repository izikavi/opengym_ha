"""The bundled blueprints are valid Home Assistant blueprints."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

from homeassistant.components.automation.config import (
    AUTOMATION_BLUEPRINT_SCHEMA,
    async_validate_config_item,
)
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.util.yaml import load_yaml
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

BLUEPRINTS = sorted(
    (Path(__file__).parent.parent / "blueprints" / "automation" / "opengym_tracker").glob("*.yaml")
)


@pytest.mark.parametrize("path", BLUEPRINTS, ids=lambda p: p.name)
async def test_blueprint_is_valid(hass: HomeAssistant, path: Path) -> None:
    """Each blueprint loads and, with its inputs filled in, validates."""
    blueprint = Blueprint(
        load_yaml(path), expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA
    )
    assert blueprint.metadata["source_url"].endswith(path.name)

    phone_entry = MockConfigEntry(domain="mobile_app")
    phone_entry.add_to_hass(hass)
    phone = dr.async_get(hass).async_get_or_create(
        config_entry_id=phone_entry.entry_id, identifiers={("mobile_app", "phone")}
    )
    values = {
        "notify_device": phone.id,
        "trained_today": "binary_sensor.opengym_izik_trained_today",
        "todays_plan": "sensor.opengym_izik_today_s_plan",
        "week_streak": "sensor.opengym_izik_week_streak",
    }
    inputs = {
        key: values[key]
        for key, spec in blueprint.inputs.items()
        if not isinstance(spec, dict) or "default" not in spec
    }
    config = {
        "id": "test",
        "alias": "test",
        "use_blueprint": {"path": f"opengym_tracker/{path.name}", "input": inputs},
    }
    blueprint_inputs = BlueprintInputs(blueprint, config)
    blueprint_inputs.validate()
    substituted = blueprint_inputs.async_substitute()

    device_actions: list[dict[str, Any]] = []

    async def fake_device_action(hass: HomeAssistant, action: dict[str, Any]) -> dict[str, Any]:
        # mobile_app's own validation needs packages the test env lacks.
        device_actions.append(action)
        return action

    with patch(
        "homeassistant.helpers.script.device_action.async_validate_action_config",
        fake_device_action,
    ):
        assert await async_validate_config_item(hass, "test", substituted) is not None
    assert device_actions
    assert all(action["device_id"] == phone.id for action in device_actions)
    assert all(action["type"] == "notify" for action in device_actions)
