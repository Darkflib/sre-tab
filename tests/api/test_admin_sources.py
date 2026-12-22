"""Source administration over HTTP: who may, what it refuses, what it writes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1 import admin
from app.auth import api_tokens
from app.auth.sessions import create_session
from app.db.models import ApiTokenScope, Bookmark, FeedItem, Source, SourceStatus, User
from app.security.csrf import generate_csrf_token
from app.services import opml
from app.settings import Settings
from tests.api.conftest import Catalogue

NEW: dict[str, Any] = {
    "slug": "phoronix",
    "name": "Phoronix",
    "feed_url": "https://www.phoronix.com/rss.php",
    "website_url": "https://www.phoronix.com/",
}

ROUTES: list[tuple[str, str, dict[str, Any]]] = [
    ("GET", "/api/v1/admin/sources", {}),
    ("POST", "/api/v1/admin/sources", {"json": NEW}),
    ("PATCH", "/api/v1/admin/sources/lobsters", {"json": {"enabled": False}}),
    ("DELETE", "/api/v1/admin/sources/lobsters", {}),
    ("GET", "/api/v1/admin/opml", {}),
    ("POST", "/api/v1/admin/opml", {"content": b"<opml/>"}),
]


def _opml(*outlines: str) -> bytes:
    return f'<opml version="2.0"><body>{"".join(outlines)}</body></opml>'.encode()


@pytest.fixture
def admin_client(authed_client: TestClient, test_user: User, db_session: Session) -> TestClient:
    test_user.is_admin = True
    db_session.commit()
    return authed_client


# --- who may ------------------------------------------------------------


def test_the_route_table_here_is_the_whole_router() -> None:
    declared = {
        (method, route.path.replace("{slug}", "lobsters"))  # type: ignore[attr-defined]
        for route in admin.router.routes
        for method in route.methods  # type: ignore[attr-defined]
    }
    assert declared == {(method, path.removeprefix("/api/v1")) for method, path, _ in ROUTES}


@pytest.mark.parametrize(("method", "path", "kwargs"), ROUTES)
def test_anonymous_is_401(
    client: TestClient, catalogue: Catalogue, method: str, path: str, kwargs: dict[str, Any]
) -> None:
    assert client.request(method, path, **kwargs).status_code == 401


@pytest.mark.parametrize(("method", "path", "kwargs"), ROUTES)
def test_an_ordinary_user_is_403(
    authed_client: TestClient, catalogue: Catalogue, method: str, path: str, kwargs: dict[str, Any]
) -> None:
    response = authed_client.request(method, path, **kwargs)
    assert response.status_code == 403
    assert response.json()["detail"] == "Administrator access is required."


@pytest.mark.parametrize(("method", "path", "kwargs"), ROUTES)
def test_an_administrators_full_token_is_403(
    client: TestClient,
    db_session: Session,
    test_user: User,
    catalogue: Catalogue,
    method: str,
    path: str,
    kwargs: dict[str, Any],
) -> None:
    test_user.is_admin = True
    issued = api_tokens.create_token(
        db_session, test_user, label="script", scope=ApiTokenScope.FULL, expires_at=None
    )
    db_session.commit()
    headers = {"Authorization": f"Bearer {issued.value}"}

    assert client.get("/api/v1/me", headers=headers).status_code == 200
    response = client.request(method, path, headers=headers, **kwargs)
    assert response.status_code == 403
    assert "not an API token" in response.json()["detail"]


def test_an_administrator_taken_off_the_allow_list_loses_it_at_once(
    sign_in: Callable[[User], TestClient], second_user: User, db_session: Session
) -> None:
    second_user.is_admin = True  # signed in, and not in allowed_github_ids
    db_session.commit()
    assert sign_in(second_user).get("/api/v1/admin/sources").status_code == 403


def test_a_real_session_works_and_needs_csrf(
    app: FastAPI,
    client: TestClient,
    db_session: Session,
    test_user: User,
    settings: Settings,
    catalogue: Catalogue,
) -> None:
    test_user.is_admin = True
    session_token = create_session(db_session, test_user, settings)
    db_session.commit()
    csrf = generate_csrf_token(settings.session_secret.get_secret_value(), session_token)
    client.cookies.set(settings.session_cookie_name, session_token)
    client.cookies.set(settings.csrf_cookie_name, csrf)
    body = _opml('<outline text="LWN" xmlUrl="https://lwn.net/headlines/newrss"/>')

    refused = client.post("/api/v1/admin/opml", content=body)
    assert (refused.status_code, refused.json()["detail"]) == (403, "CSRF validation failed")
    headers = {settings.csrf_header_name: csrf, "Content-Type": "application/xml"}
    assert client.post("/api/v1/admin/opml", content=body, headers=headers).status_code == 200


# --- sources ------------------------------------------------------------


def test_the_listing_includes_what_readers_are_not_shown(
    admin_client: TestClient, catalogue: Catalogue, db_session: Session, test_user: User
) -> None:
    db_session.add(Bookmark(user_id=test_user.id, feed_item_id=catalogue.items["lobsters"]))
    db_session.add(
        SourceStatus(
            source_id=catalogue.sources["lobsters"],
            last_error_class="FetchError",
            last_error_detail="HTTP 502",
            consecutive_failures=2,
        )
    )
    db_session.commit()

    payload = admin_client.get("/api/v1/admin/sources").json()
    by_slug = {source["slug"]: source for source in payload["sources"]}
    assert by_slug["retired"]["enabled"] is False
    assert "legacy" in {topic["slug"] for topic in payload["topics"]}
    assert by_slug["lobsters"]["last_error"] == "FetchError: HTTP 502"
    assert (by_slug["lobsters"]["item_count"], by_slug["lobsters"]["bookmark_count"]) == (1, 1)
    assert by_slug["hacker-news"]["bookmark_count"] == 0


def test_add_then_edit(admin_client: TestClient, catalogue: Catalogue) -> None:
    created = admin_client.post("/api/v1/admin/sources", json={**NEW, "topics": ["python"]})
    assert created.status_code == 201
    assert created.json()["topics"] == ["python"]

    edited = admin_client.patch(
        "/api/v1/admin/sources/phoronix",
        json={"name": "Phoronix News", "topics": ["webdev"], "icon_url": "https://a.example.org/i"},
    ).json()
    assert (edited["name"], edited["topics"]) == ("Phoronix News", ["webdev"])
    assert edited["feed_url"] == NEW["feed_url"]
    cleared = admin_client.patch("/api/v1/admin/sources/phoronix", json={"icon_url": ""}).json()
    assert cleared["icon_url"] is None


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"feed_url": "http://www.phoronix.com/rss.php"}, 422),
        ({"feed_url": "https://169.254.169.254/latest"}, 422),
        ({"feed_url": "https://lobsters.example/rss"}, 422),
        ({"website_url": "javascript:alert(1)"}, 422),
        ({"website_url": "https://192.168.1.1/"}, 422),
        ({"icon_url": "https://0x7f.0.0.1/i.png"}, 422),
        ({"slug": "Not A Slug"}, 422),
        ({"slug": "lobsters"}, 409),
        ({"topics": ["nonsense"]}, 422),
        ({"refresh_minutes": 0}, 422),
        ({"enabeld": True}, 422),
    ],
)
def test_add_refuses(
    admin_client: TestClient,
    catalogue: Catalogue,
    db_session: Session,
    change: dict[str, Any],
    status: int,
) -> None:
    before = db_session.scalar(select(func.count()).select_from(Source))
    response = admin_client.post("/api/v1/admin/sources", json={**NEW, **change})
    assert response.status_code == status, response.text
    assert db_session.scalar(select(func.count()).select_from(Source)) == before


def test_a_feed_url_belongs_to_one_source(admin_client: TestClient, catalogue: Catalogue) -> None:
    assert admin_client.post("/api/v1/admin/sources", json=NEW).status_code == 201
    second = {**NEW, "slug": "other", "feed_url": "https://other.org/feed"}
    twin = admin_client.post("/api/v1/admin/sources", json={**NEW, "slug": "twin"})
    assert twin.status_code == 409
    assert "'phoronix'" in twin.json()["detail"]
    assert admin_client.post("/api/v1/admin/sources", json=second).status_code == 201
    path = "/api/v1/admin/sources/other"
    assert admin_client.patch(path, json={"feed_url": NEW["feed_url"]}).status_code == 409
    # Saving a form that did not touch the URL is not a conflict with itself.
    assert admin_client.patch(path, json={"feed_url": second["feed_url"]}).status_code == 200


def test_a_new_feed_url_drops_the_old_ones_status(
    admin_client: TestClient, catalogue: Catalogue, db_session: Session
) -> None:
    source_id = catalogue.sources["lobsters"]
    db_session.add(SourceStatus(source_id=source_id, consecutive_failures=5))
    db_session.commit()
    path = "/api/v1/admin/sources/lobsters"

    assert admin_client.patch(path, json={"name": "L"}).json()["consecutive_failures"] == 5
    changed = admin_client.patch(path, json={"feed_url": "https://lobste.rs/rss"}).json()
    assert changed["consecutive_failures"] == 0


def test_remove_takes_items_and_bookmarks_and_nobody_elses(
    admin_client: TestClient, catalogue: Catalogue, db_session: Session, test_user: User
) -> None:
    db_session.add_all(
        Bookmark(user_id=test_user.id, feed_item_id=catalogue.items[key])
        for key in ("lobsters", "bbc-a")
    )
    db_session.commit()

    assert admin_client.delete("/api/v1/admin/sources/lobsters").status_code == 204
    assert list(db_session.scalars(select(Bookmark.feed_item_id))) == [catalogue.items["bbc-a"]]
    remaining = set(db_session.scalars(select(FeedItem.source_id)))
    assert catalogue.sources["lobsters"] not in remaining
    assert catalogue.sources["bbc-news"] in remaining
    assert admin_client.delete("/api/v1/admin/sources/lobsters").status_code == 404
    assert admin_client.patch("/api/v1/admin/sources/lobsters", json={}).status_code == 404


# --- OPML ---------------------------------------------------------------


def test_export_is_a_download(admin_client: TestClient, catalogue: Catalogue) -> None:
    response = admin_client.get("/api/v1/admin/opml")
    assert response.headers["content-type"] == "application/xml"
    assert response.headers["content-disposition"] == 'attachment; filename="sre-tab-feeds.opml"'
    assert {feed.slug for feed in opml.parse_opml(response.content)} == set(catalogue.sources)


def test_a_dry_run_reports_and_writes_nothing(
    admin_client: TestClient, catalogue: Catalogue, db_session: Session
) -> None:
    body = _opml('<outline text="LWN" xmlUrl="https://lwn.net/headlines/newrss"/>')
    lwn = select(Source).where(Source.slug == "lwn")

    preview = admin_client.post("/api/v1/admin/opml?dry_run=true", content=body).json()
    assert preview["dry_run"] is True
    assert db_session.scalar(lwn) is None

    done = admin_client.post("/api/v1/admin/opml", content=body).json()
    assert done == {**preview, "dry_run": False}
    assert db_session.scalar(lwn) is not None


def test_import_refuses_an_oversized_or_unusable_file(admin_client: TestClient) -> None:
    big = b" " * (opml.MAX_OPML_BYTES + 1)
    assert admin_client.post("/api/v1/admin/opml", content=big).status_code == 413
    assert admin_client.post("/api/v1/admin/opml", content=b"").status_code == 422
    assert admin_client.post("/api/v1/admin/opml", content=b"<rss/>").status_code == 422
