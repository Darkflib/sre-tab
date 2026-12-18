"""Two first subscriptions for one person, arriving together.

The window is between whatever ``push.subscribe`` reads and the row it
writes: another request's row lands in it, and a read-then-insert body
loses with an ``IntegrityError`` — a 500 for whichever request came
second. Two connections cannot hold write transactions open at once on
SQLite, so the real race is in ``tests/postgres/test_push.py``; here the
competing row is put in place immediately before the service's own
``INSERT`` reaches the database, which is the same state as far as the
statement is concerned, and runs everywhere.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session

from app.db.models import PushSubscription, User, UserPushState
from app.services import push
from tests.push.conftest import BASE_TIME, Browser

ENDPOINT = "https://fcm.googleapis.com/fcm/send/raced"


@contextmanager
def _lands_first(engine: Engine, table: str, sql: str, params: tuple[Any, ...]) -> Iterator[None]:
    """Run ``sql`` on the raw connection just before the first INSERT into
    ``table``, as a concurrent request that got there first would have."""
    fired: list[bool] = []

    def before(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        if not fired and statement.lstrip().upper().startswith(f"INSERT INTO {table.upper()}"):
            fired.append(True)
            cursor.connection.execute(sql, params)

    event.listen(engine, "before_cursor_execute", before)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", before)
    assert fired, f"no INSERT into {table} was issued, so nothing raced it"


def _other_user(db: Session) -> User:
    user = User(github_id=31337, github_login="other")
    db.add(user)
    db.commit()
    return user


def test_a_subscription_row_that_lands_first_is_taken_over_not_a_500(
    engine: Engine, db_session: Session, test_user: User, make_browser: Callable[..., Browser]
) -> None:
    """The same endpoint, stored a moment earlier by another request — the
    previous account's sync on this device, say."""
    other = _other_user(db_session)
    device = make_browser(ENDPOINT)

    with _lands_first(
        engine,
        "push_subscriptions",
        "INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth) VALUES (?, ?, ?, ?)",
        (other.id, ENDPOINT, "stale-key", "stale-auth"),
    ):
        push.subscribe(
            db_session,
            test_user,
            endpoint=device.endpoint,
            p256dh=device.p256dh,
            auth=device.auth,
            now=BASE_TIME,
        )
    db_session.commit()

    db_session.expire_all()
    [row] = db_session.scalars(select(PushSubscription)).all()
    assert (row.user_id, row.p256dh, row.auth) == (test_user.id, device.p256dh, device.auth)


def test_a_push_state_row_that_lands_first_keeps_its_clock(
    engine: Engine, db_session: Session, test_user: User, make_browser: Callable[..., Browser]
) -> None:
    """Two devices turned on at once: the first to land starts the clock,
    and the second neither fails nor restarts it."""
    first_clock = BASE_TIME - timedelta(minutes=1)
    device = make_browser()

    with _lands_first(
        engine,
        "user_push_state",
        "INSERT INTO user_push_state (user_id, watermark_at) VALUES (?, ?)",
        (test_user.id, first_clock.replace(tzinfo=None).isoformat(sep=" ")),
    ):
        push.subscribe(
            db_session,
            test_user,
            endpoint=device.endpoint,
            p256dh=device.p256dh,
            auth=device.auth,
            now=BASE_TIME,
        )
    db_session.commit()

    db_session.expire_all()
    state = db_session.get(UserPushState, test_user.id)
    assert state is not None
    assert state.watermark_at.replace(tzinfo=None) == first_clock.replace(tzinfo=None)
    assert push.subscription_count(db_session, test_user.id) == 1
