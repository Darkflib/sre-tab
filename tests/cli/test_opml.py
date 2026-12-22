"""OPML in and out, and the CLI commands around it."""

from __future__ import annotations

import io
import pathlib
import sys
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cli import main
from app.cli import operations as ops
from app.db.engine import create_db_engine
from app.db.models import Source, User
from app.db.session import build_session_factory
from app.services import opml
from tests.cli.test_operations import _migrated


@pytest.fixture
def seeded(db_session: Session) -> Session:
    ops.seed_catalogue(db_session)
    db_session.commit()
    return db_session


def _doc(body: str) -> bytes:
    return f'<?xml version="1.0"?><opml version="2.0"><body>{body}</body></opml>'.encode()


def _count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Source)) or 0


# --- round trip ---------------------------------------------------------


def test_an_export_restores_the_catalogue_it_came_from(seeded: Session) -> None:
    ops.set_source_enabled(seeded, "bbc-news", enabled=False)
    ops.update_source(
        seeded,
        "lwn",
        ops.SourceChanges(name='LWN & "friends" <é>', icon_url="https://lwn.net/i.png"),
    )
    before = ops.list_sources(seeded)
    document = opml.export_opml(seeded)

    for view in before:
        ops.remove_source(seeded, view.slug)
    assert _count(seeded) == 0
    report = opml.import_opml(seeded, document)

    assert not report.refused and not report.skipped and not report.unmatched_labels
    assert ops.list_sources(seeded) == before
    lwn = seeded.scalar(select(Source).where(Source.slug == "lwn"))
    assert lwn is not None
    assert (lwn.icon_url, lwn.website_url) == ("https://lwn.net/i.png", "https://lwn.net/")


def test_importing_twice_changes_nothing(seeded: Session) -> None:
    before = ops.list_sources(seeded)
    report = opml.import_opml(seeded, opml.export_opml(seeded))
    assert report.added == []
    assert len(report.skipped) == len(before)
    assert ops.list_sources(seeded) == before


def test_export_survives_a_name_xml_cannot_carry(seeded: Session) -> None:
    source = seeded.scalar(select(Source).where(Source.slug == "lwn"))
    assert source is not None
    source.name = "L\x00W\x0bN"
    seeded.flush()
    names = {feed.slug: feed.name for feed in opml.parse_opml(opml.export_opml(seeded))}
    assert names["lwn"] == "L W N"


def test_export_is_dated_and_versioned(seeded: Session) -> None:
    text = opml.export_opml(seeded, now=datetime(2026, 12, 22, 9, 0, tzinfo=UTC)).decode()
    assert '<opml version="2.0"' in text or 'version="2.0"' in text
    assert "<dateCreated>Tue, 22 Dec 2026 09:00:00 GMT</dateCreated>" in text


# --- another reader's file ----------------------------------------------


def test_folders_and_categories_become_topics(seeded: Session) -> None:
    report = opml.import_opml(
        seeded,
        _doc(
            '<outline text="Open Source">'
            '  <outline text="Misc"><outline type="rss" title="Kernel Notes" text="x"'
            '    xmlurl="https://kernel.org/feeds/all.atom.xml" htmlUrl="https://kernel.org/"/>'
            "  </outline>"
            "</outline>"
            '<outline text="Real Python" xmlUrl="https://realpython.com/atom.xml"'
            '  category="/Languages/Python,AI and machine learning"/>'
        ),
    )
    assert [(e.slug, e.topics) for e in report.added] == [
        ("kernel-notes", ("open-source",)),
        ("real-python", ("python", "ai-ml")),
    ]
    assert report.unmatched_labels == ["Misc"]


def test_one_bad_feed_does_not_cost_the_others(seeded: Session) -> None:
    report = opml.import_opml(
        seeded,
        _doc(
            '<outline text="Plain" xmlUrl="http://example.org/feed"/>'
            '<outline text="Metadata" xmlUrl="https://169.254.169.254/latest"/>'
            '<outline text="Script" xmlUrl="javascript:alert(1)"/>'
            '<outline text="Good" xmlUrl="https://good.org/feed" htmlUrl="javascript:alert(1)"/>'
            '<outline text="Good again" xmlUrl="https://good.org/feed"/>'
        ),
    )
    assert [r.name for r in report.refused] == ["Plain", "Metadata", "Script"]
    assert "not https" in report.refused[0].reason
    assert [e.slug for e in report.added] == ["good"]
    assert [e.slug for e in report.skipped] == ["good"]
    good = seeded.scalar(select(Source).where(Source.slug == "good"))
    assert good is not None
    assert good.website_url == "https://good.org/"


def test_slugs_are_made_usable_and_unique(seeded: Session) -> None:
    long = "a" * 80
    report = opml.import_opml(
        seeded,
        _doc(
            '<outline text="LWN" xmlUrl="https://a.org/1"/>'
            '<outline text="Lwn!" xmlUrl="https://a.org/2"/>'
            '<outline text="Café Déjà" xmlUrl="https://a.org/3"/>'
            '<outline text="新聞" xmlUrl="https://news.a.org/4"/>'
            f'<outline text="{long}" xmlUrl="https://a.org/5"/>'
            f'<outline text="{long}" xmlUrl="https://a.org/6"/>'
        ),
    )
    slugs = [entry.slug for entry in report.added]
    assert slugs == ["lwn-2", "lwn-3", "cafe-deja", "news-a-org", "a" * 64, "a" * 62 + "-2"]
    assert ops.nonconforming_slugs(seeded) == []


