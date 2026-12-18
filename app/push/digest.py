"""The digest: one notification saying how much is new, at most so often.

Runs on the scheduler thread, every :data:`DIGEST_TICK_SECONDS`, under its
own leader lock. A person is due when they have a subscription and their
last digest was at least ``PUSH_DIGEST_INTERVAL_MINUTES`` ago. For each
one, it counts unread items in their own feed fetched since their
watermark; nothing new means nothing sent and nothing changed.

Network I/O happens with no session open. Each person's work is two short
transactions either side of the sends, so a slow push service holds no
database connection and one person's failure cannot roll back another's.
Because the targets are read before the sends, each send first checks that
its subscription still belongs to the person it was read for: an endpoint
that moved to another account in between is skipped, not sent their digest.

The watermark moves only when at least one device accepted the message.
If every send failed — a push-service outage — the same items are counted
again next time rather than silently skipped.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx
import structlog
from py_vapid import Vapid
from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import PushSubscription, User, UserPushState
from app.push import vapid as vapid_keys
from app.push.sender import Outcome, Target, build_client, send
from app.services import feed, push
from app.settings import Settings

log = structlog.get_logger(__name__)

DIGEST_TICK_SECONDS = 5 * 60

#: Where a tap on a notification goes. A path, never a URL: the service
#: worker refuses anything that is not same-origin.
FEED_PATH = "/feed"

_TITLE_LIMIT = 120


def configured_vapid(settings: Settings) -> Vapid | None:
    """The VAPID key if push is configured and the key parses, else None.

    A malformed key turns push off rather than failing the process: it is
    an optional feature, and the readiness of everything else should not
    depend on it. It is logged, so it is not silent.
    """
    if not settings.push_enabled:
        return None
    try:
        vapid = vapid_keys.load(settings.vapid_private_key.get_secret_value())
        vapid_keys.check_subject(vapid, settings.vapid_claim_subject)
    except vapid_keys.VapidKeyError as exc:
        log.error("push_disabled", reason=str(exc))
        return None
    return vapid


def digest_message(count: int, newest_title: str | None) -> dict[str, Any]:
    title = (newest_title or "").strip()
    if len(title) > _TITLE_LIMIT:
        title = title[: _TITLE_LIMIT - 1].rstrip() + "…"
    if count == 1:
        body = title or "1 new item in your feed"
    else:
        body = f"{count} new items" + (f", newest: {title}" if title else " in your feed")
    # One tag for every digest, so a newer one replaces an unread older one
    # on the device instead of stacking beside it.
    return {"title": "Dev News", "body": body, "url": FEED_PATH, "tag": "digest"}


def deliver(
    client: httpx.Client,
    vapid: Vapid,
    targets: Mapping[int, Target],
    message: dict[str, Any],
    *,
    subject: str,
    still_bound: Callable[[int, Target], bool] | None = None,
) -> dict[int, Outcome]:
    """Send ``message`` to each target; a target ``still_bound`` rejects is
    skipped, and has no outcome to record."""
    outcomes: dict[int, Outcome] = {}
    for sub_id, target in targets.items():
        try:
            # Immediately before the POST, so the window it leaves is one
            # query to one send rather than every device's round trip.
            if still_bound is not None and not still_bound(sub_id, target):
                log.info("push_send_skipped_moved", subscription_id=sub_id)
                continue
            outcomes[sub_id] = send(client, vapid, target, message, subject=subject)
        except ValueError:
            raise  # an oversized payload is this server's bug, not this device's
        except Exception as exc:
            # One bad row must not cost the person every other device, or
            # stop the outcomes being recorded.
            log.warning("push_send_crashed", subscription_id=sub_id, error_class=type(exc).__name__)
            outcomes[sub_id] = Outcome.FAILED
    return outcomes


@dataclass(frozen=True)
class DigestReport:
    notified: int = 0
    failed: int = 0


class DigestService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
        vapid: Vapid,
        *,
        client_factory: Callable[[], httpx.Client] = build_client,
    ) -> None:
        self._sessions = session_factory
        self._settings = settings
        self._vapid = vapid
        self._client_factory = client_factory

    def due_users(self, *, now: datetime) -> list[int]:
        cutoff = now - timedelta(minutes=self._settings.push_digest_interval_minutes)
        with self._sessions() as db:
            return list(
                db.scalars(
                    select(UserPushState.user_id)
                    .where(
                        exists().where(PushSubscription.user_id == UserPushState.user_id),
                        or_(
                            UserPushState.last_sent_at.is_(None),
                            UserPushState.last_sent_at <= cutoff,
                        ),
                    )
                    .order_by(UserPushState.user_id)
                ).all()
            )

    def run(
        self,
        *,
        now: datetime,
        read_gate: AbstractContextManager[object] | None = None,
    ) -> DigestReport:
        """Send every due digest.

        ``read_gate`` is held around each person's read and released before
        their sends, so a caller can keep reads out of a half-finished
        refresh without making that refresh wait on push services.
        """
        gate = read_gate if read_gate is not None else nullcontext()
        notified = failed = 0
        with self._client_factory() as client:
            for user_id in self.due_users(now=now):
                try:
                    sent = self._digest_one(client, user_id, now=now, gate=gate)
                except Exception as exc:
                    # One person's failure must not stop everyone after them.
                    log.exception(
                        "push_digest_user_failed", user_id=user_id, error_class=type(exc).__name__
                    )
                    failed += 1
                    continue
                if sent:
                    notified += 1
        if notified or failed:
            log.info("push_digest_run", notified=notified, failed=failed)
        return DigestReport(notified=notified, failed=failed)

    def _digest_one(
        self,
        client: httpx.Client,
        user_id: int,
        *,
        now: datetime,
        gate: AbstractContextManager[object],
    ) -> bool:
        with gate, self._sessions() as db:
            user = db.get(User, user_id)
            state = db.get(UserPushState, user_id)
            if user is None or state is None:
                return False
            found = feed.newest_unread_since(db, user, since=state.watermark_at)
            targets = push.targets_for(db, user_id)
        if found.count == 0 or not targets:
            return False

        def still_bound(sub_id: int, target: Target) -> bool:
            with self._sessions() as db:
                return push.still_bound(
                    db, user_id=user_id, subscription_id=sub_id, endpoint=target.endpoint
                )

        outcomes = deliver(
            client,
            self._vapid,
            targets,
            digest_message(found.count, found.newest_title),
            subject=self._settings.vapid_claim_subject,
            still_bound=still_bound,
        )

        delivered = any(outcome is Outcome.DELIVERED for outcome in outcomes.values())
        with self._sessions() as db:
            push.record_outcomes(db, outcomes, targets, now=now)
            if delivered:
                state = db.get(UserPushState, user_id)
                if state is not None and found.newest_fetched_at is not None:
                    state.watermark_at = found.newest_fetched_at
                    state.last_sent_at = now
            db.commit()
        log.info(
            "push_digest_sent" if delivered else "push_digest_undelivered",
            user_id=user_id,
            items=found.count,
            devices=len(targets),
            skipped=len(targets) - len(outcomes),
            delivered=sum(outcome is Outcome.DELIVERED for outcome in outcomes.values()),
            gone=sum(outcome is Outcome.GONE for outcome in outcomes.values()),
        )
        return delivered
