"""Web Push: a new module for a surface that did not exist in v1, added
whole on the precedent ``tokens`` set (see the package docstring)."""

from __future__ import annotations

import binascii

from pydantic import BaseModel, Field, field_validator

from app.api.v1.schemas.common import ApiModel
from app.db.models import MAX_PUSH_ENDPOINT_LENGTH
from app.push.sender import is_push_endpoint
from app.push.vapid import b64url_decode

#: An uncompressed P-256 point, and RFC 8291's auth secret.
_P256DH_BYTES = 65
_AUTH_BYTES = 16


def _decode(value: str, *, size: int, name: str) -> str:
    try:
        raw = b64url_decode(value)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"{name} is not base64url") from exc
    if len(raw) != size:
        raise ValueError(f"{name} must decode to {size} bytes")
    return value


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=128)
    auth: str = Field(min_length=1, max_length=64)

    @field_validator("p256dh")
    @classmethod
    def _p256dh(cls, value: str) -> str:
        _decode(value, size=_P256DH_BYTES, name="p256dh")
        if b64url_decode(value)[0] != 0x04:
            raise ValueError("p256dh must be an uncompressed point")
        return value

    @field_validator("auth")
    @classmethod
    def _auth(cls, value: str) -> str:
        return _decode(value, size=_AUTH_BYTES, name="auth")


class PushSubscriptionIn(BaseModel):
    """``PushSubscription.toJSON()``, less ``expirationTime``."""

    endpoint: str = Field(min_length=1, max_length=MAX_PUSH_ENDPOINT_LENGTH)
    keys: PushKeys

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, value: str) -> str:
        if not is_push_endpoint(value):
            raise ValueError("endpoint must be https on a known push service")
        return value


class PushStatus(ApiModel):
    available: bool = Field(description="Whether this server is configured to send push")
    public_key: str | None = Field(
        description="The VAPID applicationServerKey, base64url; null when unavailable"
    )
    subscriptions: int = Field(description="How many of the caller's browsers are subscribed")
    digest_interval_minutes: int = Field(
        description="The least time between two digest notifications"
    )


class PushTestResult(ApiModel):
    delivered: int
    removed: int = Field(description="Subscriptions the push service said no longer exist")
    failed: int
