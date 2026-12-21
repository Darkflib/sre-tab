"""The digest's count and its subscription writes, on the engine they
run on in production: PostgreSQL returns aware timestamps where SQLite
returns naive ones, and the watermark comparison is where that bites.

Also the first-subscription race, which needs two connections holding
write transactions at once and so cannot happen on SQLite: the second
request's insert blocks on the first's uncommitted row, and a
read-then-insert body is handed a ``UniqueViolation`` the moment the
first commits. See ``test_signin_race.py`` for why blocking is asserted
through ``pg_stat_activity`` rather than a sleep.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import FeedItem, PushSubscription, Source, User, UserPushState
from app.services import feed, push
from tests.postgres.conftest import pytestmark as _pytestmark
from tests.postgres.test_signin_race import (
    BLOCKED_WITHIN_SECONDS,
    UNBLOCKED_WITHIN_SECONDS,
    _wait_for_a_lock_wait,
)

pytestmark = _pytestmark

BASE = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def test_the_digest_count_and_its_watermark_on_postgres(
    pg_session_factory: sessionmaker[Session],
) -> None:
    with pg_session_factory() as db:
        user = User(github_id=1, github_login="octocat")
        source = Source(
            slug="lwn", name="LWN", feed_url="https://lwn.net/", website_url="https://lwn.net/"
        )
        db.add_all([user, source])
        db.flush()
        for minutes, title in ((-5, "before"), (10, "after"), (20, "newest")):
            db.add(
                FeedItem(
                    source_id=source.id,
                    canonical_url=f"https://lwn.net/{title}",
                    title=title,
                    published_at=BASE,
                    fetched_at=BASE + timedelta(minutes=minutes),
                )
            )
        push.subscribe(
            db,
            user,
            endpoint="https://fcm.googleapis.com/fcm/send/a",
            p256dh="k",
            auth="s",
            now=BASE,
        )
        db.commit()

        state = db.get(UserPushState, user.id)
        assert state is not None
        found = feed.newest_unread_since(db, user, since=state.watermark_at)

        assert found.count == 2
        assert found.newest_title == "newest"
        assert found.newest_fetched_at == BASE + timedelta(minutes=20)
        assert feed.newest_unread_since(db, user, since=found.newest_fetched_at).count == 0
        assert push.subscription_count(db, user.id) == 1


def _race(
    engine: Engine,
    factory: sessionmaker[Session],
    *,
    winner_user: int,
    winner_endpoint: str,
    racer_user: int,
    racer_endpoint: str,
) -> None:
    """The winner's subscribe is flushed and held uncommitted; the racer's
    has to wait on it and then succeed, not fail."""
    winner = factory()
    owner = winner.get(User, winner_user)
    assert owner is not None
    push.subscribe(winner, owner, endpoint=winner_endpoint, p256dh="w", auth="w", now=BASE)

    failed: list[BaseException] = []

    def racing_subscribe() -> None:
        try:
            with factory() as db:
                racer = db.get(User, racer_user)
                assert racer is not None
                push.subscribe(
                    db,
                    racer,
                    endpoint=racer_endpoint,
                    p256dh="r",
                    auth="r",
                    now=BASE + timedelta(minutes=1),
                )
                db.commit()
        except BaseException as exc:
            failed.append(exc)

    thread = threading.Thread(target=racing_subscribe, daemon=True)
    thread.start()
    try:
        blocked = _wait_for_a_lock_wait(engine, time.monotonic() + BLOCKED_WITHIN_SECONDS)
        assert blocked, "the racing subscribe never waited on the uncommitted row's lock"
        assert not failed
    finally:
        winner.commit()
        winner.close()

    thread.join(timeout=UNBLOCKED_WITHIN_SECONDS)
    assert not thread.is_alive(), "the racing subscribe never unblocked"
    assert not failed, f"the racing subscribe raised {failed[0]!r}"


def _two_users(factory: sessionmaker[Session]) -> tuple[int, int]:
    with factory() as db:
        first = User(github_id=11, github_login="first")
        second = User(github_id=12, github_login="second")
        db.add_all([first, second])
        db.commit()
        return first.id, second.id


def test_the_same_endpoint_subscribed_twice_at_once_ends_with_the_later_owner(
    pg_clean: Engine, pg_session_factory: sessionmaker[Session]
) -> None:
    first, second = _two_users(pg_session_factory)
    endpoint = "https://fcm.googleapis.com/fcm/send/shared"

    _race(
        pg_clean,
        pg_session_factory,
        winner_user=first,
        winner_endpoint=endpoint,
        racer_user=second,
        racer_endpoint=endpoint,
    )

    with pg_session_factory() as check:
        [row] = check.scalars(select(PushSubscription)).all()
        assert (row.user_id, row.p256dh) == (second, "r")


def test_two_first_subscriptions_for_one_person_keep_the_first_clock(
    pg_clean: Engine, pg_session_factory: sessionmaker[Session]
) -> None:
    person, _ = _two_users(pg_session_factory)

    _race(
        pg_clean,
        pg_session_factory,
        winner_user=person,
        winner_endpoint="https://fcm.googleapis.com/fcm/send/phone",
        racer_user=person,
        racer_endpoint="https://fcm.googleapis.com/fcm/send/laptop",
    )

    with pg_session_factory() as check:
        assert push.subscription_count(check, person) == 2
        state = check.get(UserPushState, person)
        assert state is not None
        assert state.watermark_at == BASE


def test_a_session_already_in_a_transaction_sees_a_move_committed_after_its_read(
    pg_session_factory: sessionmaker[Session],
) -> None:
    """``POST /me/push/test`` checks ownership on the request's own session,
    which has been in a transaction since its first read. The check is only
    worth anything if, at READ COMMITTED, a later statement in that
    transaction sees another request's committed move."""
    first, second = _two_users(pg_session_factory)
    endpoint = "https://fcm.googleapis.com/fcm/send/handed-over"
    with pg_session_factory() as setup:
        owner = setup.get(User, first)
        assert owner is not None
        push.subscribe(setup, owner, endpoint=endpoint, p256dh="k", auth="s", now=BASE)
        setup.commit()

    with pg_session_factory() as request:
        [(sub_id, target)] = push.targets_for(request, first).items()
        assert request.in_transaction()

        with pg_session_factory() as other:
            new_owner = other.get(User, second)
            assert new_owner is not None
            push.subscribe(other, new_owner, endpoint=endpoint, p256dh="k2", auth="s2", now=BASE)
            other.commit()

        assert not push.still_bound(
            request, user_id=first, subscription_id=sub_id, endpoint=target.endpoint
        )
