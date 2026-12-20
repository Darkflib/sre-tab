"""Web Push subscriptions, mounted under ``/me``.

Included by :mod:`app.api.v1.me`, as ``tokens`` is, so the frozen
``/api/v1`` aggregator is untouched. Router-level
``require_interactive_session``: a subscription delivers what is in a
person's feed to a device, so adding one is a decision for the person at
that device, not for an API token that leaked.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, require_interactive_session
from app.api.v1.schemas import ErrorResponse, PushStatus, PushSubscriptionIn, PushTestResult
from app.auth.ratelimit import SlidingWindowLimiter
from app.db.models import MAX_PUSH_ENDPOINT_LENGTH
from app.db.session import get_db
from app.push import vapid as vapid_keys
from app.push.digest import FEED_PATH, configured_vapid, deliver
from app.push.sender import Outcome, Target, build_client
from app.services import push
from app.settings import Settings

router = APIRouter(
    prefix="/push",
    tags=["push"],
    dependencies=[Depends(require_interactive_session)],
)

log = structlog.get_logger(__name__)

#: A test notification is the one way a person can make this server send
#: on demand, so it is throttled per person.
test_limiter = SlidingWindowLimiter(limit=3, window_seconds=60)

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Not signed in"},
    403: {"model": ErrorResponse, "description": "Not a signed-in session"},
}
_UNAVAILABLE: dict[int | str, dict[str, Any]] = {
    409: {"model": ErrorResponse, "description": "This server is not configured to send push"},
}


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


@router.get("", response_model=PushStatus, responses=_ERRORS)
def get_push_status(
    request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> PushStatus:
    """Whether push is available here, and the key to subscribe with."""
    settings = _settings(request)
    vapid = configured_vapid(settings)
    return PushStatus(
        available=vapid is not None,
        public_key=vapid_keys.public_key(vapid) if vapid is not None else None,
        subscriptions=push.subscription_count(db, user.id),
        digest_interval_minutes=settings.push_digest_interval_minutes,
    )


@router.post(
    "/subscriptions",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**_ERRORS, **_UNAVAILABLE},
)
def subscribe(
    request: Request,
    user: CurrentUser,
    body: PushSubscriptionIn,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Store this browser's subscription. Repeating it is harmless."""
    if configured_vapid(_settings(request)) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Push is not configured here.")
    push.subscribe(
        db,
        user,
        endpoint=body.endpoint,
        p256dh=body.keys.p256dh,
        auth=body.keys.auth,
        now=datetime.now(UTC),
    )
    db.commit()
    log.info("push_subscribed", user_id=user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/subscriptions", status_code=status.HTTP_204_NO_CONTENT, responses=_ERRORS)
def unsubscribe(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    endpoint: Annotated[str, Query(min_length=1, max_length=MAX_PUSH_ENDPOINT_LENGTH)],
) -> Response:
    """Forget a subscription. Not yours, or unknown, is a 204 no-op — the
    same answer either way, as for API tokens."""
    if push.unsubscribe(db, user, endpoint=endpoint):
        db.commit()
        log.info("push_unsubscribed", user_id=user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/test",
    response_model=PushTestResult,
    responses={
        **_ERRORS,
        **_UNAVAILABLE,
        429: {"model": ErrorResponse, "description": "Too many test notifications"},
    },
)
def send_test(
    request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> PushTestResult:
    """Send a notification to every one of the caller's subscriptions now.

    A device that moved to another account after the targets were read is
    skipped, as in the digest, and is in none of the counts: it is no longer
    the caller's.
    """
    settings = _settings(request)
    vapid = configured_vapid(settings)
    if vapid is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Push is not configured here.")
    if not test_limiter.hit(str(user.id)):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, detail="Wait a minute before sending another."
        )
    targets = push.targets_for(db, user.id)
    message = {
        "title": "Dev News",
        "body": "Notifications are working on this device.",
        "url": FEED_PATH,
        "tag": "test",
    }

    def still_bound(sub_id: int, target: Target) -> bool:
        # The request's own session: a route never opens one (AGENTS.md).
        # Each check is its own statement, so at READ COMMITTED it sees a
        # move another request committed after targets_for read.
        return push.still_bound(
            db, user_id=user.id, subscription_id=sub_id, endpoint=target.endpoint
        )

    with build_client() as client:
        outcomes = deliver(
            client,
            vapid,
            targets,
            message,
            subject=settings.vapid_claim_subject,
            still_bound=still_bound,
        )
    push.record_outcomes(db, outcomes, targets, now=datetime.now(UTC))
    db.commit()
    result = PushTestResult(
        delivered=sum(outcome is Outcome.DELIVERED for outcome in outcomes.values()),
        removed=sum(outcome is Outcome.GONE for outcome in outcomes.values()),
        failed=sum(outcome is Outcome.FAILED for outcome in outcomes.values()),
    )
    log.info("push_test_sent", user_id=user.id, **result.model_dump())
    return result
