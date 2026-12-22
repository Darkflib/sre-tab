"""Writes to the source catalogue, shared by the operator CLI and the admin API.

One implementation behind both surfaces, because the checks are the
interesting part: a URL the CLI refuses must not be one the web accepts.
Feed URLs are validated here rather than at the call site.
:meth:`UrlGuard.check_static` is the whole SSRF guard minus DNS, so a URL
that would be refused at fetch time is refused when it is configured —
where someone can read the reason and fix it, rather than discovering it
as a failing source hours later.

Nothing here commits; the caller owns the transaction (AGENTS.md).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from app.api.v1.schemas.admin import AdminSourceOut, AdminSourcesResponse
from app.api.v1.schemas.sources import TopicOut
from app.db.models import Bookmark, FeedItem, Source, SourceStatus, SourceTopic, Topic
from app.ingest.normalise import safe_optional_url
from app.ingest.urlguard import UrlGuard, assert_supported_endpoint

_GUARD = UrlGuard()

#: The shape every source and topic slug must have: lower-case
#: alphanumerics joined by single interior hyphens.
#:
#: A slug is not an inert label. It is written into the browser's query
#: string, joined into the client's paged-resource cache key, and matched
#: against ``Source.slug``/``Topic.slug`` in the feed query — three
#: consumers that each assume something different about its shape. A slug
#: containing the client's separators is split in two on the way through
#: the URL, so the operator gets a source the feed cannot filter to and no
#: error anywhere. Enforcing the shape at the point the operator chooses
#: it is the same trade ``validate_feed_url`` makes: fail where the
#: mistake was made, not three components downstream.
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

#: ``sources.slug`` and ``topics.slug`` are ``String(64)``. PostgreSQL
#: rejects a longer value and SQLite accepts it, so an unchecked slug is
#: also a dialect divergence that only shows up in production.
SLUG_MAX_LENGTH = 64

NAME_MAX_LENGTH = 255

DEFAULT_REFRESH_MINUTES = 30
#: Thirty days. Not a policy on how slow a source may be; it keeps the
#: number inside PostgreSQL's integer and ``timedelta``'s range.
MAX_REFRESH_MINUTES = 43_200

_CONTROL_OR_SPACE = re.compile(r"[\x00-\x20\x7f-\x9f]+")


class OperatorError(Exception):
    """A problem the operator can fix; the CLI prints it without a
    traceback and the API answers 422 with it."""


class UnknownSource(OperatorError):
    """No source has that slug."""


class SourceConflict(OperatorError):
    """The slug or the feed URL already belongs to a source."""


def slug_problem(value: str) -> str | None:
    """Why ``value`` is not a usable slug, or ``None`` if it is."""
    if not value:
        return "must not be empty"
    if len(value) > SLUG_MAX_LENGTH:
        return f"must be at most {SLUG_MAX_LENGTH} characters, got {len(value)}"
    if not SLUG_PATTERN.fullmatch(value):
        return "must be lower-case letters and digits, joined by single hyphens"
    return None


def require_slug(slug: str, kind: str) -> None:
    """Refuse a slug the rest of the system cannot round-trip.

    Same reasoning as the feed-URL check, one field along: the operator is
    the one who can fix it, and they can only fix it while they are still
    looking at what they typed. Deferred, the symptom is a source that
    lists correctly and filters to nothing.
    """
    problem = slug_problem(slug)
    if problem is not None:
        raise OperatorError(f"{kind} slug {slug!r} is not usable: it {problem}")


# --- validation ---------------------------------------------------------


def validate_feed_url(raw_url: str) -> str:
    """Config-time URL validation. Returns the normalised URL to store.

    No DNS, so this is safe to run against a URL nobody has approved yet
    and cheap enough to run on every write. The endpoint check is called
    explicitly as well as through ``check_static``: GraphQL and sitemap
    endpoints are the v2 deferral an operator is most likely to trip
    over, and naming it here is what makes the refusal legible.

    ``check_static`` is applied to its own output, which is not
    belt-and-braces. It normalises the host — trailing dot stripped, case
    folded — and a host can *become* an obfuscated IP literal only once
    that has happened: ``https://0x7f.0.0.1./rss`` is an ordinary-looking
    name on the first pass and ``0x7f.0.0.1`` on the second, which is
    127.0.0.1. Fetch time catches these anyway, because ``validate``
    re-judges the normalised host as a literal before resolving — but
    catching it hours earlier, when the source is configured, is the
    entire point of this function, and demanding that validation be a
    fixpoint is what makes that true for the whole family rather than one
    URL at a time.
    """
    try:
        url = _GUARD.check_static(raw_url)
        url = _GUARD.check_static(str(url))
        assert_supported_endpoint(url)
    except Exception as exc:
        raise OperatorError(f"refused feed URL: {exc}") from exc
    return str(url)


def validate_link(raw_url: str, what: str) -> str:
    """A website or icon URL: never fetched here, but handed to browsers.

    The rule feed-supplied links already answer to. It matters more now
    that the value can come out of somebody else's OPML file: without it a
    ``javascript:`` URL, or one naming a host on the reader's own network,
    would be stored and served to every reader.
    """
    url = safe_optional_url(raw_url)
    if url is None:
        raise OperatorError(
            f"refused {what}: it must be an http(s) URL on a public host name, "
            f"without credentials, got {raw_url[:200]!r}"
        )
    return url


def clean_name(raw: str) -> str:
    """Collapse whitespace and control characters; may return ``""``."""
    return _CONTROL_OR_SPACE.sub(" ", raw).strip()


def _validate_name(raw: str) -> str:
    name = clean_name(raw)
    if not name:
        raise OperatorError("name must not be empty")
    if len(name) > NAME_MAX_LENGTH:
        raise OperatorError(f"name must be at most {NAME_MAX_LENGTH} characters")
    return name


def _validate_refresh_minutes(minutes: int) -> int:
    if minutes < 1:
        raise OperatorError("refresh interval must be at least one minute")
    if minutes > MAX_REFRESH_MINUTES:
        raise OperatorError(f"refresh interval must be at most {MAX_REFRESH_MINUTES} minutes")
    return minutes


def _refuse_duplicate_feed(db: Session, feed_url: str, *, source_id: int | None = None) -> None:
    """Refuse a second source on one feed.

    ``feed_items.canonical_url`` is unique across all sources, so whichever
    fetched first would own every item and the other would stay empty with
    nothing reported wrong.
    """
    for existing_id, slug in db.execute(
        select(Source.id, Source.slug).where(Source.feed_url == feed_url)
    ).tuples():
        if existing_id != source_id:
            raise SourceConflict(f"{feed_url} is already configured as source {slug!r}")


# --- writes -------------------------------------------------------------


def get_source(db: Session, slug: str) -> Source:
    source = db.scalar(select(Source).where(Source.slug == slug))
    if source is None:
        raise UnknownSource(f"no source {slug!r}")
    return source


def add_source(
    db: Session,
    *,
    slug: str,
    name: str,
    feed_url: str,
    website_url: str,
    refresh_minutes: int,
    topics: Sequence[str] = (),
    icon_url: str | None = None,
    enabled: bool = True,
) -> Source:
    require_slug(slug, "source")
    if db.scalar(select(Source.id).where(Source.slug == slug)) is not None:
        raise SourceConflict(f"source {slug!r} already exists")

    source = Source(
        slug=slug,
        name=_validate_name(name),
        feed_url=validate_feed_url(feed_url),
        website_url=validate_link(website_url, "website URL"),
        refresh_minutes=_validate_refresh_minutes(refresh_minutes),
        icon_url=validate_link(icon_url, "icon URL") if icon_url else None,
        enabled=enabled,
    )
    _refuse_duplicate_feed(db, source.feed_url)
    db.add(source)
    db.flush()
    link_topics(db, source, topics)
    return source


@dataclass(frozen=True)
class SourceChanges:
    """An edit. ``None`` leaves a field alone; an empty ``icon_url``
    clears it, since that is the one column that may be empty."""

    name: str | None = None
    feed_url: str | None = None
    website_url: str | None = None
    icon_url: str | None = None
    refresh_minutes: int | None = None
    enabled: bool | None = None
    topics: Sequence[str] | None = None


def update_source(db: Session, slug: str, changes: SourceChanges) -> Source:
    """Edit a source in place. The slug is not editable: every saved
    selection and every bookmarked feed URL names it."""
    source = get_source(db, slug)
    if changes.name is not None:
        source.name = _validate_name(changes.name)
    if changes.website_url is not None:
        source.website_url = validate_link(changes.website_url, "website URL")
    if changes.icon_url is not None:
        source.icon_url = (
            validate_link(changes.icon_url, "icon URL") if changes.icon_url.strip() else None
        )
    if changes.refresh_minutes is not None:
        source.refresh_minutes = _validate_refresh_minutes(changes.refresh_minutes)
    if changes.enabled is not None:
        source.enabled = changes.enabled
    if changes.feed_url is not None:
        feed_url = validate_feed_url(changes.feed_url)
        if feed_url != source.feed_url:
            _refuse_duplicate_feed(db, feed_url, source_id=source.id)
            source.feed_url = feed_url
            # The old feed's errors, back-off, and artwork describe a URL
            # this source no longer has. Without a row it is due at once.
            db.execute(delete(SourceStatus).where(SourceStatus.source_id == source.id))
    if changes.topics is not None:
        db.execute(delete(SourceTopic).where(SourceTopic.source_id == source.id))
        link_topics(db, source, changes.topics)
    db.flush()
    return source


def set_source_enabled(db: Session, slug: str, *, enabled: bool) -> Source:
    return update_source(db, slug, SourceChanges(enabled=enabled))


def set_source_topics(db: Session, slug: str, topics: Sequence[str]) -> Source:
    return update_source(db, slug, SourceChanges(topics=topics))


@dataclass(frozen=True)
class RemovalImpact:
    """What deleting a source takes with it."""

    items: int
    bookmarks: int


def removal_impact(db: Session, slug: str) -> RemovalImpact:
    source = get_source(db, slug)
    items = db.scalar(
        select(func.count()).select_from(FeedItem).where(FeedItem.source_id == source.id)
    )
    bookmarks = db.scalar(
        select(func.count())
        .select_from(Bookmark)
        .join(FeedItem, FeedItem.id == Bookmark.feed_item_id)
        .where(FeedItem.source_id == source.id)
    )
    return RemovalImpact(items=items or 0, bookmarks=bookmarks or 0)


def remove_source(db: Session, slug: str) -> None:
    """Delete a source and, by cascade, its items and readers' bookmarks
    of them. Disabling is the reversible alternative."""
    source = get_source(db, slug)
    db.execute(delete(Source).where(Source.id == source.id))
    db.expunge(source)


def link_topics(db: Session, source: Source, topics: Sequence[str]) -> int:
    """Attach topic slugs to a source. Returns the number of new links.

    Every item ingested from this source inherits these topics, so an
    unlinked source produces items with no topics — invisible under an
    explicit ``?topics=`` filter, which is literal by design.
    """
    if not topics:
        return 0

    known = dict(
        db.execute(select(Topic.slug, Topic.id).where(Topic.slug.in_(topics))).tuples().all()
    )
    unknown = sorted(set(topics) - known.keys())
    if unknown:
        raise OperatorError(f"unknown topic slugs: {', '.join(unknown)}")

    existing = set(
        db.scalars(select(SourceTopic.topic_id).where(SourceTopic.source_id == source.id))
    )
    added = 0
    for slug in dict.fromkeys(topics):
        topic_id = known[slug]
        if topic_id not in existing:
            db.add(SourceTopic(source_id=source.id, topic_id=topic_id))
            added += 1
    db.flush()
    return added


# --- the admin view -----------------------------------------------------


def list_for_admin(db: Session) -> AdminSourcesResponse:
    """Every source, disabled ones included, with its refresh status and
    what removing it would delete."""
    sources = db.scalars(
        select(Source)
        .options(selectinload(Source.topics), selectinload(Source.status))
        .order_by(Source.name, Source.slug)
        # A row edited earlier in this session would otherwise keep the
        # relationships it was first loaded with.
        .execution_options(populate_existing=True)
    ).all()
    items = dict(
        db.execute(select(FeedItem.source_id, func.count()).group_by(FeedItem.source_id))
        .tuples()
        .all()
    )
    bookmarks = dict(
        db.execute(
            select(FeedItem.source_id, func.count())
            .join(Bookmark, Bookmark.feed_item_id == FeedItem.id)
            .group_by(FeedItem.source_id)
        )
        .tuples()
        .all()
    )
    topics = db.scalars(select(Topic).order_by(Topic.name, Topic.slug)).all()
    return AdminSourcesResponse(
        sources=[
            AdminSourceOut(
                slug=source.slug,
                name=source.name,
                feed_url=source.feed_url,
                website_url=source.website_url,
                icon_url=source.icon_url,
                refresh_minutes=source.refresh_minutes,
                enabled=source.enabled,
                topics=sorted(topic.slug for topic in source.topics),
                last_fetched_at=source.status.last_fetched_at if source.status else None,
                last_success_at=source.status.last_success_at if source.status else None,
                last_error=(
                    f"{source.status.last_error_class}: {source.status.last_error_detail}"
                    if source.status and source.status.last_error_class
                    else None
                ),
                consecutive_failures=source.status.consecutive_failures if source.status else 0,
                item_count=items.get(source.id, 0),
                bookmark_count=bookmarks.get(source.id, 0),
            )
            for source in sources
        ],
        topics=[TopicOut.model_validate(topic) for topic in topics],
    )
