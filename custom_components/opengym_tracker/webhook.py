"""Receive openGym's signed webhooks."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
from typing import TYPE_CHECKING

from aiohttp import web
from homeassistant.components import webhook
from homeassistant.core import HomeAssistant

from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import OpenGymConfigEntry

_LOGGER = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-OpenGym-Signature"
EVENT_HEADER = "X-OpenGym-Event"
DELIVERY_HEADER = "X-OpenGym-Delivery"
MAX_CLOCK_SKEW = 300
_SIGNATURE_RE = re.compile(r"t=(\d+),v1=([0-9a-f]{64})")


def verify_signature(
    secret: str, raw_body: bytes, header: str | None, now: float | None = None
) -> bool:
    """Check X-OpenGym-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "t.body">."""
    match = _SIGNATURE_RE.fullmatch((header or "").strip())
    if not match or not secret:
        return False
    timestamp, signature = match.groups()
    if abs((time.time() if now is None else now) - int(timestamp)) > MAX_CLOCK_SKEW:
        return False
    expected = hmac.new(
        secret.encode(), timestamp.encode() + b"." + raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def async_register_webhook(
    hass: HomeAssistant, entry: OpenGymConfigEntry, webhook_id: str, secret: str
) -> None:
    """Register the webhook for one config entry."""

    async def handle(hass: HomeAssistant, webhook_id: str, request: web.Request) -> web.Response:
        raw = await request.read()
        if not verify_signature(secret, raw, request.headers.get(SIGNATURE_HEADER)):
            _LOGGER.warning(
                "Rejected an openGym webhook with a missing or wrong signature. "
                "Check the signing secret in the integration options and that "
                "both clocks are right"
            )
            return web.Response(status=401)
        try:
            body = json.loads(raw)
        except ValueError:
            return web.Response(status=400)
        if not isinstance(body, dict):
            return web.Response(status=400)
        event_type = request.headers.get(EVENT_HEADER) or body.get("type")
        delivery_id = request.headers.get(DELIVERY_HEADER) or body.get("id")
        # The docs show both an envelope with "data" and bare payloads.
        payload = body["data"] if isinstance(body.get("data"), dict) else body
        entry.runtime_data.async_handle_webhook(
            event_type,
            payload,
            str(delivery_id) if delivery_id else None,
            test=bool(body.get("test") or payload.get("test")),
        )
        return web.Response(status=200)

    webhook.async_register(
        hass,
        DOMAIN,
        f"openGym ({entry.title})",
        webhook_id,
        handle,
        local_only=False,
        allowed_methods=["POST"],
    )


def async_unregister_webhook(hass: HomeAssistant, webhook_id: str) -> None:
    """Remove the webhook."""
    webhook.async_unregister(hass, webhook_id)
