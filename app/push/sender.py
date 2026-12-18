"""Deliver one encrypted message to one subscription.

Two things here are security decisions rather than plumbing.

*The endpoint is an allow-list, not a URL.* A subscription's endpoint is
a URL the browser chose and the client sent, and the server POSTs to it.
Accepting any https URL would make this an authenticated request-forgery
primitive aimed wherever a signed-in user likes. Every browser that can
install this app subscribes through one of four push services, so the
endpoint must be https on one of their hosts, checked at subscribe time
and again before each send.

*A refusal is not always a deletion.* 404 and 410 mean the subscription
is gone — the browser unsubscribed, or the app was uninstalled — and the
row is deleted. 403 can mean the subscription belongs to a different
VAPID key, but it is also what a push service answers for a token it
dislikes, which would be this server's bug; deleting on it would let one
bad deploy unsubscribe everybody. It is logged and kept.
"""

from __future__ import annotations

import enum
import json
import os
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import http_ece
import httpx
import structlog
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid

from app.push import vapid as vapid_keys

log = structlog.get_logger(__name__)

#: Push-service hosts, matched as the host itself or a subdomain of it.
#: FCM serves Chrome, Edge-on-Android, Samsung Internet, Brave and Opera;
#: Mozilla serves Firefox; Apple serves Safari and every iOS browser;
#: WNS serves Edge on Windows.
PUSH_SERVICE_HOSTS = (
    "fcm.googleapis.com",
    "push.services.mozilla.com",
    "push.apple.com",
    "notify.windows.com",
)

#: How long a push service should hold a message for an offline device.
#: A digest is stale after a few hours, and the next one supersedes it.
DEFAULT_TTL_SECONDS = 4 * 60 * 60

#: RFC 8030 recommends services accept at least 4096 bytes of body; the
#: encryption adds 86 to the payload, so this leaves a margin.
MAX_PAYLOAD_BYTES = 3072

_TIMEOUT = httpx.Timeout(10.0)


def is_push_endpoint(endpoint: str) -> bool:
    """True when ``endpoint`` is https on a known push service."""
    # urlsplit silently drops tabs and newlines, so a URL it approves can
    # still be one httpx refuses at send time. Nothing a browser issues
    # contains whitespace or control characters.
    if any(ord(char) <= 0x20 or ord(char) == 0x7F for char in endpoint):
        return False
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme != "https" or not host or parts.username or parts.password:
        return False
    if port not in (None, 443):
        return False
    return any(host == known or host.endswith("." + known) for known in PUSH_SERVICE_HOSTS)


class Outcome(enum.StrEnum):
    DELIVERED = "delivered"
    #: The service says the subscription no longer exists. Delete it.
    GONE = "gone"
    #: Anything else. Keep the subscription; try again next time.
    FAILED = "failed"


@dataclass(frozen=True)
class Target:
    endpoint: str
    p256dh: str
    auth: str


def encrypt(payload: bytes, *, p256dh: str, auth: str) -> bytes:
    """RFC 8291 ``aes128gcm`` content encoding, with a fresh sender key
    and salt for every message."""
    # RFC 8291 fixes the ECDH curve at P-256; the subscriber's key is
    # P-256, so no other curve can agree a secret with it.
    # nosemgrep: python.cryptography.security.insufficient-ec-key-size.insufficient-ec-key-size
    sender_key = ec.generate_private_key(ec.SECP256R1())
    return bytes(
        http_ece.encrypt(
            payload,
            salt=os.urandom(16),
            private_key=sender_key,
            dh=vapid_keys.b64url_decode(p256dh),
            auth_secret=vapid_keys.b64url_decode(auth),
            version="aes128gcm",
        )
    )


def send(
    client: httpx.Client,
    vapid: Vapid,
    target: Target,
    message: dict[str, Any],
    *,
    subject: str,
    ttl: int = DEFAULT_TTL_SECONDS,
) -> Outcome:
    """POST one message. Never raises for a network or service failure."""
    if not is_push_endpoint(target.endpoint):
        # Refused at subscribe time too; this is the check that holds even
        # for a row written some other way.
        log.warning("push_endpoint_refused", reason="not a known push service")
        return Outcome.FAILED
    payload = json.dumps(message, separators=(",", ":")).encode()
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError(f"push payload is {len(payload)} bytes, over {MAX_PAYLOAD_BYTES}")
    try:
        body = encrypt(payload, p256dh=target.p256dh, auth=target.auth)
    except Exception as exc:
        # A malformed key stored at subscribe time; nothing a retry fixes.
        log.warning("push_encrypt_failed", error_class=type(exc).__name__)
        return Outcome.FAILED
    headers = {
        "Authorization": vapid_keys.authorization(vapid, endpoint=target.endpoint, subject=subject),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(ttl),
        "Urgency": "normal",
    }
    host = urlsplit(target.endpoint).hostname
    try:
        response = client.post(target.endpoint, content=body, headers=headers)
    except httpx.HTTPError as exc:
        log.warning("push_send_failed", host=host, error_class=type(exc).__name__)
        return Outcome.FAILED
    if 200 <= response.status_code < 300:
        return Outcome.DELIVERED
    if response.status_code in (404, 410):
        log.info("push_subscription_gone", host=host, status=response.status_code)
        return Outcome.GONE
    # The endpoint is a capability URL, so it is never logged; the host
    # says which service refused, which is what diagnosing this needs.
    log.warning("push_send_refused", host=host, status=response.status_code)
    return Outcome.FAILED


def build_client() -> httpx.Client:
    """No redirects: a push service answers, it does not send us elsewhere."""
    return httpx.Client(timeout=_TIMEOUT, follow_redirects=False)