@pytest.mark.parametrize("minutes", ["0", "-5", "soon", "99999999999999"])
def test_an_unusable_interval_falls_back(seeded: Session, minutes: str) -> None:
    opml.import_opml(
        seeded,
        _doc(
            f'<outline text="Odd" xmlUrl="https://odd.org/feed" xmlns:s="{opml.NAMESPACE}"'
            f' s:refreshMinutes="{minutes}"/>'
        ),
    )
    source = seeded.scalar(select(Source).where(Source.slug == "odd"))
    assert source is not None
    assert source.refresh_minutes == 30


def test_the_files_own_encoding_is_honoured(seeded: Session) -> None:
    text = '<?xml version="1.0" encoding="ISO-8859-1"?><opml><body>'
    text += '<outline text="Café" xmlUrl="https://cafe.org/feed"/></body></opml>'
    assert opml.import_opml(seeded, text.encode("latin-1")).added[0].name == "Café"


# --- hostile and broken files -------------------------------------------


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "empty document"),
        (b"not xml", "not well-formed"),
        (b"<rss><channel/></rss>", "not an OPML file"),
        (_doc('<outline text="just a folder"/>'), "lists no feeds"),
        (
            b'<!DOCTYPE opml [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
            b'<opml><body><outline text="&x;" xmlUrl="https://a.org/"/></body></opml>',
            "hostile XML",
        ),
        (b" " * (opml.MAX_OPML_BYTES + 1), "larger than"),
        (
            _doc(
                "".join(
                    f'<outline text="f" xmlUrl="https://a.org/{n}"/>'
                    for n in range(opml.MAX_OPML_FEEDS + 1)
                )
            ),
            "more than 500 feeds",
        ),
    ],
)
def test_an_unusable_file_is_refused_whole(seeded: Session, content: bytes, message: str) -> None:
    before = _count(seeded)
    with pytest.raises(ops.OperatorError, match=message):
        opml.import_opml(seeded, content)
    assert _count(seeded) == before


def test_deep_nesting_is_not_recursion() -> None:
    depth = 20_000
    body = "<outline>" * depth + '<outline xmlUrl="https://a.org/"/>' + "</outline>" * depth
    assert len(opml.parse_opml(_doc(body))) == 1


# --- the commands -------------------------------------------------------


@pytest.fixture
def url(tmp_path: pathlib.Path) -> str:
    return _migrated(tmp_path / "cli.db")


def _run(url: str, *argv: str) -> int:
    return main(["--database-url", url, *argv])


def test_cli_export_import_round_trip(
    url: str, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "feeds.opml"
    _run(url, "seed")
    assert _run(url, "sources", "export", str(path)) == 0
    assert _run(url, "sources", "remove", "lwn", "--yes") == 0
    capsys.readouterr()

    assert _run(url, "sources", "import", str(path), "--dry-run") == 0
    assert "would add 1 source\n  lwn -> " in capsys.readouterr().out
    assert _run(url, "sources", "import", str(path)) == 0
    assert "added 1 source\n  lwn -> " in capsys.readouterr().out  # the dry run wrote nothing
    assert _run(url, "sources", "import", str(path)) == 0
    assert "added 0 sources" in capsys.readouterr().out


def test_cli_import_from_stdin_exits_1_when_a_feed_is_refused(
    url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _doc(
        '<outline text="Old" xmlUrl="http://old.org/feed"/>'
        '<outline text="New" xmlUrl="https://new.org/feed"/>'
    )
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(document)))
    assert _run(url, "sources", "import", "-") == 1
    captured = capsys.readouterr()
    assert "new -> https://new.org/feed [no topics]" in captured.out
    assert "Old: refused feed URL" in captured.err


def test_cli_export_to_stdout_is_only_the_document(
    url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _run(url, "seed")
    capsys.readouterr()
    assert _run(url, "sources", "export") == 0
    assert len(opml.parse_opml(capsys.readouterr().out.encode())) == 8


def test_cli_import_names_a_file_it_cannot_read(
    url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(url, "sources", "import", "/nonexistent.opml") == 2
    assert "cannot read /nonexistent.opml" in capsys.readouterr().err


def test_cli_remove_asks_first(url: str, capsys: pytest.CaptureFixture[str]) -> None:
    _run(url, "seed")
    assert _run(url, "sources", "remove", "lwn") == 2
    assert "0 items and 0 bookmarks" in capsys.readouterr().err
    _run(url, "sources", "list")
    assert "lwn" in capsys.readouterr().out


def test_cli_edit(url: str, capsys: pytest.CaptureFixture[str]) -> None:
    _run(url, "seed")
    assert _run(url, "sources", "edit", "lwn") == 2
    assert _run(url, "sources", "edit", "lwn", "--name", "Weekly", "--topics", "") == 0
    capsys.readouterr()
    _run(url, "sources", "list")
    row = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("lwn"))
    assert "Weekly" in row and "—" in row and "https://lwn.net/headlines/newrss" in row


def test_cli_grants_and_revokes_admin(url: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(url, "users", "grant-admin", "42") == 2
    assert "sign in once first" in capsys.readouterr().err

    engine = create_db_engine(url)
    with build_session_factory(engine)() as session:
        session.add(User(github_id=42, github_login="octocat"))
        session.commit()

        def is_admin() -> bool | None:
            session.rollback()
            return session.scalar(select(User.is_admin).where(User.github_id == 42))

        assert _run(url, "users", "grant-admin", "42") == 0
        assert is_admin() is True
        assert _run(url, "users", "list") == 0
        assert "octocat  yes" in capsys.readouterr().out
        assert _run(url, "users", "revoke-admin", "42") == 0
        assert is_admin() is False
    engine.dispose()
