"""The v1 seed catalogue, from PLAN-v1.md.

Data, not behaviour: :mod:`app.cli.operations` writes it. Two things here
are load-bearing rather than cosmetic.

**The slugs.** ``app.services.preferences.DEFAULT_SOURCE_SLUGS`` is
``("hacker-news", "lobsters", "dev-to", "lwn")`` and is intersected with
what the instance actually holds. Rename one of those four here and every
new user lands on an empty default selection with no error anywhere —
which is why ``tests/test_catalogue.py`` asserts the two agree.

**Medium is a template, not a source.** Each tag becomes its own ordinary
``sources`` row at configuration time, via ``add-medium-tag``. A
runtime-templated URL would put an untrusted path component back in the
fetch path, and acceptance criterion 5 ("invalid/unsafe fetch targets are
rejected before any network request") rests on every fetchable URL being
one an operator explicitly configured.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.ingest.kev import CATALOGUE_PAGE_URL, CISA_KEV_FEED_URL
from app.services.source_admin import SLUG_PATTERN
from app.services.source_admin import slug_problem as slug_problem

#: Widened past developer news because the catalogue is: BBC and the
#: Guardian are in it, so the taxonomy needs general-news topics too.
#:
#: The second group exists because ``app.ingest.topicrules`` can now read
#: a publisher's own section out of an item's URL, and a section it cannot
#: map onto a slug here is a section it has to discard. They are not
#: speculative: each one was chosen against a measured fetch of the two
#: general-news sources, where 128 of the Guardian's 137 items sat under a
#: section the first group had no word for and therefore carried
#: ``uk-news`` alone.
#:
#: Adding to this tuple is cheap and removing from it is not — a slug that
#: has been selected by a user or muted by one has rows pointing at it —
#: so the bar for a new entry is a section that actually appears, not a
#: section that could.
TOPICS: tuple[tuple[str, str], ...] = (
    ("webdev", "Web development"),
    ("python", "Python"),
    ("devops", "DevOps"),
    ("security", "Security"),
    ("open-source", "Open source"),
    ("ai-ml", "AI and machine learning"),
    ("hardware", "Hardware"),
    ("tech-industry", "Tech industry"),
    ("science", "Science"),
    ("uk-news", "UK news"),
    ("world-news", "World news"),
    ("sport", "Sport"),
    ("culture", "Culture"),
    ("lifestyle", "Life and style"),
    ("business", "Business and money"),
    ("politics", "Politics"),
    ("society", "Society"),
    ("environment", "Environment"),
    ("opinion", "Opinion"),
)


@dataclass(frozen=True)
class SeedSource:
    slug: str
    name: str
    feed_url: str
    website_url: str
    refresh_minutes: int
    topics: tuple[str, ...] = field(default_factory=tuple)


SOURCES: tuple[SeedSource, ...] = (
    SeedSource(
        slug="hacker-news",
        name="Hacker News",
        feed_url="https://news.ycombinator.com/rss",
        website_url="https://news.ycombinator.com/",
        refresh_minutes=15,
        topics=("tech-industry",),
    ),
    SeedSource(
        slug="lobsters",
        name="Lobsters",
        feed_url="https://lobste.rs/rss",
        website_url="https://lobste.rs/",
        refresh_minutes=30,
        topics=("open-source", "tech-industry"),
    ),
    SeedSource(
        slug="dev-to",
        name="Dev.to",
        feed_url="https://dev.to/feed",
        website_url="https://dev.to/",
        refresh_minutes=30,
        topics=("webdev",),
    ),
    SeedSource(
        slug="lwn",
        name="LWN",
        feed_url="https://lwn.net/headlines/newrss",
        website_url="https://lwn.net/",
        refresh_minutes=60,
        topics=("open-source", "security"),
    ),
    SeedSource(
        slug="ars-technica",
        name="Ars Technica",
        feed_url="https://feeds.arstechnica.com/arstechnica/index/",
        website_url="https://arstechnica.com/",
        refresh_minutes=30,
        topics=("tech-industry", "science"),
    ),
    SeedSource(
        slug="bbc-news",
        name="BBC News",
        feed_url="https://feeds.bbci.co.uk/news/rss.xml",
        website_url="https://www.bbc.co.uk/news",
        refresh_minutes=15,
        topics=("uk-news", "world-news"),
    ),
    SeedSource(
        slug="guardian-uk",
        name="Guardian UK",
        feed_url="https://www.theguardian.com/uk/rss",
        website_url="https://www.theguardian.com/uk",
        refresh_minutes=30,
        topics=("uk-news",),
    ),
    # Not from the plan, and not RSS: the one source with an adapter of
    # its own (app.ingest.kev). The URL is imported rather than restated
    # because the refresh path routes on an exact match against it, so a
    # copy that drifted would send the catalogue to the RSS parser.
    SeedSource(
        slug="cisa-kev",
        name="CISA Known Exploited Vulnerabilities",
        feed_url=CISA_KEV_FEED_URL,
        website_url=CATALOGUE_PAGE_URL,
        refresh_minutes=60,
        topics=("security",),
    ),
)

MEDIUM_REFRESH_MINUTES = 60


class InvalidMediumTag(ValueError):
    """Raised for a tag that would not make a safe, stable slug."""


def medium_source(tag: str, *, topics: tuple[str, ...] = ()) -> SeedSource:
    """Expand the Medium template into an ordinary source row.

    The tag is checked against the slug pattern first. That check is the
    whole point of doing the expansion at configuration time: what ends up
    in ``sources.feed_url`` is a fixed string an operator chose, not a
    value assembled while a fetch is in flight.

    The composed ``medium-<tag>`` slug is checked as well as the tag. The
    prefix costs seven characters, so a tag that is itself within the
    column's limit could still produce a slug that is not — accepted by
    SQLite in development and refused by PostgreSQL in production.
    """
    normalised = tag.strip().lower()
    if not normalised or not SLUG_PATTERN.match(normalised):
        raise InvalidMediumTag(
            f"{tag!r} is not a valid Medium tag: lower-case letters, digits, "
            "and single hyphens only"
        )

    slug = f"medium-{normalised}"
    problem = slug_problem(slug)
    if problem is not None:
        raise InvalidMediumTag(f"{tag!r} makes an unusable slug {slug!r}: it {problem}")

    return SeedSource(
        slug=slug,
        name=f"Medium — {normalised}",
        feed_url=f"https://medium.com/feed/tag/{normalised}",
        website_url=f"https://medium.com/tag/{normalised}",
        refresh_minutes=MEDIUM_REFRESH_MINUTES,
        topics=topics,
    )
