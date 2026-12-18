"""The digest: what it counts, when it sends, and what it remembers."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta

import http_ece
import httpx
import pytest
import respx
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.db.models import (
    FeedItem,
    MuteKind,
    PushSubscription,
    Source,
    User,
    UserMutedTerm,
    UserPushState,
    UserReadItem,
)
from app.db.session import build_session_factory
from app.push import vapid
from app.push.digest import DigestService, digest_message
from app.push.sender import Outcome
from app.services import push
from app.settings import Settings
from tests.push.conftest import BASE_TIME, VAPID_PRIVATE_KEY, Browser

AddItem = Callable[..., FeedItem]


@pytest.fixture
def digest(engine: Engine, push_settings: Settings) -> DigestService:
    return DigestService(
        build_session_factory(engine), push_settings, vapid.load(VAPID_PRIVATE_KEY)
    )


@pytest.fixture
def browser(db_session: Session, test_user: User, make_browser: Callable[..., Browser]) -> Browser:
    """``test_user`` subscribed at BASE_TIME."""
    device = make_browser()
    push.subscribe(
        db_session,
        test_user,
        endpoint=device.endpoint,
        p256dh=device.p256dh,
        auth=device.auth,
        now=BASE_TIME,
    )
    db_session.commit()
    return device


def _received(browser: Browser, route: respx.Route) -> list[dict[str, object]]:
    return [
        json.loads(
            http_ece.decrypt(
                call.request.content,
                private_key=browser.private_key,
                auth_secret=browser.auth_raw,
                version="aes128gcm",
            )
        )
        for call in route.calls
    ]


def _state(db: Session, user: User) -> UserPushState:
    db.expire_all()
    state = db.get(UserPushState, user.id)
    assert state is not None
    return state


@respx.mock
def test_new_items_since_subscribing_are_announced_once(
    digest: DigestService, browser: Browser, add_item: AddItem, db_session: Session, test_user: User
) -> None:
    add_item("Before subscribing", fetched_at=BASE_TIME - timedelta(minutes=5))
    add_item("Kernel 7.1 released", fetched_at=BASE_TIME + timedelta(minutes=10))
    newest = add_item("Rust 2027 edition", fetched_at=BASE_TIME + timedelta(minutes=20))
    route = respx.post(browser.endpoint).mock(return_value=httpx.Response(201))

    report = digest.run(now=BASE_TIME + timedelta(minutes=30))

    assert report.notified == 1
    [message] = _received(browser, route)
    assert message["body"] == "2 new items, newest: Rust 2027 edition"
    assert message["url"] == "/feed"
    assert message["tag"] == "digest"
    state = _state(db_session, test_user)
    assert state.last_sent_at is not None
    assert state.watermark_at.replace(tzinfo=None) == newest.fetched_at.replace(tzinfo=None)


@respx.mock
def test_the_rate_cap_holds_back_the_next_digest(
    digest: DigestService, browser: Browser, add_item: AddItem
) -> None:
    route = respx.post(browser.endpoint).mock(return_value=httpx.Response(201))
    add_item("First", fetched_at=BASE_TIME + timedelta(minutes=1))
    digest.run(now=BASE_TIME + timedelta(minutes=5))

    add_item("Second", fetched_at=BASE_TIME + timedelta(minutes=10))
    digest.run(now=BASE_TIME + timedelta(minutes=5 + 239))
    assert route.call_count == 1

    add_item("Third", fetched_at=BASE_TIME + timedelta(minutes=20))
    digest.run(now=BASE_TIME + timedelta(minutes=5 + 240))
    assert route.call_count == 2
    # Only what arrived after the last digest's newest item.
    assert _received(browser, route)[-1]["body"] == "2 new items, newest: Third"


@respx.mock
def test_nothing_new_sends_nothing_and_changes_nothing(
    digest: DigestService, browser: Browser, db_session: Session, test_user: User
) -> None:
    route = respx.post(browser.endpoint).mock(return_value=httpx.Response(201))
    before = _state(db_session, test_user).watermark_at

    assert digest.run(now=BASE_TIME + timedelta(hours=5)).notified == 0

    assert not route.called
    state = _state(db_session, test_user)
    assert state.watermark_at == before
    assert state.last_sent_at is None


@respx.mock
def test_it_counts_the_feed_the_reader_sees(
    digest: DigestService,
    browser: Browser,
    add_item: AddItem,
    db_session: Session,
    test_user: User,
) -> None:
    """Read, muted, and disabled-source items are not news to this reader."""
    later = BASE_TIME + timedelta(minutes=10)
    visible = add_item("Visible", fetched_at=later)
    read = add_item("Already read", fetched_at=later)
    add_item("All about football", fetched_at=later)
    retired = Source(slug="gone", name="Gone", feed_url="https://x/", website_url="https://x/")
    retired.enabled = False
    db_session.add(retired)
    db_session.flush()
    add_item("From a disabled source", fetched_at=later, source_id=retired.id)
    db_session.add(UserReadItem(user_id=test_user.id, feed_item_id=read.id))
    db_session.add(UserMutedTerm(user_id=test_user.id, kind=MuteKind.WORD, term="football"))
    db_session.commit()
    route = respx.post(browser.endpoint).mock(return_value=httpx.Response(201))

    digest.run(now=later + timedelta(minutes=1))

    assert _received(browser, route) == [digest_message(1, visible.title)]


@respx.mock
def test_a_failed_send_leaves_the_items_to_be_counted_again(
    digest: DigestService, browser: Browser, add_item: AddItem, db_session: Session, test_user: User
) -> None:
    add_item("Waiting", fetched_at=BASE_TIME + timedelta(minutes=1))
    route = respx.post(browser.endpoint).mock(return_value=httpx.Response(503))

    assert digest.run(now=BASE_TIME + timedelta(minutes=5)).notified == 0
    state = _state(db_session, test_user)
    assert state.last_sent_at is None
    assert state.watermark_at.replace(tzinfo=None) == BASE_TIME.replace(tzinfo=None)

    route.mock(return_value=httpx.Response(201))
    assert digest.run(now=BASE_TIME + timedelta(minutes=10)).notified == 1


@respx.mock
def test_a_gone_subscription_is_deleted(
    digest: DigestService, browser: Browser, add_item: AddItem, db_session: Session
) -> None:
    add_item("Anything", fetched_at=BASE_TIME + timedelta(minutes=1))
    respx.post(browser.endpoint).mock(return_value=httpx.Response(410))

    digest.run(now=BASE_TIME + timedelta(minutes=5))

    assert db_session.scalars(select(PushSubscription)).all() == []


@respx.mock
def test_one_device_accepting_is_enough_to_move_on(
    digest: DigestService,
    browser: Browser,
    add_item: AddItem,
    db_session: Session,
    test_user: User,
    make_browser: Callable[..., Browser],
) -> None:
    other = make_browser()
    push.subscribe(
        db_session,
        test_user,
        endpoint=other.endpoint,
        p256dh=other.p256dh,
        auth=other.auth,
        now=BASE_TIME,
    )
    db_session.commit()
    add_item("Anything", fetched_at=BASE_TIME + timedelta(minutes=1))
    respx.post(browser.endpoint).mock(return_value=httpx.Response(201))
    respx.post(other.endpoint).mock(return_value=httpx.Response(500))

    assert digest.run(now=BASE_TIME + timedelta(minutes=5)).notified == 1
    assert _state(db_session, test_user).last_sent_at is not None


def test_someone_with_no_subscription_is_not_due(
    digest: DigestService, db_session: Session, test_user: User
) -> None:
    db_session.add(UserPushState(user_id=test_user.id, watermark_at=BASE_TIME))
    db_session.commit()
    assert digest.due_users(now=BASE_TIME + timedelta(days=1)) == []


def test_the_message_reads_naturally() -> None:
    assert digest_message(1, "Kernel 7.1")["body"] == "Kernel 7.1"
    assert digest_message(3, "Kernel 7.1")["body"] == "3 new items, newest: Kernel 7.1"
    assert digest_message(3, None)["body"] == "3 new items in your feed"
    long_body = str(digest_message(2, "x" * 500)["body"])
    assert len(long_body) < 160
    assert long_body.endswith("…")


@respx.mock
def test_one_device_crashing_does_not_cost_the_others(
    digest: DigestService,
    browser: Browser,
    add_item: AddItem,
    db_session: Session,
    test_user: User,
    make_browser: Callable[..., Browser],
) -> None:
    """An exception that is not an httpx.HTTPError (InvalidURL is one) must
    fail that device alone, not the person's whole digest."""
    broken = make_browser()
    push.subscribe(
        db_session,
        test_user,
        endpoint=broken.endpoint,
        p256dh=broken.p256dh,
        auth=broken.auth,
        now=BASE_TIME,
    )
    db_session.commit()
    add_item("Anything", fetched_at=BASE_TIME + timedelta(minutes=1))
    good = respx.post(browser.endpoint).mock(return_value=httpx.Response(201))
    respx.post(broken.endpoint).mock(side_effect=httpx.InvalidURL("bad"))

    report = digest.run(now=BASE_TIME + timedelta(minutes=5))

    assert (report.notified, report.failed) == (1, 0)
    assert good.called
    assert _state(db_session, test_user).last_sent_at is not None


