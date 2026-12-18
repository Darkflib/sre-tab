"""One message to one subscription: the allow-list, the encryption, the
VAPID header, and what each push-service answer means."""

from __future__ import annotations

import json
from collections.abc import Callable

import http_ece
import httpx
import pytest
import respx
from py_vapid import Vapid

from app.push import vapid
from app.push.sender import (
    MAX_PAYLOAD_BYTES,
    Outcome,
    Target,
    build_client,
    encrypt,
    is_push_endpoint,
    send,
)
from tests.push.conftest import VAPID_PRIVATE_KEY, Browser

MESSAGE = {"title": "Dev News", "body": "3 new items", "url": "/feed", "tag": "digest"}


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://web.push.apple.com/QABC",
        "https://wns2-par02p.notify.windows.com/w/?token=abc",
        "https://FCM.googleapis.com/fcm/send/abc",
        "https://fcm.googleapis.com:443/fcm/send/abc",
    ],
)
def test_the_push_services_browsers_use_are_accepted(endpoint: str) -> None:
    assert is_push_endpoint(endpoint)


@pytest.mark.parametrize(
    "endpoint",
    [
        # Plain http, even to a real service.
        "http://fcm.googleapis.com/fcm/send/abc",
        # A lookalike that merely ends in the right characters.
        "https://evilfcm.googleapis.com.attacker.example/x",
        "https://notfcm.googleapis.com/x",
        "https://fcm.googleapis.com.attacker.example/x",
        # The kinds of target a forged subscription would aim at.
        "https://169.254.169.254/latest/meta-data/",
        "https://localhost/admin",
        "https://sretab.internal/api/v1/me",
        # Credentials and odd ports on a real host.
        "https://user:pass@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",
        "https://fcm.googleapis.com:notaport/x",
        "",
        "not a url",
        # urlsplit drops these silently, then httpx refuses the URL at send
        # time: approving one would store a row that can never be sent to.
        "https://fcm.googleapis.com/\n/fcm/send/x",
        "https://fcm.googleapis.com/fcm/send/\tx",
        "https://fcm.googleapis.com/fcm/send/a b",
    ],
)
def test_anything_else_is_refused(endpoint: str) -> None:
    assert not is_push_endpoint(endpoint)


def test_the_payload_decrypts_with_the_browsers_keys(make_browser: Callable[..., Browser]) -> None:
    """The encryption is checked by doing what the browser does with it,
    holding the private key the server never sees."""
    browser = make_browser()
    payload = json.dumps(MESSAGE).encode()

    body = encrypt(payload, p256dh=browser.p256dh, auth=browser.auth)

    assert body != payload
    decrypted = http_ece.decrypt(
        body, private_key=browser.private_key, auth_secret=browser.auth_raw, version="aes128gcm"
    )
    assert decrypted == payload


def test_each_message_is_encrypted_afresh(make_browser: Callable[..., Browser]) -> None:
    browser = make_browser()
    first = encrypt(b"same", p256dh=browser.p256dh, auth=browser.auth)
    second = encrypt(b"same", p256dh=browser.p256dh, auth=browser.auth)
    assert first != second


def _target(browser: Browser) -> Target:
    return Target(endpoint=browser.endpoint, p256dh=browser.p256dh, auth=browser.auth)


