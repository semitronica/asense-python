"""Typed errors raised by the Asense client."""

from __future__ import annotations

from typing import Any, Optional


class AsenseError(Exception):
    """Base class for every error raised by this package."""


class APIError(AsenseError):
    """The API answered with a non-2xx status.

    ``status_code`` is the HTTP status, ``message`` the ``error`` (or
    ``message``) field of the JSON body when there is one, and ``body`` the
    decoded body (dict) or raw text.
    """

    def __init__(self, status_code: int, message: str, body: Any = None):
        super().__init__(f"HTTP {status_code}: {message}")
        self.status_code = status_code
        self.message = message
        self.body = body


class BadRequestError(APIError):
    """HTTP 400: a missing or invalid parameter."""


class AuthenticationError(APIError):
    """HTTP 401 or 403: the API key is missing, wrong or not allowed."""


class RateLimitError(APIError):
    """HTTP 429: too many requests for this key."""


class ServerError(APIError):
    """HTTP 5xx: the API failed while answering."""


class TransportError(AsenseError):
    """The request never got an HTTP answer (DNS, TLS, timeout...)."""

    def __init__(self, message: str, original: Optional[BaseException] = None):
        super().__init__(message)
        self.original = original


class ValidationError(AsenseError, ValueError):
    """Arguments were rejected locally, before any request was sent."""


def error_for_status(status_code: int, message: str, body: Any = None) -> APIError:
    """Return the most specific :class:`APIError` subclass for a status."""
    if status_code == 400:
        cls = BadRequestError
    elif status_code in (401, 403):
        cls = AuthenticationError
    elif status_code == 429:
        cls = RateLimitError
    elif 500 <= status_code < 600:
        cls = ServerError
    else:
        cls = APIError
    return cls(status_code, message, body)
