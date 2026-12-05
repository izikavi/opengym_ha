"""Small async client for the openGym token API.

openGym exposes a profile as one JSON document ("state"). A scoped API token
(``ogt_...``) can read it from ``/api/token/data`` and check cheaply whether it
changed with ``/api/token/data/rev``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import aiohttp

REQUEST_TIMEOUT = 30


class OpenGymError(Exception):
    """Generic openGym API error."""


class OpenGymConnectionError(OpenGymError):
    """The server could not be reached."""


class OpenGymAuthError(OpenGymError):
    """The token was refused (invalid, expired or revoked)."""


class OpenGymScopeError(OpenGymError):
    """The token lacks the scope needed to read workouts."""


class OpenGymRateLimitError(OpenGymError):
    """Too many requests with this token."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        """Initialize the error."""
        super().__init__(message)
        self.retry_after = retry_after


@dataclass(slots=True)
class OpenGymDocument:
    """The scoped state document and its revision."""

    state: dict[str, Any] | None
    rev: int | None
    wid: str | None


def normalize_url(url: str) -> str:
    """Return the base URL of the openGym server without a trailing /api."""
    url = url.strip()
    if "://" not in url:
        url = f"https://{url}"
    url = url.rstrip("/")
    if url.endswith("/api"):
        url = url[: -len("/api")]
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        raise ValueError("invalid url")
    return url


class OpenGymClient:
    """Read-only client for one openGym profile."""

    def __init__(self, session: aiohttp.ClientSession, url: str, token: str) -> None:
        """Initialize the client."""
        self._session = session
        self._base = normalize_url(url)
        self._token = token.strip()

    @property
    def base_url(self) -> str:
        """Return the server base URL."""
        return self._base

    async def _get(self, path: str) -> Any:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
        }
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                resp = await self._session.get(f"{self._base}{path}", headers=headers)
                async with resp:
                    if resp.status == 401:
                        raise OpenGymAuthError(await _error_text(resp))
                    if resp.status == 403:
                        raise OpenGymScopeError(await _error_text(resp))
                    if resp.status == 429:
                        retry_after: float | None = None
                        try:
                            retry_after = float(resp.headers.get("Retry-After", ""))
                        except ValueError:
                            retry_after = None
                        raise OpenGymRateLimitError(await _error_text(resp), retry_after)
                    if resp.status >= 400:
                        raise OpenGymError(f"HTTP {resp.status}: {await _error_text(resp)}")
                    try:
                        return await resp.json(content_type=None)
                    except (ValueError, aiohttp.ContentTypeError) as err:
                        raise OpenGymError(
                            "The server did not answer with JSON. Is this the "
                            "address of an openGym server?"
                        ) from err
        except TimeoutError as err:
            raise OpenGymConnectionError("Timed out talking to openGym") from err
        except aiohttp.ClientError as err:
            raise OpenGymConnectionError(str(err)) from err

    async def async_get_me(self) -> dict[str, Any]:
        """Return the profile and token info: {"user": {...}, "token": {...}}."""
        data = await self._get("/api/token/me")
        if not isinstance(data, dict) or not isinstance(data.get("user"), dict):
            raise OpenGymError("Unexpected answer from /api/token/me")
        return data

    async def async_get_rev(self) -> tuple[int | None, str | None]:
        """Return the current revision of the profile document."""
        data = await self._get("/api/token/data/rev")
        if not isinstance(data, dict):
            raise OpenGymError("Unexpected answer from /api/token/data/rev")
        return data.get("rev"), data.get("wid")

    async def async_get_document(self) -> OpenGymDocument:
        """Return the scoped state document."""
        data = await self._get("/api/token/data")
        if not isinstance(data, dict):
            raise OpenGymError("Unexpected answer from /api/token/data")
        state = data.get("state")
        return OpenGymDocument(
            state=state if isinstance(state, dict) else None,
            rev=data.get("rev"),
            wid=data.get("wid"),
        )


async def _error_text(resp: aiohttp.ClientResponse) -> str:
    try:
        body = await resp.json(content_type=None)
    except (ValueError, aiohttp.ContentTypeError, aiohttp.ClientError):
        return f"HTTP {resp.status}"
    if isinstance(body, dict) and body.get("error"):
        return str(body["error"])
    return f"HTTP {resp.status}"


def token_can_read_workouts(token_info: dict[str, Any] | None) -> bool:
    """Return True if the token scopes allow reading workouts."""
    if not isinstance(token_info, dict):
        # Older servers may not report scopes; let the data call decide.
        return True
    scopes = token_info.get("scopes")
    if not isinstance(scopes, dict):
        return True
    return scopes.get("workouts") in ("view", "apply")