@respx.mock
def test_a_delivered_message_carries_a_valid_vapid_token(
    make_browser: Callable[..., Browser],
) -> None:
    browser = make_browser()
    route = respx.post(browser.endpoint).mock(return_value=httpx.Response(201))
    key = vapid.load(VAPID_PRIVATE_KEY)

    with build_client() as client:
        outcome = send(client, key, _target(browser), MESSAGE, subject="mailto:ops@example.org")

    assert outcome is Outcome.DELIVERED
    request = route.calls.last.request
    authorization = request.headers["Authorization"]
    assert authorization.startswith("vapid t=")
    assert f"k={vapid.public_key(key)}" in authorization
    # Verified the way a push service verifies it, against the key the
    # header names.
    assert Vapid.verify(authorization)
    token = authorization.split("t=", 1)[1].split(",", 1)[0]
    claims = json.loads(vapid.b64url_decode(token.split(".")[1]))
    assert claims["aud"] == "https://fcm.googleapis.com"
    assert claims["sub"] == "mailto:ops@example.org"
    assert request.headers["Content-Encoding"] == "aes128gcm"
    assert int(request.headers["TTL"]) > 0
    assert (
        json.loads(
            http_ece.decrypt(
                request.content,
                private_key=browser.private_key,
                auth_secret=browser.auth_raw,
                version="aes128gcm",
            )
        )
        == MESSAGE
    )


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (200, Outcome.DELIVERED),
        (201, Outcome.DELIVERED),
        (404, Outcome.GONE),
        (410, Outcome.GONE),
        # Could be a key mismatch, could be this server's own bug: kept.
        (403, Outcome.FAILED),
        (400, Outcome.FAILED),
        (413, Outcome.FAILED),
        (429, Outcome.FAILED),
        (500, Outcome.FAILED),
        (503, Outcome.FAILED),
    ],
)
@respx.mock
def test_each_answer_maps_to_an_outcome(
    make_browser: Callable[..., Browser], status: int, expected: Outcome
) -> None:
    browser = make_browser()
    respx.post(browser.endpoint).mock(return_value=httpx.Response(status))

    with build_client() as client:
        outcome = send(
            client,
            vapid.load(VAPID_PRIVATE_KEY),
            _target(browser),
            MESSAGE,
            subject="mailto:a@b.org",
        )

    assert outcome is expected


@respx.mock
def test_a_redirect_is_not_followed(make_browser: Callable[..., Browser]) -> None:
    browser = make_browser()
    respx.post(browser.endpoint).mock(
        return_value=httpx.Response(307, headers={"Location": "https://169.254.169.254/"})
    )
    elsewhere = respx.post("https://169.254.169.254/").mock(return_value=httpx.Response(201))

    with build_client() as client:
        outcome = send(
            client,
            vapid.load(VAPID_PRIVATE_KEY),
            _target(browser),
            MESSAGE,
            subject="mailto:a@b.org",
        )

    assert outcome is Outcome.FAILED
    assert not elsewhere.called


@respx.mock
def test_a_network_failure_is_an_outcome_not_an_exception(
    make_browser: Callable[..., Browser],
) -> None:
    browser = make_browser()
    respx.post(browser.endpoint).mock(side_effect=httpx.ConnectTimeout("slow"))

    with build_client() as client:
        outcome = send(
            client,
            vapid.load(VAPID_PRIVATE_KEY),
            _target(browser),
            MESSAGE,
            subject="mailto:a@b.org",
        )

    assert outcome is Outcome.FAILED


@respx.mock(assert_all_mocked=True)
def test_a_stored_endpoint_off_the_allow_list_is_never_requested(
    make_browser: Callable[..., Browser],
) -> None:
    """The subscribe-time check is repeated at send time, so a row written
    some other way still cannot aim this server elsewhere."""
    browser = make_browser("https://169.254.169.254/latest/meta-data/")

    with build_client() as client:
        outcome = send(
            client,
            vapid.load(VAPID_PRIVATE_KEY),
            _target(browser),
            MESSAGE,
            subject="mailto:a@b.org",
        )

    assert outcome is Outcome.FAILED
    assert not respx.calls


def test_a_malformed_stored_key_fails_without_a_request(
    make_browser: Callable[..., Browser],
) -> None:
    browser = make_browser()
    target = Target(endpoint=browser.endpoint, p256dh="AAAA", auth=browser.auth)

    with respx.mock(assert_all_called=False) as mock, build_client() as client:
        outcome = send(
            client, vapid.load(VAPID_PRIVATE_KEY), target, MESSAGE, subject="mailto:a@b.org"
        )

    assert outcome is Outcome.FAILED
    assert not mock.calls


