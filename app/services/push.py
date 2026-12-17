"""Push subscriptions: who to notify, and recording what happened.

Flush, never commit: whoever opened the session owns the transaction
(AGENTS.md, "Transactions") — the route for subscribe and unsubscribe,
the digest job for delivery results.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.db.models import PushSubscription, User, UserPushState
from app.push.sender import Outcome, Target


def subscribe(
    db: Session, user: User, *, endpoint: str, p256dh: str, auth: str, now: datetime
) -> None:
    """Record a subscription, or move an existing endpoint to ``user``.

    An endpoint names one browser on one device. If it is already stored
    against somebody else, that device has since signed in as ``user``,
    and notifying the previous owner on a device they no longer use would
    send their feed to whoever holds it now.
    """
    existing = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
    if existing is None:
        db.add(PushSubscription(user_id=user.id, endpoint=endpoint, p256dh=p256dh, auth=auth))
    else:
        existing.user_id = user.id
        existing.p256dh = p256dh
        existing.auth = auth
    # The first subscription starts the clock: nothing fetched before it
    # is "new" to someone who has only just asked to be told.
    if db.get(UserPushState, user.id) is None:
        db.add(UserPushState(user_id=user.id, watermark_at=now))
    db.flush()


def unsubscribe(db: Session, user: User, *, endpoint: str) -> bool:
    """Forget one of ``user``'s subscriptions. Someone else's is a no-op."""
    result = db.execute(
        delete(PushSubscription).where(
            PushSubscription.user_id == user.id, PushSubscription.endpoint == endpoint
        )
    )
    return bool(getattr(result, "rowcount", 0))


def subscription_count(db: Session, user_id: int) -> int:
    count = db.scalar(
        select(func.count())
        .select_from(PushSubscription)
        .where(PushSubscription.user_id == user_id)
    )
    return int(count or 0)


def targets_for(db: Session, user_id: int) -> dict[int, Target]:
    rows = db.scalars(select(PushSubscription).where(PushSubscription.user_id == user_id)).all()
    return {row.id: Target(endpoint=row.endpoint, p256dh=row.p256dh, auth=row.auth) for row in rows}


def record_outcomes(db: Session, outcomes: Mapping[int, Outcome], *, now: datetime) -> None:
    """Delete what the push service said is gone; stamp what arrived."""
    gone = [sub_id for sub_id, outcome in outcomes.items() if outcome is Outcome.GONE]
    delivered = [sub_id for sub_id, outcome in outcomes.items() if outcome is Outcome.DELIVERED]
    if gone:
        db.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
    if delivered:
        db.execute(
            update(PushSubscription)
            .where(PushSubscription.id.in_(delivered))
            .values(last_success_at=now)
        )
    db.flush()
