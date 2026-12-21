"""``/api/v1/me/push`` — what the Settings screen drives.

Signed in with a real session and CSRF pair rather than a dependency
override, because one property here is about the credential: these
routes refuse an API token, even a full one.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import httpx
import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.api.v1 import push as push_routes
from app.auth import api_tokens
from app.auth.sessions import create_session
from app.db.models import ApiTokenScope, PushSubscription, User, UserPushState
from app.db.session import build_session_factory
from app.main import create_app
from app.push import vapid
from app.push.sender import Target
from app.security.csrf import generate_csrf_token
from app.services import push as push_service
from app.settings import Settings
from tests.push.conftest import FCM, VAPID_PRIVATE_KEY, Browser

PUSH = "/api/v1/me/push"
SUBSCRIPTIONS = f"{PUSH}/subscriptions"


class Signed:
    def __init__(self, client: TestClient, headers: dict[str, str]) -> None:
        self.client = client
        self.headers = headers

    def subscribe(self, body: object) -> httpx.Response:
        response: httpx.Response = self.client.post(SUBSCRIPTIONS, json=body, headers=self.headers)
        return response

    def unsubscribe(self, endpoint: str) -> httpx.Response:
        response: httpx.Response = self.client.delete(
            SUBSCRIPTIONS, params={"endpoint": endpoint}, headers=self.headers
        )
        return response


def _sign(app: FastAPI, db: Session, user: User, settings: Settings) -> Signed:
    client = TestClient(app, base_url="https://testserver")
    session_token = create_session(db, user, settings)
    db.commit()
    csrf = generate_csrf_token(settings.session_secret.get_secret_value(), session_token)
    client.cookies.set(settings.session_cookie_name, session_token)
    client.cookies.set(settings.csrf_cookie_name, csrf)
    return Signed(client, {settings.csrf_header_name: csrf})


@pytest.fixture(autouse=True)
def _fresh_limiter() -> Iterator[None]:
    push_routes.test_limiter.reset()
    yield
    push_routes.test_limiter.reset()


@pytest.fixture
def push_app(push_settings: Settings, engine: Engine) -> FastAPI:
    return create_app(push_settings, engine=engine)


@pytest.fixture
def signed(
    push_app: FastAPI, db_session: Session, test_user: User, push_settings: Settings
) -> Signed:
    return _sign(push_app, db_session, test_user, push_settings)


@pytest.fixture
def other_user(db_session: Session) -> User:
    user = User(github_id=1000002, github_login="hubot")
    db_session.add(user)
    db_session.commit()
    return user


def _endpoints(db: Session) -> dict[str, int]:
    db.expire_all()
    return {row.endpoint: row.user_id for row in db.scalars(select(PushSubscription))}


# --- status -------------------------------------------------------------


def test_status_offers_the_key_to_subscribe_with(signed: Signed) -> None:
    body = signed.client.get(PUSH).json()
    assert body == {
        "available": True,
        "public_key": vapid.public_key(vapid.load(VAPID_PRIVATE_KEY)),
        "subscriptions": 0,
        "digest_interval_minutes": 240,
    }


def test_status_says_so_when_push_is_not_configured(
    app: FastAPI, db_session: Session, test_user: User, settings: Settings
) -> None:
    signed = _sign(app, db_session, test_user, settings)
    body = signed.client.get(PUSH).json()
    assert body["available"] is False
    assert body["public_key"] is None


def test_a_malformed_key_turns_push_off_rather_than_failing(
    engine: Engine, db_session: Session, test_user: User, push_settings: Settings
) -> None:
    from pydantic import SecretStr

    broken = push_settings.model_copy(update={"vapid_private_key": SecretStr("nonsense")})
    signed = _sign(create_app(broken, engine=engine), db_session, test_user, broken)
    assert signed.client.get(PUSH).json()["available"] is False


# --- subscribe and unsubscribe -------------------------------------------


def test_subscribing_stores_the_browser_and_starts_the_clock(
    signed: Signed, make_browser: Callable[..., Browser], db_session: Session, test_user: User
) -> None:
    browser = make_browser()

    response = signed.subscribe(browser.subscription_json())

    assert response.status_code == 204, response.text
    assert _endpoints(db_session) == {browser.endpoint: test_user.id}
    assert db_session.get(UserPushState, test_user.id) is not None
    assert signed.client.get(PUSH).json()["subscriptions"] == 1


def test_subscribing_twice_is_one_subscription(
    signed: Signed, make_browser: Callable[..., Browser], db_session: Session
) -> None:
    browser = make_browser()
    assert signed.subscribe(browser.subscription_json()).status_code == 204
    assert signed.subscribe(browser.subscription_json()).status_code == 204
    assert len(_endpoints(db_session)) == 1


def test_a_device_that_signs_in_as_someone_else_moves_to_them(
    signed: Signed,
    push_app: FastAPI,
    make_browser: Callable[..., Browser],
    db_session: Session,
    other_user: User,
    push_settings: Settings,
) -> None:
    browser = make_browser()
    signed.subscribe(browser.subscription_json())

    other = _sign(push_app, db_session, other_user, push_settings)
    assert other.subscribe(browser.subscription_json()).status_code == 204

    assert _endpoints(db_session) == {browser.endpoint: other_user.id}


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://169.254.169.254/latest/meta-data/",
        "http://fcm.googleapis.com/fcm/send/x",
        "https://fcm.googleapis.com.attacker.example/x",
        "https://example.org/" + "x" * 3000,
    ],
)
def test_an_endpoint_that_is_not_a_push_service_is_refused(
    signed: Signed, make_browser: Callable[..., Browser], db_session: Session, endpoint: str
) -> None:
    body = make_browser().subscription_json() | {"endpoint": endpoint}
    assert signed.subscribe(body).status_code == 422
    assert _endpoints(db_session) == {}


@pytest.mark.parametrize(
    "keys",
    [
        {"p256dh": "AAAA", "auth": "AAAAAAAAAAAAAAAAAAAAAA"},
        {"p256dh": "not base64!", "auth": "AAAAAAAAAAAAAAAAAAAAAA"},
        # Right length, compressed-point prefix.
        {"p256dh": "Ag" + "A" * 85, "auth": "AAAAAAAAAAAAAAAAAAAAAA"},
        {"auth": "AAAAAAAAAAAAAAAAAAAAAA"},
    ],
)
def test_keys_that_could_not_encrypt_are_refused(
    signed: Signed, make_browser: Callable[..., Browser], keys: dict[str, str]
) -> None:
    good = make_browser()
    assert signed.subscribe({"endpoint": good.endpoint, "keys": keys}).status_code == 422


def test_a_short_auth_secret_is_refused(
    signed: Signed, make_browser: Callable[..., Browser]
) -> None:
    good = make_browser()
    body = good.subscription_json()
    body["keys"] = {"p256dh": good.p256dh, "auth": "AAAA"}
    assert signed.subscribe(body).status_code == 422


def test_subscribing_where_push_is_not_configured_is_a_conflict(
    app: FastAPI,
    db_session: Session,
    test_user: User,
    settings: Settings,
    make_browser: Callable[..., Browser],
) -> None:
    signed = _sign(app, db_session, test_user, settings)
    assert signed.subscribe(make_browser().subscription_json()).status_code == 409


def test_unsubscribing_forgets_only_your_own(
    signed: Signed,
    push_app: FastAPI,
    make_browser: Callable[..., Browser],
    db_session: Session,
    other_user: User,
    test_user: User,
    push_settings: Settings,
) -> None:
    mine, theirs = make_browser(), make_browser()
    signed.subscribe(mine.subscription_json())
    _sign(push_app, db_session, other_user, push_settings).subscribe(theirs.subscription_json())

    assert signed.unsubscribe(theirs.endpoint).status_code == 204
    assert signed.unsubscribe(f"{FCM}never-existed").status_code == 204
    assert _endpoints(db_session) == {mine.endpoint: test_user.id, theirs.endpoint: other_user.id}

    assert signed.unsubscribe(mine.endpoint).status_code == 204
    assert _endpoints(db_session) == {theirs.endpoint: other_user.id}


def test_mutations_need_the_csrf_header(
    signed: Signed, make_browser: Callable[..., Browser], db_session: Session
) -> None:
    response = signed.client.post(SUBSCRIPTIONS, json=make_browser().subscription_json())
    assert response.status_code == 403
    assert _endpoints(db_session) == {}


def test_an_api_token_cannot_manage_push(
    push_app: FastAPI, db_session: Session, test_user: User
) -> None:
    issued = api_tokens.create_token(db_session, test_user, label="ci", scope=ApiTokenScope.FULL)
    db_session.commit()
    client = TestClient(push_app, base_url="https://testserver")

    response = client.get(PUSH, headers={"Authorization": f"Bearer {issued.value}"})

    assert response.status_code == 403


# --- test notification --------------------------------------------------


@respx.mock
def test_a_test_notification_reaches_every_device_and_prunes_the_gone(
    signed: Signed, make_browser: Callable[..., Browser], db_session: Session, test_user: User
) -> None:
    live, gone = make_browser(), make_browser()
    signed.subscribe(live.subscription_json())
    signed.subscribe(gone.subscription_json())
    respx.post(live.endpoint).mock(return_value=httpx.Response(201))
    respx.post(gone.endpoint).mock(return_value=httpx.Response(410))

    response = signed.client.post(f"{PUSH}/test", headers=signed.headers)

    assert response.status_code == 200, response.text
    assert response.json() == {"delivered": 1, "removed": 1, "failed": 0}
    assert _endpoints(db_session) == {live.endpoint: test_user.id}


@respx.mock
def test_test_notifications_are_throttled(
    signed: Signed, make_browser: Callable[..., Browser]
) -> None:
    browser = make_browser()
    signed.subscribe(browser.subscription_json())
    respx.post(browser.endpoint).mock(return_value=httpx.Response(201))

    statuses = [
        signed.client.post(f"{PUSH}/test", headers=signed.headers).status_code for _ in range(4)
    ]

    assert statuses == [200, 200, 200, 429]


@respx.mock
def test_a_test_notification_skips_a_device_that_changed_hands_after_the_read(
    signed: Signed,
    make_browser: Callable[..., Browser],
    engine: Engine,
    db_session: Session,
    test_user: User,
    other_user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The window the digest closes, in the one other place that sends: the
    device signs in as somebody else between the route's read and its POST."""
    kept, moved = make_browser(), make_browser()
    signed.subscribe(kept.subscription_json())
    signed.subscribe(moved.subscription_json())
    kept_route = respx.post(kept.endpoint).mock(return_value=httpx.Response(201))
    moved_route = respx.post(moved.endpoint).mock(return_value=httpx.Response(201))
    real_targets_for = push_service.targets_for

    def read_then_move(db: Session, user_id: int) -> dict[int, Target]:
        targets = real_targets_for(db, user_id)
        with build_session_factory(engine)() as other:
            new_owner = other.get(User, other_user.id)
            assert new_owner is not None
            push_service.subscribe(
                other,
                new_owner,
                endpoint=moved.endpoint,
                p256dh=moved.p256dh,
                auth=moved.auth,
                now=datetime.now(UTC),
            )
            other.commit()
        return targets

    monkeypatch.setattr(push_service, "targets_for", read_then_move)

    response = signed.client.post(f"{PUSH}/test", headers=signed.headers)

    assert response.status_code == 200, response.text
    assert not moved_route.called, "the caller's test went to a device someone else now holds"
    assert kept_route.call_count == 1
    assert response.json() == {"delivered": 1, "removed": 0, "failed": 0}
    assert _endpoints(db_session) == {kept.endpoint: test_user.id, moved.endpoint: other_user.id}