def test_an_oversized_payload_is_a_programming_error(make_browser: Callable[..., Browser]) -> None:
    browser = make_browser()
    with pytest.raises(ValueError, match="payload"), build_client() as client:
        send(
            client,
            vapid.load(VAPID_PRIVATE_KEY),
            _target(browser),
            {"body": "x" * MAX_PAYLOAD_BYTES},
            subject="mailto:a@b.org",
        )


def test_a_key_that_is_not_p256_is_refused() -> None:
    with pytest.raises(vapid.VapidKeyError):
        vapid.load("not-a-key")


# --- the VAPID subject --------------------------------------------------


@pytest.mark.parametrize(
    ("base_url", "subject", "expected"),
    [
        ("https://news.example.org", "", "https://news.example.org"),
        # py-vapid refuses each of these as given; the host alone is fine.
        ("https://news.example.org/", "", "https://news.example.org"),
        ("https://news.example.org:8443/app", "", "https://news.example.org"),
        # No https host to fall back on.
        ("http://localhost:8000", "", ""),
        # An explicit subject always wins.
        ("http://localhost:8000", "mailto:ops@example.org", "mailto:ops@example.org"),
    ],
)
def test_the_subject_falls_back_to_the_base_url_host(
    base_url: str, subject: str, expected: str
) -> None:
    from app.settings import Settings

    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, app_base_url=base_url, vapid_subject=subject
    )
    assert settings.vapid_claim_subject == expected


@pytest.mark.parametrize(
    ("base_url", "subject", "usable"),
    [
        ("https://news.example.org/", "", True),
        ("http://localhost:8000", "", False),
        ("http://localhost:8000", "https://news.example.org/path", False),
        ("http://localhost:8000", "ops@example.org", False),
        ("http://localhost:8000", "mailto:ops@example.org", True),
    ],
)
def test_push_is_off_when_no_usable_subject_can_be_signed(
    base_url: str, subject: str, usable: bool
) -> None:
    """Otherwise push reports available and every send fails at signing."""
    from pydantic import SecretStr

    from app.push.digest import configured_vapid
    from app.settings import Settings

    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        app_base_url=base_url,
        vapid_subject=subject,
        vapid_private_key=SecretStr(VAPID_PRIVATE_KEY),
    )
    assert (configured_vapid(settings) is not None) is usable


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (httpx.Response(201), Outcome.DELIVERED),
        (httpx.Response(410), Outcome.GONE),
        (httpx.Response(503), Outcome.FAILED),
        (httpx.ConnectError("refused"), Outcome.FAILED),
    ],
    ids=["delivered", "gone", "refused", "network-error"],
)
def test_send_never_logs_the_capability_url(
    make_browser: Callable[..., Browser],
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    reply: httpx.Response | Exception,
    expected: Outcome,
) -> None:
    """Through ``send`` itself, under the production logging chain: the
    endpoint's path and query string reach neither httpx's stdlib logger
    nor structlog's output, whatever the push service answers."""
    import logging

    import structlog
    from pydantic import SecretStr

    from app.logging import configure_logging
    from app.settings import Settings

    browser = make_browser(
        endpoint="https://fcm.googleapis.com/fcm/send/path-secret-token?q=query-secret-token"
    )
    configure_logging(
        Settings(  # type: ignore[call-arg]
            _env_file=None,
            database_url="sqlite://",
            session_secret=SecretStr("test-session-secret"),
            log_json=True,
        )
    )
    try:
        caplog.set_level(logging.DEBUG)
        with respx.mock:
            route = respx.post(browser.endpoint)
            if isinstance(reply, Exception):
                route.mock(side_effect=reply)
            else:
                route.mock(return_value=reply)
            with build_client() as client:
                outcome = send(
                    client,
                    vapid.load(VAPID_PRIVATE_KEY),
                    _target(browser),
                    MESSAGE,
                    subject="mailto:ops@example.org",
                )
    finally:
        structlog.reset_defaults()

    assert outcome is expected
    logged = caplog.text + capsys.readouterr().out
    assert "secret-token" not in logged
    if expected is not Outcome.DELIVERED:
        # Not a silent pass: the failure was logged, and by host.
        assert "fcm.googleapis.com" in logged
