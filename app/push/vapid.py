"""The server's VAPID identity (RFC 8292).

One P-256 key pair. The private half comes from settings; the public
half is derived from it and is what a browser's ``PushManager.subscribe``
takes as ``applicationServerKey``. A push service binds each
subscription to that public key, so the two must never be configured
independently — which is why only the private half is a setting.
"""

from __future__ import annotations

import base64
import time
from functools import lru_cache
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid

#: How long a signed VAPID token is good for. RFC 8292 caps it at 24
#: hours; a short one limits what a leaked request header is worth.
TOKEN_LIFETIME_SECONDS = 12 * 60 * 60


class VapidKeyError(ValueError):
    """``VAPID_PRIVATE_KEY`` is set but is not a usable P-256 key."""


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def generate_private_key() -> str:
    """A fresh private key as base64url of its raw 32 bytes."""
    # RFC 8292 requires ES256, so P-256: push services refuse any other curve.
    # nosemgrep: python.cryptography.security.insufficient-ec-key-size.insufficient-ec-key-size
    key = ec.generate_private_key(ec.SECP256R1())
    return b64url(key.private_numbers().private_value.to_bytes(32, "big"))


@lru_cache(maxsize=4)
def load(private_key: str) -> Vapid:
    """Parse the configured key. Cached: it is the same string for the
    life of the process, and parsing it is not free."""
    try:
        vapid = Vapid.from_string(private_key.strip())
    except Exception as exc:  # py-vapid raises a grab-bag of types
        raise VapidKeyError("VAPID_PRIVATE_KEY is not a P-256 private key") from exc
    if not isinstance(vapid.private_key, ec.EllipticCurvePrivateKey) or not isinstance(
        vapid.private_key.curve, ec.SECP256R1
    ):
        raise VapidKeyError("VAPID_PRIVATE_KEY is not a P-256 private key")
    return vapid


@lru_cache(maxsize=8)
def check_subject(vapid: Vapid, subject: str) -> None:
    """Raise :class:`VapidKeyError` unless py-vapid will sign with ``subject``.

    Signs once with it, so the rule checked is py-vapid's own rather than a
    copy of it. Cached, so a bad subject is reported once, not per request.
    """
    if not subject:
        raise VapidKeyError(
            "VAPID_SUBJECT is empty and APP_BASE_URL is not https; set VAPID_SUBJECT"
        )
    try:
        authorization(vapid, endpoint="https://fcm.googleapis.com/", subject=subject)
    except Exception as exc:  # py-vapid raises VapidException, and others
        raise VapidKeyError(
            "VAPID_SUBJECT must be a mailto: address or a bare https://host"
        ) from exc


def public_key(vapid: Vapid) -> str:
    """The ``applicationServerKey``: the uncompressed point, base64url."""
    raw = vapid.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return b64url(raw)


def authorization(vapid: Vapid, *, endpoint: str, subject: str, now: float | None = None) -> str:
    """The ``Authorization`` header for one request to ``endpoint``.

    The audience is the push service's origin, which is what the service
    checks; the subject is how it reaches the operator.
    """
    parts = urlsplit(endpoint)
    claims = {
        "aud": f"{parts.scheme}://{parts.netloc}",
        "sub": subject,
        "exp": int((now if now is not None else time.time()) + TOKEN_LIFETIME_SECONDS),
    }
    header: str = vapid.sign(claims)["Authorization"]
    return header
