"""Push subscriptions: who to notify, and recording what happened.

Flush, never commit: whoever opened the session owns the transaction
(AGENTS.md, "Transactions") — the route for subscribe and unsubscribe,
the digest job for delivery results.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.orm import Session

from app.db.models import PushSubscription, User, UserPushState
from app.push.sender import Outcome, Target
from app.services.upsert import insert_ignore, upsert_returning


def subscribe(
    db: Session, user: User, *, endpoint: str, p256dh: str, auth: str, now: datetime
) -> None:
    """Record a subscription, or move an existing endpoint to ``user``.

    An endpoint names one browser on one device. If it is already stored
    against somebody else, that device has since signed in as ``user``,
    and notifying the previous owner on a device they no longer use would
    send their feed to whoever holds it now.

    Both writes are single ``ON CONFLICT`` statements, not a read followed
    by an insert (``app.services.upsert`` has the reasoning). Two first
    subscriptions for one person arrive together more often than it sounds
    — the settings button and the sign-in sync, or two devices turned on
    at once — and with a read first, both see nothing, both insert, and
    the loser's request is a 500 on a unique constraint.
    """
    upsert_returning(
        db,
        PushSubscription,
        {"user_id": user.id, "endpoint": endpoint, "p256dh": p256dh, "auth": auth},
        index_elements=["endpoint"],
        update={"user_id": user.id, "p256dh": p256dh, "auth": auth},
    )
    # The first subscription starts the clock: nothing fetched before it
    # is "new" to someone who has only just asked to be told. DO NOTHING,
    # so a later subscription never moves a clock that is already running.
    insert_ignore(db, UserPushState, [{"user_id": user.id, "watermark_at": now}])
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


def still_bound(db: Session, *, user_id: int, subscription_id: int, endpoint: str) -> bool:
    """Whether the row read as ``(subscription_id, endpoint)`` for
    ``user_id`` is still exactly that.

    The digest reads its targets and then sends with no session open, and
    in between the endpoint can move: the device signs in as somebody else
    and :func:`subscribe` re-points the row. A send bound to what was read
    would then put the previous owner's digest on the new owner's device.
    The triple, not the id alone, for the reason :func:`record_outcomes`
    gives.
    """
    return bool(
        db.scalar(
            select(
                exists().where(
                    PushSubscription.id == subscription_id,
                    PushSubscription.endpoint == endpoint,
                    PushSubscription.user_id == user_id,
                )
            )
        )
    )


def record_outcomes(
    db: Session,
    outcomes: Mapping[int, Outcome],
    targets: Mapping[int, Target],
    *,
    now: datetime,
) -> None:
    """Delete what the push service said is gone; stamp what arrived.

    Matched on id *and* endpoint, the subscription that was actually sent
    to. SQLite reuses the highest id after a delete, so while a send is in
    flight the id alone can come to name a different device's row, and a
    late 410 for the old endpoint would delete the new one.
    """

    def sent_to(ids: list[int]) -> Any:
        return or_(
            *(
                and_(
                    PushSubscription.id == sub_id,
                    PushSubscription.endpoint == targets[sub_id].endpoint,
                )
                for sub_id in ids
            )
        )

    gone = [sub_id for sub_id, outcome in outcomes.items() if outcome is Outcome.GONE]
    delivered = [sub_id for sub_id, outcome in outcomes.items() if outcome is Outcome.DELIVERED]
    if gone:
        db.execute(delete(PushSubscription).where(sent_to(gone)))
    if delivered:
        db.execute(update(PushSubscription).where(sent_to(delivered)).values(last_success_at=now))
    db.flush()
