"""Fixtures for the Web Push suites: a receiving browser, a VAPID key,
and a feed to count."""

from __future__ import annotations

import base64
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import SecretStr
from sqlalchemy.orm import Session

from app.db.models import FeedItem, Source
from app.push import vapid
from app.settings import Settings

FCM = "https://fcm.googleapis.com/fcm/send/"
BASE_TIME = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

#: One key for the session: generating is cheap, but a fixed key keeps
#: the derived public key stable across the tests that compare it.
VAPID_PRIVATE_KEY = vapid.generate_private_key()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@dataclass(frozen=True)
class Browser:
    """What a browser holds: the private half the server never sees."""

    endpoint: str
    private_key: ec.EllipticCurvePrivateKey
    auth_raw: bytes

    @property
    def p256dh(self) -> str:
        raw = self.private_key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        return _b64(raw)

    @property
    def auth(self) -> str:
        return _b64(self.auth_raw)

    def subscription_json(self) -> dict[str, object]:
        return {"endpoint": self.endpoint, "keys": {"p256dh": self.p256dh, "auth": self.auth}}


_serial = count(1)


@pytest.fixture
def make_browser() -> Callable[..., Browser]:
    def make(endpoint: str | None = None) -> Browser:
        return Browser(
            endpoint=endpoint or f"{FCM}device-{next(_serial)}",
            private_key=ec.generate_private_key(ec.SECP256R1()),
            auth_raw=os.urandom(16),
        )

    return make


@pytest.fixture
def push_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "vapid_private_key": SecretStr(VAPID_PRIVATE_KEY),
            "vapid_subject": "mailto:ops@example.org",
            "push_digest_interval_minutes": 240,
        }
    )


@pytest.fixture
def source(db_session: Session) -> Source:
    row = Source(
        slug="lwn",
        name="LWN",
        feed_url="https://lwn.net/headlines/newrss",
        website_url="https://lwn.net/",
    )
    db_session.add(row)
    db_session.commit()
    return row


@pytest.fixture
def add_item(db_session: Session, source: Source) -> Callable[..., FeedItem]:
    def add(
        title: str, *, fetched_at: datetime, source_id: int | None = None, summary: str = ""
    ) -> FeedItem:
        serial = next(_serial)
        item = FeedItem(
            source_id=source_id or source.id,
            canonical_url=f"https://lwn.net/Articles/{serial}/",
            title=title,
            summary=summary,
            published_at=fetched_at - timedelta(hours=1),
            fetched_at=fetched_at,
        )
        db_session.add(item)
        db_session.commit()
        return item

    return add
