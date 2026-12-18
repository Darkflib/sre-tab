"""The digest's count and its subscription writes, on the engine they
run on in production: PostgreSQL returns aware timestamps where SQLite
returns naive ones, and the watermark comparison is where that bites."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from app.db.models import FeedItem, Source, User, UserPushState
from app.services import feed, push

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
