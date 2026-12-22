"""The source catalogue as OPML 2.0, both directions.

**Export** writes one flat ``<outline type="rss">`` per source. Topics go
in OPML's own ``category`` attribute rather than in folders, because a
source can have several and an outline sits in one place. What OPML has
no word for — the slug, the refresh interval, whether it is enabled —
goes in namespaced attributes, which the specification allows and other
readers ignore, so an export imported here comes back as it was.

**Import** treats the file as hostile. It passes the gate feeds do
(``assert_safe_document``: no DTD, no entities, bounded nodes) before a
tree is built, and every feed goes through
:func:`app.services.source_admin.add_source`, so it can configure nothing
that ``sources add`` would refuse. It only ever adds: a feed already here
is reported and left alone, as ``sre-tab seed`` leaves an operator's edits
alone. One bad entry refuses itself, not the file.

Nothing here commits. A dry run is an import the caller does not commit,
which is what makes the preview exactly what the import would do.
"""

from __future__ import annotations

import re
import unicodedata

# Used to build the export only; everything parsed goes through defusedxml.
import xml.etree.ElementTree as ET  # nosec B405
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Any

import defusedxml.ElementTree as DefusedET  # type: ignore[import-untyped]
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Source, Topic
from app.ingest.errors import IngestError
from app.ingest.normalise import safe_optional_url
from app.ingest.parse import assert_safe_document
from app.services.source_admin import (
    DEFAULT_REFRESH_MINUTES,
    MAX_REFRESH_MINUTES,
    NAME_MAX_LENGTH,
    SLUG_MAX_LENGTH,
    OperatorError,
    add_source,
    clean_name,
    slug_problem,
    validate_feed_url,
)

NAMESPACE = "https://github.com/Darkflib/sre-tab/ns/opml"
EXPORT_FILENAME = "sre-tab-feeds.opml"

#: A thousand-feed OPML file is a few hundred kilobytes.
MAX_OPML_BYTES = 1024 * 1024
#: Sources refresh one after another in a single loop, so this bounds how
#: much one import can add to every later cycle.
MAX_OPML_FEEDS = 500

_BOM = b"\xef\xbb\xbf"
_NOT_SLUG = re.compile(r"[^a-z0-9]+")

ET.register_namespace("sretab", NAMESPACE)


# --- export -------------------------------------------------------------


def export_opml(db: Session, *, now: datetime | None = None) -> bytes:
    """Every source, disabled ones included, as an OPML document."""
    sources = db.scalars(
        select(Source).options(selectinload(Source.topics)).order_by(Source.name, Source.slug)
    ).all()

    root = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(root, "head")
    ET.SubElement(head, "title").text = "sre-tab feeds"
    ET.SubElement(head, "dateCreated").text = format_datetime(
        (now or datetime.now(UTC)).astimezone(UTC), usegmt=True
    )
    body = ET.SubElement(root, "body")
    for source in sources:
        # Rows written before names were cleaned can hold characters XML
        # cannot carry, and ElementTree would write them out regardless.
        name = clean_name(source.name) or source.slug
        attributes = {
            "type": "rss",
            "text": name,
            "title": name,
            "xmlUrl": source.feed_url,
            "htmlUrl": source.website_url,
        }
        if source.topics:
            attributes["category"] = ",".join(sorted(topic.slug for topic in source.topics))
        attributes[f"{{{NAMESPACE}}}slug"] = source.slug
        attributes[f"{{{NAMESPACE}}}refreshMinutes"] = str(source.refresh_minutes)
        attributes[f"{{{NAMESPACE}}}enabled"] = "true" if source.enabled else "false"
        if source.icon_url:
            attributes[f"{{{NAMESPACE}}}iconUrl"] = source.icon_url
        ET.SubElement(body, "outline", attributes)
    ET.indent(root)
    document: bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return document + b"\n"


# --- parsing ------------------------------------------------------------