@respx.mock
def test_the_read_gate_is_released_before_anything_is_sent(
    digest: DigestService, browser: Browser, add_item: AddItem
) -> None:
    """The gate keeps reads out of a half-finished refresh. Held across the
    sends, a slow push service would stall every refresh behind it."""
    events: list[str] = []

    class Gate:
        def __enter__(self) -> None:
            events.append("gate taken")

        def __exit__(self, *exc: object) -> None:
            events.append("gate released")

    def accept(request: httpx.Request) -> httpx.Response:
        events.append("sent")
        return httpx.Response(201)

    add_item("Anything", fetched_at=BASE_TIME + timedelta(minutes=1))
    respx.post(browser.endpoint).mock(side_effect=accept)

    assert digest.run(now=BASE_TIME + timedelta(minutes=5), read_gate=Gate()).notified == 1
    assert events == ["gate taken", "gate released", "sent"]


def test_a_gone_reply_deletes_only_the_subscription_it_was_sent_to(
    db_session: Session, test_user: User, browser: Browser
) -> None:
    """SQLite can hand a deleted row's id to a new device while a send is in
    flight. A late 410 for the old endpoint must not delete the new one."""
    [(sub_id, sent)] = push.targets_for(db_session, test_user.id).items()
    row = db_session.get(PushSubscription, sub_id)
    assert row is not None
    row.endpoint = sent.endpoint + "-reused-id"  # the id now names another device
    db_session.commit()

    push.record_outcomes(db_session, {sub_id: Outcome.GONE}, {sub_id: sent}, now=BASE_TIME)
    db_session.commit()

    assert db_session.get(PushSubscription, sub_id) is not None