@dataclass(frozen=True)
class OpmlFeed:
    """One subscription, as the file states it. Nothing here is validated."""

    name: str
    feed_url: str
    website_url: str | None
    #: Enclosing folder names, then the outline's own categories.
    labels: tuple[str, ...]
    slug: str | None = None
    refresh_minutes: str | None = None
    enabled: bool = True
    icon_url: str | None = None


def parse_opml(content: bytes) -> list[OpmlFeed]:
    if len(content) > MAX_OPML_BYTES:
        raise OperatorError(f"OPML file is larger than {MAX_OPML_BYTES // 1024} KiB")
    try:
        assert_safe_document(content)
        root = DefusedET.fromstring(content.lstrip(_BOM).lstrip(), forbid_dtd=True)
    except IngestError as exc:
        raise OperatorError(f"cannot read OPML: {exc}") from exc

    if _local(root.tag) != "opml":
        raise OperatorError(f"not an OPML file: the document is <{_local(root.tag)[:50]}>")
    feeds: list[OpmlFeed] = []
    for feed in _walk(root):
        if len(feeds) == MAX_OPML_FEEDS:
            raise OperatorError(f"OPML file lists more than {MAX_OPML_FEEDS} feeds; split it")
        feeds.append(feed)
    if not feeds:
        raise OperatorError("OPML file lists no feeds (no outline has an xmlUrl)")
    return feeds


def _local(tag: str) -> str:
    return tag.rpartition("}")[2].lower()


def _walk(root: Any) -> Iterator[OpmlFeed]:
    """Document order, on an explicit stack: nesting depth is the file's
    to choose, so it must not become Python's recursion depth."""
    stack: list[tuple[Any, tuple[str, ...]]] = [(root, ())]
    while stack:
        element, folders = stack.pop()
        if _local(element.tag) == "outline":
            # Case-insensitive: `xmlurl` is common enough in the wild.
            attributes = {
                key.lower(): value for key, value in element.attrib.items() if key[0] != "{"
            }
            name = clean_name(attributes.get("title") or attributes.get("text") or "")
            feed_url = attributes.get("xmlurl", "").strip()
            if feed_url:
                yield _feed(element, attributes, name, feed_url, folders)
            elif name and name not in folders:
                folders = (*folders, name)
        stack.extend((child, folders) for child in reversed(element))


def _feed(
    element: Any, attributes: dict[str, str], name: str, feed_url: str, folders: tuple[str, ...]
) -> OpmlFeed:
    def own(key: str) -> str | None:
        value: str | None = element.get(f"{{{NAMESPACE}}}{key}")
        return value

    categories = (part.strip() for part in attributes.get("category", "").split(","))
    return OpmlFeed(
        name=name,
        feed_url=feed_url,
        website_url=attributes.get("htmlurl"),
        labels=(*folders, *(category for category in categories if category)),
        slug=own("slug"),
        refresh_minutes=own("refreshMinutes"),
        enabled=(own("enabled") or "true").strip().lower() != "false",
        icon_url=own("iconUrl"),
    )


# --- import -------------------------------------------------------------


@dataclass(frozen=True)
class ImportEntry:
    slug: str
    name: str
    feed_url: str
    topics: tuple[str, ...] = ()


@dataclass(frozen=True)
class Refusal:
    name: str
    feed_url: str
    reason: str


@dataclass
class ImportReport:
    added: list[ImportEntry] = field(default_factory=list)
    skipped: list[ImportEntry] = field(default_factory=list)
    refused: list[Refusal] = field(default_factory=list)
    unmatched_labels: list[str] = field(default_factory=list)


def import_opml(db: Session, content: bytes) -> ImportReport:
    """Add every feed in the file that is not already configured."""
    feeds = parse_opml(content)
    report = ImportReport()
    existing = {
        source.feed_url: source
        for source in db.scalars(select(Source).options(selectinload(Source.topics)))
    }
    configured = {
        url: ImportEntry(
            source.slug, source.name, url, tuple(sorted(topic.slug for topic in source.topics))
        )
        for url, source in existing.items()
    }
    taken = {source.slug for source in existing.values()} | set(db.scalars(select(Source.slug)))
    topic_index = _topic_index(db)
    unmatched: set[str] = set()

    for feed in feeds:
        try:
            feed_url = validate_feed_url(feed.feed_url)
        except OperatorError as exc:
            report.refused.append(Refusal(feed.name, feed.feed_url[:200], str(exc)[:500]))
            continue
        if feed_url in configured:
            report.skipped.append(configured[feed_url])
            continue

        host = httpx.URL(feed_url).host
        topics, missed = _match_topics(feed.labels, topic_index)
        name = (feed.name or host)[:NAME_MAX_LENGTH].strip()
        slug = _free_slug(feed.slug, name, host, taken)
        try:
            add_source(
                db,
                slug=slug,
                name=name,
                feed_url=feed_url,
                # Decorative beside the feed itself, so an unusable link
                # falls back rather than costing the subscription.
                website_url=safe_optional_url(feed.website_url) or f"https://{host}/",
                refresh_minutes=_refresh_minutes(feed.refresh_minutes),
                topics=topics,
                icon_url=safe_optional_url(feed.icon_url),
                enabled=feed.enabled,
            )
        except OperatorError as exc:
            report.refused.append(Refusal(feed.name, feed.feed_url[:200], str(exc)[:500]))
            continue
        entry = ImportEntry(slug, name, feed_url, topics)
        report.added.append(entry)
        configured[feed_url] = entry
        taken.add(slug)
        unmatched.update(missed)

    report.unmatched_labels = sorted(unmatched, key=str.casefold)
    return report


def slugify(text: str) -> str:
    """The nearest usable slug, or ``""`` when nothing survives (a title
    in a non-Latin script, say)."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return _NOT_SLUG.sub("-", ascii_text.lower()).strip("-")[:SLUG_MAX_LENGTH].strip("-")


def _free_slug(stated: str | None, name: str, host: str, taken: set[str]) -> str:
    if stated is not None and slug_problem(stated) is None:
        base = stated
    else:
        base = slugify(name) or slugify(host) or "feed"
    slug, number = base, 1
    while slug in taken:
        number += 1
        suffix = f"-{number}"
        slug = base[: SLUG_MAX_LENGTH - len(suffix)].rstrip("-") + suffix
    return slug


def _refresh_minutes(stated: str | None) -> int:
    try:
        minutes = int(stated) if stated is not None else DEFAULT_REFRESH_MINUTES
    except ValueError:
        return DEFAULT_REFRESH_MINUTES
    return minutes if 1 <= minutes <= MAX_REFRESH_MINUTES else DEFAULT_REFRESH_MINUTES


def _topic_index(db: Session) -> dict[str, str]:
    """Topics by slug and by slugified name, so a folder called "Open
    Source" or "AI and machine learning" finds its topic."""
    rows = db.execute(select(Topic.slug, Topic.name).order_by(Topic.slug)).tuples().all()
    index = {slugify(name): slug for slug, name in rows}
    index.update({slug: slug for slug, _ in rows})
    index.pop("", None)
    return index


def _match_topics(
    labels: tuple[str, ...], index: dict[str, str]
) -> tuple[tuple[str, ...], list[str]]:
    """Topics for a feed's labels, and the labels that name none.

    A category may be a path (``/Technology/Python``); any part of it that
    names a topic counts. Topics are never created here: a slug someone
    has selected is not cheap to take back, so adding one stays deliberate.
    """
    topics: dict[str, None] = {}
    missed: list[str] = []
    for label in labels:
        parts = [label, *label.split("/")]
        found = [index[key] for part in parts if (key := slugify(part)) in index]
        if found:
            topics.update(dict.fromkeys(found))
        else:
            missed.append(label[:100])
    return tuple(topics), missed