class _MovesTheEndpoint:
    """A read gate that, as it is released, lets the device sign in as
    somebody else: exactly the window between the digest's read and its
    sends, with the read's session already closed."""

    def __init__(self, engine: Engine, device: Browser, new_owner: User) -> None:
        self._factory = build_session_factory(engine)
        self._device = device
        self._new_owner = new_owner

    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: object) -> None:
        with self._factory() as db:
            new_owner = db.get(User, self._new_owner.id)
            assert new_owner is not None
            push.subscribe(
                db,
                new_owner,
                endpoint=self._device.endpoint,
                p256dh=self._device.p256dh,
                auth=self._device.auth,
                now=BASE_TIME,
            )
            db.commit()


@pytest.fixture
def someone_else(db_session: Session) -> User:
    user = User(github_id=777, github_login="someone-else")
    db_session.add(user)
    db_session.commit()
    return user


@respx.mock
def test_a_device_that_changed_hands_mid_digest_is_not_sent_the_old_owners_digest(
    digest: DigestService,
    engine: Engine,
    browser: Browser,
    add_item: AddItem,
    db_session: Session,
    test_user: User,
    someone_else: User,
) -> None:
    add_item("Only for test_user", fetched_at=BASE_TIME + timedelta(minutes=1))
    route = respx.post(browser.endpoint).mock(return_value=httpx.Response(201))

    report = digest.run(
        now=BASE_TIME + timedelta(minutes=5),
        read_gate=_MovesTheEndpoint(engine, browser, someone_else),
    )

    assert not route.called, "the previous owner's digest went to the new owner's device"
    assert report.notified == 0
    # Nothing was delivered, so the items wait for test_user's next device.
    state = _state(db_session, test_user)
    assert state.last_sent_at is None
    # And the row is the new owner's, untouched by an outcome it never had.
    db_session.expire_all()
    [row] = db_session.scalars(select(PushSubscription)).all()
    assert row.user_id == someone_else.id


@respx.mock
def test_a_moved_device_costs_the_owner_only_that_device(
    digest: DigestService,
    engine: Engine,
    browser: Browser,
    add_item: AddItem,
    db_session: Session,
    test_user: User,
    someone_else: User,
    make_browser: Callable[..., Browser],
) -> None:
    kept = make_browser()
    push.subscribe(
        db_session,
        test_user,
        endpoint=kept.endpoint,
        p256dh=kept.p256dh,
        auth=kept.auth,
        now=BASE_TIME,
    )
    db_session.commit()
    add_item("Anything", fetched_at=BASE_TIME + timedelta(minutes=1))
    moved = respx.post(browser.endpoint).mock(return_value=httpx.Response(201))
    stayed = respx.post(kept.endpoint).mock(return_value=httpx.Response(201))

    report = digest.run(
        now=BASE_TIME + timedelta(minutes=5),
        read_gate=_MovesTheEndpoint(engine, browser, someone_else),
    )

    assert report.notified == 1
    assert stayed.call_count == 1
    assert not moved.called


def test_still_bound_needs_all_three_of_id_endpoint_and_owner(
    db_session: Session, test_user: User, someone_else: User, browser: Browser
) -> None:
    [(sub_id, target)] = push.targets_for(db_session, test_user.id).items()

    def bound(user_id: int, subscription_id: int, endpoint: str) -> bool:
        return push.still_bound(
            db_session, user_id=user_id, subscription_id=subscription_id, endpoint=endpoint
        )

    assert bound(test_user.id, sub_id, target.endpoint)
    assert not bound(someone_else.id, sub_id, target.endpoint)
    assert not bound(test_user.id, sub_id + 1, target.endpoint)
    assert not bound(test_user.id, sub_id, target.endpoint + "-other")
