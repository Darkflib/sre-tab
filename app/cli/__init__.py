"""Operator CLI: the source and topic catalogue, and scheduled maintenance.

Sources can also be managed on the web by an administrator, which is what
``users grant-admin`` makes somebody. Both go through
:mod:`app.services.source_admin`, so they accept and refuse the same things.

Run it wherever ``DATABASE_URL`` points, which in the deployment means
inside the application container::

    podman exec sre-tab-app sre-tab status
    podman exec sre-tab-app sre-tab sources list

Argparse rather than a CLI framework, deliberately: the dependency set is
Phase 0 property and this needs nothing a stdlib parser cannot do.

Read commands open a session and never write. Write commands open one
session, do the work, and commit once — the transaction boundary belongs
to whoever opened the session (AGENTS.md), and here that is this module.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.auth.sessions import REVOKED_RETENTION_DAYS, prune_sessions
from app.cli import operations as ops
from app.cli.catalogue import InvalidMediumTag
from app.db.engine import create_db_engine
from app.db.session import build_session_factory
from app.services import opml
from app.services import public_snapshot as snapshots
from app.settings import get_settings


@contextmanager
def _session(database_url: str | None) -> Iterator[Session]:
    engine = create_db_engine(database_url or get_settings().database_url)
    try:
        with build_session_factory(engine)() as session:
            yield session
    finally:
        engine.dispose()


def _split_topics(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def _grace_days(value: str) -> int:
    """A retention window, refused if negative.

    A negative window puts the cutoff in the future, which would sweep
    every revoked row including one revoked seconds ago — the opposite of
    what the flag is for, and silent about it.
    """
    days = int(value)
    if days < 0:
        raise argparse.ArgumentTypeError("a retention window cannot be negative")
    return days


def _failure_threshold(value: str) -> int:
    """A consecutive-failure threshold, refused if negative.

    Same shape and the same reasoning as ``_grace_days``: a negative
    threshold is not a stricter one, it is a value the comparison below
    can never fall under, so every source would clear it and the command
    would report clean no matter what was broken. Zero — the default —
    is the meaningful floor and means "any failure at all".
    """
    threshold = int(value)
    if threshold < 0:
        raise argparse.ArgumentTypeError("a failure threshold cannot be negative")
    return threshold


def _per_source(value: str) -> int:
    count = int(value)
    if not 1 <= count <= 100:
        raise argparse.ArgumentTypeError("must be between 1 and 100")
    return count


def _snapshot_name(value: str) -> str:
    try:
        snapshots.snapshot_filename(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return value


def _stamp(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%SZ") if value is not None else "—"


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    widths = [
        max(len(str(headers[index])), *(len(str(row[index])) for row in rows))
        if rows
        else len(str(headers[index]))
        for index in range(len(headers))
    ]
    lines = ["  ".join(str(headers[i]).ljust(widths[i]) for i in range(len(headers))).rstrip()]
    lines.append("  ".join("-" * widths[i] for i in range(len(headers))))
    lines.extend(
        "  ".join(str(row[i]).ljust(widths[i]) for i in range(len(headers))).rstrip()
        for row in rows
    )
    return "\n".join(lines)


# --- commands -----------------------------------------------------------


def _cmd_seed(args: argparse.Namespace) -> int:
    with _session(args.database_url) as session:
        report = ops.seed_catalogue(session)
        session.commit()
    if not report.changed:
        print("catalogue already seeded; nothing to do")
        return 0
    print(f"topics added:      {len(report.topics_added)} {' '.join(report.topics_added)}".rstrip())
    print(
        f"sources added:     {len(report.sources_added)} {' '.join(report.sources_added)}".rstrip()
    )
    print(f"topic links added: {report.topic_links_added}")
    return 0


def _cmd_sources_list(args: argparse.Namespace) -> int:
    with _session(args.database_url) as session:
        views = ops.list_sources(session)
    if not views:
        print("no sources configured; run `sre-tab seed`")
        return 0
    print(
        _table(
            ("SLUG", "NAME", "STATE", "EVERY", "TOPICS", "FEED"),
            [
                (
                    view.slug,
                    view.name,
                    "enabled" if view.enabled else "disabled",
                    f"{view.refresh_minutes}m",
                    ",".join(view.topics) or "—",
                    view.feed_url,
                )
                for view in views
            ],
        )
    )
    return 0


def _cmd_sources_add(args: argparse.Namespace) -> int:
    with _session(args.database_url) as session:
        source = ops.add_source(
            session,
            slug=args.slug,
            name=args.name,
            feed_url=args.feed_url,
            website_url=args.website_url,
            refresh_minutes=args.refresh_minutes,
            topics=_split_topics(args.topics),
            icon_url=args.icon_url,
        )
        session.commit()
        print(f"added source {source.slug} -> {source.feed_url}")
    return 0


def _cmd_sources_add_medium_tag(args: argparse.Namespace) -> int:
    with _session(args.database_url) as session:
        source = ops.add_medium_tag(session, args.tag, topics=_split_topics(args.topics))
        session.commit()
        print(f"added source {source.slug} -> {source.feed_url}")
    return 0


def _cmd_sources_enable(args: argparse.Namespace) -> int:
    return _set_source_enabled(args, enabled=True)


def _cmd_sources_disable(args: argparse.Namespace) -> int:
    return _set_source_enabled(args, enabled=False)


def _set_source_enabled(args: argparse.Namespace, *, enabled: bool) -> int:
    with _session(args.database_url) as session:
        ops.set_source_enabled(session, args.slug, enabled=enabled)
        session.commit()
    print(f"source {args.slug} {'enabled' if enabled else 'disabled'}")
    return 0


def _cmd_sources_edit(args: argparse.Namespace) -> int:
    changes = ops.SourceChanges(
        name=args.name,
        feed_url=args.feed_url,
        website_url=args.website_url,
        icon_url=args.icon_url,
        refresh_minutes=args.refresh_minutes,
        topics=_split_topics(args.topics) if args.topics is not None else None,
    )
    if changes == ops.SourceChanges():
        raise ops.OperatorError("nothing to change; pass at least one option")
    with _session(args.database_url) as session:
        ops.update_source(session, args.slug, changes)
        session.commit()
    print(f"updated source {args.slug}")
    return 0


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _cmd_sources_remove(args: argparse.Namespace) -> int:
    with _session(args.database_url) as session:
        impact = ops.removal_impact(session, args.slug)
        losses = f"{_count(impact.items, 'item')} and {_count(impact.bookmarks, 'bookmark')}"
        if not args.yes:
            raise ops.OperatorError(
                f"removing {args.slug} also deletes {losses}, and cannot be undone. "
                f"Pass --yes to do it, or keep them with `sre-tab sources disable {args.slug}`"
            )
        ops.remove_source(session, args.slug)
        session.commit()
    print(f"removed source {args.slug} with {losses}")
    return 0


def _cmd_sources_export(args: argparse.Namespace) -> int:
    with _session(args.database_url) as session:
        document = opml.export_opml(session)
    if args.file is None:
        sys.stdout.write(document.decode("utf-8"))
        return 0
    try:
        args.file.write_bytes(document)
    except OSError as exc:
        raise ops.OperatorError(f"cannot write {args.file}: {exc.strerror or exc}") from exc
    print(f"wrote {args.file}")
    return 0


def _cmd_sources_import(args: argparse.Namespace) -> int:
    """Exits 1 when any feed was refused, so a script notices; the rest of
    the file is imported regardless."""
    limit = opml.MAX_OPML_BYTES + 1
    try:
        if str(args.file) == "-":
            content = sys.stdin.buffer.read(limit)
        else:
            with args.file.open("rb") as handle:
                content = handle.read(limit)
    except OSError as exc:
        raise ops.OperatorError(f"cannot read {args.file}: {exc.strerror or exc}") from exc

    with _session(args.database_url) as session:
        report = opml.import_opml(session, content)
        if not args.dry_run:
            session.commit()

    print(f"{'would add' if args.dry_run else 'added'} {_count(len(report.added), 'source')}")
    for entry in report.added:
        print(f"  {entry.slug} -> {entry.feed_url} [{','.join(entry.topics) or 'no topics'}]")
    if report.skipped:
        print(f"already configured, left alone: {len(report.skipped)}")
        for entry in report.skipped:
            print(f"  {entry.slug} -> {entry.feed_url}")
    if report.unmatched_labels:
        print(f"labels that name no topic here: {', '.join(report.unmatched_labels)}")
    if report.refused:
        print(f"refused {_count(len(report.refused), 'feed')}:", file=sys.stderr)
        for refusal in report.refused:
            print(f"  {refusal.name or refusal.feed_url}: {refusal.reason}", file=sys.stderr)
    return 1 if report.refused else 0


def _cmd_users_list(args: argparse.Namespace) -> int:
    with _session(args.database_url) as session:
        users = ops.list_users(session)
    if not users:
        print("nobody has signed in yet")
        return 0
    print(
        _table(
            ("GITHUB ID", "LOGIN", "ADMIN"),
            [
                (str(user.github_id), user.github_login, "yes" if user.is_admin else "—")
                for user in users
            ],
        )
    )
    return 0


def _cmd_users_grant_admin(args: argparse.Namespace) -> int:
    return _set_user_admin(args, is_admin=True)


def _cmd_users_revoke_admin(args: argparse.Namespace) -> int:
    return _set_user_admin(args, is_admin=False)


def _set_user_admin(args: argparse.Namespace, *, is_admin: bool) -> int:
    with _session(args.database_url) as session:
        login = ops.set_user_admin(session, args.github_id, is_admin=is_admin).github_login
        session.commit()
    print(f"{login} ({args.github_id}) is {'now' if is_admin else 'no longer'} an administrator")
    return 0


def _cmd_sources_set_topics(args: argparse.Namespace) -> int:
    with _session(args.database_url) as session:
        ops.set_source_topics(session, args.slug, _split_topics(args.topics))
        session.commit()
    print(f"source {args.slug} topics set to {args.topics or '(none)'}")
    return 0


def _cmd_topics_list(args: argparse.Namespace) -> int:
    with _session(args.database_url) as session:
        topics = ops.list_topics(session)
    if not topics:
        print("no topics configured; run `sre-tab seed`")
        return 0
    print(
        _table(
            ("SLUG", "NAME", "STATE"),
            [
                (topic.slug, topic.name, "enabled" if topic.enabled else "disabled")
                for topic in topics
            ],
        )
    )
    return 0


def _cmd_topics_add(args: argparse.Namespace) -> int:
    with _session(args.database_url) as session:
        ops.add_topic(session, slug=args.slug, name=args.name)
        session.commit()
    print(f"added topic {args.slug}")
    return 0


def _cmd_topics_enable(args: argparse.Namespace) -> int:
    return _set_topic_enabled(args, enabled=True)


def _cmd_topics_disable(args: argparse.Namespace) -> int:
    return _set_topic_enabled(args, enabled=False)


def _set_topic_enabled(args: argparse.Namespace, *, enabled: bool) -> int:
    with _session(args.database_url) as session:
        ops.set_topic_enabled(session, args.slug, enabled=enabled)
        session.commit()
    print(f"topic {args.slug} {'enabled' if enabled else 'disabled'}")
    return 0


def _cmd_retag(args: argparse.Namespace) -> int:
    """Bring the retained window into line with the current URL ruleset.

    Ingest derives an item's topics from its URL once, when the item
    arrives, so a change to ``app.ingest.topicrules`` describes nothing
    that is already stored. This is the pass that fixes that, and it is
    the reason ``feed_item_topics.origin`` exists: it deletes and
    reinserts only the links the ruleset owns.

    ``--dry-run`` reports the same counts and writes nothing, which is
    the shape a ruleset change wants to be reviewed in before it is
    applied to ninety days of items.
    """
    with _session(args.database_url) as session:
        report = ops.retag_items(session, dry_run=args.dry_run)
        if not args.dry_run:
            session.commit()
    examined = report.items_examined
    scanned = f"examined {examined} item{'' if examined == 1 else 's'}"
    if not report.changed:
        print(f"{scanned}; every rule link is already correct")
        return 0
    added, removed = report.links_added, report.links_removed
    prefix = "would add" if args.dry_run else "added"
    suffix = "would remove" if args.dry_run else "removed"
    print(scanned)
    print(f"{prefix} {added} topic link{'' if added == 1 else 's'}")
    print(f"{suffix} {removed} stale topic link{'' if removed == 1 else 's'}")
    return 0


def _cmd_detect_languages(args: argparse.Namespace) -> int:
    """Bring every retained item's language into line with the detector.

    Ingest detects once, on arrival, so this is what gives items stored
    before detection existed a language, and what applies a change to
    ``app.ingest.language`` to the ones already classified.
    """
    with _session(args.database_url) as session:
        report = ops.detect_item_languages(session, dry_run=args.dry_run)
        if not args.dry_run:
            session.commit()
    examined = report.items_examined
    print(f"examined {examined} item{'' if examined == 1 else 's'}")
    changed = report.items_changed
    if changed:
        verb = "would change" if args.dry_run else "changed"
        print(f"{verb} the language of {changed} item{'' if changed == 1 else 's'}")
    elif not report.items_failed:
        print("every item's language is already current")
    failed = report.items_failed
    if failed:
        # Non-zero, so a failing model is not mistaken for a finished pass.
        print(
            f"detection failed for {failed} item{'' if failed == 1 else 's'}; "
            "their stored language was left alone"
        )
        return 1
    return 0


def _cmd_sessions_prune(args: argparse.Namespace) -> int:
    """Sweep dead session rows. What sre-tab-prune-sessions.service runs.

    Exits zero whether or not anything was deleted: an empty sweep is the
    steady state on a quiet instance, not a condition worth waking anyone
    for. Only a failure — which arrives as an exception, not a return
    code — should show up in ``systemctl --failed``.
    """
    with _session(args.database_url) as session:
        removed = prune_sessions(session, revoked_retention_days=args.revoked_grace_days)
        session.commit()
    if not removed:
        print("no dead sessions; nothing to do")
        return 0
    print(f"deleted {removed} dead session row{'' if removed == 1 else 's'}")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    """The operator status view the PRD's non-functional targets require.

    Exits non-zero when an enabled source is failing, so it doubles as a
    check a monitoring job can run — ``sre-tab-status.timer`` is that job.

    ``--failures-over`` is what makes it usable on a timer rather than
    only by hand. The default of 0 keeps the historical behaviour exactly:
    any enabled source with any consecutive failure fails the command. The
    timer passes a threshold instead, because one transient 502 from one
    feed is not worth waking anyone for and an hourly check would page on
    every one of them.

    Every failing source is still printed whatever the threshold, because
    the journal this writes into is the context the alert unit forwards;
    only the exit code is gated.
    """
    with _session(args.database_url) as session:
        views = ops.refresh_status(session)
        malformed = ops.nonconforming_slugs(session)
    if not views:
        print("no sources configured; run `sre-tab seed`")
        return 1 if malformed else 0

    print(
        _table(
            ("SLUG", "STATE", "LAST FETCH", "LAST SUCCESS", "LAST ERROR"),
            [
                (
                    view.slug,
                    view.state,
                    _stamp(view.last_fetched_at),
                    _stamp(view.last_success_at),
                    view.last_error_class or "—",
                )
                for view in views
            ],
        )
    )

    failing = [view for view in views if view.enabled and view.consecutive_failures]
    # Strictly over, as the flag name says: --failures-over 3 clears a
    # source sitting on its third consecutive failure and fails on its
    # fourth. Pinned by a test, because an off-by-one here is silent in
    # both directions — either it pages a run early or it never pages.
    alerting = [view for view in failing if view.consecutive_failures > args.failures_over]
    if failing:
        print()
        for view in failing:
            print(f"{view.slug}: {view.last_error_class}: {view.last_error_detail}")
        if not alerting:
            print(
                f"none of these has failed more than {args.failures_over} "
                "times in a row, so this is not being treated as an outage"
            )

    # A malformed slug is not a refresh failure — the source fetches
    # perfectly and simply cannot be filtered to — so it is reported
    # separately. It still fails the command, and --failures-over does not
    # gate it: the threshold counts consecutive fetch failures, a counter a
    # malformed slug never touches, so gating it would mean any threshold
    # above zero suppressed a permanent configuration defect for ever. The
    # cost is that the alert repeats hourly until somebody fixes the slug,
    # which is documented in deploy/README.md rather than discovered at
    # 03:00, and is the pressure to fix a thing that never self-heals.
    if malformed:
        print()
        print("slugs that predate the format check:")
        for kind, slug, problem in malformed:
            print(f"  {kind} {slug!r}: it {problem}")
        print("these fetch normally but cannot be filtered to; re-add under a valid slug")

    return 1 if alerting or malformed else 0


def _write_snapshot(out: Path, filename: str, data: bytes) -> bool:
    """``write_atomic``, with a failure reported as the operator's to fix.

    An unwritable ``--out`` (a read-only mount, the wrong owner, a full
    disk) is a deployment problem, not "nothing to publish", so it exits 2
    with the path and the reason rather than 1 with a traceback.

    Nothing is promised about the file itself: an error before the rename
    leaves the old one, but the directory fsync comes after it, so an error
    there means the new file is already in place and only its durability is
    unconfirmed. Either way readers never see a partial file.
    """
    try:
        return snapshots.write_atomic(out, filename, data)
    except OSError as exc:
        raise ops.OperatorError(f"cannot write {out / filename}: {exc.strerror or exc}") from exc


def _cmd_export_public(args: argparse.Namespace) -> int:
    """Write the public snapshot, and optionally kev.json. What the export timer runs.

    Exit status follows ``kev-snapshot``'s, which this replaces: 0 when
    the files are current (written, or already identical), 1 when there
    is nothing usable to publish, and 2 for an operator mistake, an
    unwritable ``--out`` included. A failure never leaves a half-written
    file, so a page keeps showing the last good data with its age.
    """
    slugs = _split_topics(args.sources)
    if not slugs:
        raise ops.OperatorError("--sources names no source")
    out: Path = args.out
    if not out.is_dir():
        raise ops.OperatorError(f"--out {out} is not a directory")
    filename = snapshots.snapshot_filename(args.name)
    if args.kev_json and filename == snapshots.KEV_SNAPSHOT_NAME:
        raise ops.OperatorError("--name kev would overwrite the file --kev-json writes")

    with _session(args.database_url) as session:
        sources = snapshots.load_sources(session, slugs)
        missing = sorted(set(slugs) - {source.slug for source in sources})
        if missing:
            raise ops.OperatorError(f"unknown source(s): {', '.join(missing)}")
        kev_sources = [source for source in sources if snapshots.is_kev_source(source)]
        if args.kev_json and not kev_sources:
            raise ops.OperatorError("--kev-json needs the CISA KEV source in --sources")

        try:
            document, stats = snapshots.build_public_snapshot(
                session, sources, per_source=args.per_source
            )
            kev = snapshots.build_kev_snapshot(session, kev_sources[0]) if args.kev_json else None
        except snapshots.ExportError as exc:
            print(f"error: {exc}; the previous snapshot is unchanged", file=sys.stderr)
            return 1

    # Built in full before either file is touched, so a build failure never
    # leaves one document updated and the other not. A write failure still
    # can: each file is replaced atomically, but not the pair.
    written = _write_snapshot(out, filename, snapshots.encode(document))
    print(f"{out / filename}: {'written' if written else 'unchanged'}")
    for source in sources:
        kept = stats.kept.get(source.slug, 0)
        dropped = stats.dropped.get(source.slug, 0)
        note = f", dropped {dropped}" if dropped else ""
        disabled = " (source disabled)" if not source.enabled else ""
        print(f"  {source.slug}: {kept} item{'' if kept == 1 else 's'}{note}{disabled}")

    if kev is not None:
        kev_document, kev_dropped = kev
        written = _write_snapshot(out, snapshots.KEV_SNAPSHOT_NAME, snapshots.encode(kev_document))
        count = len(kev_document["entries"])
        note = f", dropped {kev_dropped}" if kev_dropped else ""
        print(
            f"{out / snapshots.KEV_SNAPSHOT_NAME}: {'written' if written else 'unchanged'}"
            f" ({count} entr{'y' if count == 1 else 'ies'}{note})"
        )
    return 0


def _cmd_generate_vapid_key(args: argparse.Namespace) -> int:
    from app.push import vapid  # imported here: no other command needs it

    private_key = vapid.generate_private_key()
    # The key alone on stdout, so it can be piped straight into a secret
    # store without passing through a file or a terminal's scrollback.
    print(private_key)
    print(
        f"VAPID public key (derived; never configured): "
        f"{vapid.public_key(vapid.load(private_key))}",
        file=sys.stderr,
    )
    return 0


# --- parser -------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sre-tab",
        description=(
            "Operator CLI: source and topic catalogue, refresh status, and the\n"
            "maintenance sweeps the deployment's timers run."
        ),
    )
    parser.add_argument(
        "--database-url",
        help="Override DATABASE_URL for this invocation.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    seed = commands.add_parser("seed", help="Install the v1 topic taxonomy and source catalogue.")
    seed.set_defaults(handler=_cmd_seed)

    retag = commands.add_parser(
        "retag",
        help="Re-derive item topics from their URLs across the retained window.",
        description=(
            "Re-derive the topic links that come from an item's own URL. Only links "
            "the ruleset owns are touched; topics inherited from a source are left "
            "exactly as they are. Run it after changing app/ingest/topicrules.py."
        ),
    )
    retag.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would change without writing anything.",
    )
    retag.set_defaults(handler=_cmd_retag)

    languages = commands.add_parser(
        "detect-languages",
        help="Re-detect item languages across the retained window.",
        description=(
            "Detect each retained item's language from its title and summary and store "
            "any answer that differs from the one recorded. Run it once after upgrading "
            "to a release with language detection, and after changing "
            "app/ingest/language.py."
        ),
    )
    languages.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would change without writing anything.",
    )
    languages.set_defaults(handler=_cmd_detect_languages)

    status = commands.add_parser(
        "status",
        help="Per-source refresh status; non-zero if failing.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Exits 1 when an enabled source is failing or when a slug predates the\n"
            "format check, so a monitoring job can call it and mean it. That is what\n"
            "sre-tab-status.timer does, hourly, with sre-tab-status.service carrying\n"
            "an OnFailure= to the alert template.\n"
            "\n"
            "--failures-over is strictly over: --failures-over 3 clears a source on\n"
            "its third consecutive failure and fails on its fourth. At the default\n"
            "30-minute refresh interval each failure is another half hour without a\n"
            "successful fetch, so 3 means roughly two hours before anyone is woken.\n"
            "\n"
            "It gates the refresh-failure half only. A malformed slug fails the\n"
            "command at any threshold, because the counter it would be measured\n"
            "against is one a malformed slug never increments — the source fetches\n"
            "perfectly — so any threshold above zero would suppress it for ever.\n"
            "Unlike a fetch failure it never self-heals, so an alert wired to this\n"
            "command repeats until the slug is re-added under a valid one."
        ),
    )
    status.add_argument(
        "--failures-over",
        type=_failure_threshold,
        default=0,
        metavar="N",
        help=(
            "Only fail the command for a source with MORE than N consecutive "
            "failures (default: 0, meaning any failure at all)."
        ),
    )
    status.set_defaults(handler=_cmd_status)

    export = commands.add_parser(
        "export-public",
        help="Write a static JSON snapshot of chosen sources for a public site.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Writes OUT/NAME.json: the latest items of each source named in --sources,\n"
            "newest first, with each source's last successful refresh so a page can\n"
            "age each one. Only the named sources are read, and nothing a reader did\n"
            "(read marks, bookmarks, preferences) is reachable from the export.\n"
            "\n"
            "An item is published only if its link is https on its source's feed or\n"
            "website host, so this suits sources that link to themselves (advisories,\n"
            "news sites) and not aggregators such as Hacker News, whose items would\n"
            "all be dropped.\n"
            "\n"
            "--kev-json also writes OUT/kev.json in the format darkflib.com's\n"
            "kev-snapshot wrote, from every retained KEV entry.\n"
            "\n"
            "Files are replaced atomically and only when their content changes. With\n"
            "nothing usable to publish it exits 1 and leaves the previous files alone."
        ),
    )
    export.add_argument(
        "--sources",
        required=True,
        help="Comma-separated source slugs to publish; nothing else is read.",
    )
    export.add_argument("--out", required=True, type=Path, help="Directory to write into.")
    export.add_argument(
        "--name",
        type=_snapshot_name,
        default="public",
        help="File name, without .json (default: public).",
    )
    export.add_argument(
        "--per-source",
        type=_per_source,
        default=20,
        metavar="N",
        help="Latest items to publish from each source (1-100, default: 20).",
    )
    export.add_argument(
        "--kev-json",
        action="store_true",
        help="Also write kev.json for darkflib.com; needs the KEV source in --sources.",
    )
    export.set_defaults(handler=_cmd_export_public)

    sources = commands.add_parser("sources", help="Manage feed sources.").add_subparsers(
        dest="sources_command", required=True
    )

    sources.add_parser("list", help="List every source.").set_defaults(handler=_cmd_sources_list)

    add = sources.add_parser(
        "add",
        help="Add a source.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "The feed URL is checked here with the same guard the fetcher uses, so a\n"
            "URL that could never be fetched is refused now rather than becoming a\n"
            "source that silently never works.\n"
            "\n"
            "One case the check cannot predict: a URL whose origin answers with a\n"
            "redirect to http://. The guard is https-only on every hop, redirect hops\n"
            "included, so such a source can never be fetched — but nothing about the\n"
            "URL you type says so, and finding out needs a request the add-time check\n"
            "deliberately does not make.\n"
            "\n"
            "A trailing slash is the usual way to land on one. For example\n"
            "https://www.theguardian.com/uk/rss/ answers 301 to\n"
            "http://www.theguardian.com/uk/rss, while the same URL without the slash\n"
            "is fine. If a source you have added never fetches, request the feed URL\n"
            "by hand and look at the Location header before assuming the feed is down."
        ),
    )
    add.add_argument("--slug", required=True)
    add.add_argument("--name", required=True)
    add.add_argument(
        "--feed-url",
        required=True,
        help="RSS or Atom URL, or the CISA KEV catalogue's JSON URL; https only.",
    )
    add.add_argument("--website-url", required=True)
    add.add_argument("--refresh-minutes", type=int, default=30)
    add.add_argument("--topics", help="Comma-separated topic slugs.")
    add.add_argument("--icon-url")
    add.set_defaults(handler=_cmd_sources_add)

    medium = sources.add_parser(
        "add-medium-tag",
        help="Expand medium.com/feed/tag/<tag> into its own source row.",
    )
    medium.add_argument("tag")
    medium.add_argument("--topics", help="Comma-separated topic slugs.")
    medium.set_defaults(handler=_cmd_sources_add_medium_tag)

    for name, handler, helptext in (
        ("enable", _cmd_sources_enable, "Enable a source."),
        ("disable", _cmd_sources_disable, "Disable a source; its items stay stored."),
    ):
        sub = sources.add_parser(name, help=helptext)
        sub.add_argument("slug")
        sub.set_defaults(handler=handler)

    set_topics = sources.add_parser("set-topics", help="Replace a source's default topics.")
    set_topics.add_argument("slug")
    set_topics.add_argument("--topics", required=True, help="Comma-separated topic slugs.")
    set_topics.set_defaults(handler=_cmd_sources_set_topics)

    edit = sources.add_parser(
        "edit",
        help="Change a source; options left out are left alone.",
        description="The slug cannot be changed: saved selections name it.",
    )
    edit.add_argument("slug")
    edit.add_argument("--name")
    edit.add_argument("--feed-url", help="Checked as `add` checks it; fetched at once.")
    edit.add_argument("--website-url")
    edit.add_argument("--icon-url", help="Pass an empty string to clear it.")
    edit.add_argument("--refresh-minutes", type=int)
    edit.add_argument("--topics", help="Comma-separated topic slugs, replacing the current ones.")
    edit.set_defaults(handler=_cmd_sources_edit)

    remove = sources.add_parser(
        "remove",
        help="Delete a source, its items, and readers' bookmarks of them.",
        description="Without --yes, says what would be deleted and stops. See also `disable`.",
    )
    remove.add_argument("slug")
    remove.add_argument("--yes", action="store_true", help="Delete it.")
    remove.set_defaults(handler=_cmd_sources_remove)

    export_file = sources.add_parser(
        "export",
        help="Write every source as OPML.",
        description=(
            "Topics are written as OPML categories. Slugs, refresh intervals, and "
            "disabled sources survive a round trip through `sources import`."
        ),
    )
    export_file.add_argument(
        "file", nargs="?", type=Path, help="File to write (default: standard output)."
    )
    export_file.set_defaults(handler=_cmd_sources_export)

    import_file = sources.add_parser(
        "import",
        help="Add the feeds in an OPML file.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Only adds. A feed already configured is reported and left as it is, so\n"
            "importing the same file twice is harmless. Each new feed is checked as\n"
            "`add` checks it, so an http:// feed is refused; the others still go in,\n"
            "and the command then exits 1.\n"
            "\n"
            "Folders and categories become topics where they match one that exists.\n"
            "Topics are never created: add them first with `sre-tab topics add`.\n"
            "\n"
            "From outside the container, use standard input:\n"
            "\n"
            "  podman exec -i sre-tab-app sre-tab sources import - < feeds.opml"
        ),
    )
    import_file.add_argument("file", type=Path, help="OPML file, or - for standard input.")
    import_file.add_argument(
        "--dry-run", action="store_true", help="Report what would change without writing anything."
    )
    import_file.set_defaults(handler=_cmd_sources_import)

    users = commands.add_parser(
        "users", help="List users and choose who may administer sources on the web."
    ).add_subparsers(dest="users_command", required=True)
    users.add_parser("list", help="Everyone who has signed in.").set_defaults(
        handler=_cmd_users_list
    )
    for name, handler, helptext in (
        ("grant-admin", _cmd_users_grant_admin, "Let a user manage sources on the web."),
        ("revoke-admin", _cmd_users_revoke_admin, "Withdraw it; takes effect at once."),
    ):
        sub = users.add_parser(name, help=helptext)
        sub.add_argument("github_id", type=int, help="Numeric GitHub ID, not the login.")
        sub.set_defaults(handler=handler)

    topics = commands.add_parser("topics", help="Manage the topic taxonomy.").add_subparsers(
        dest="topics_command", required=True
    )

    topics.add_parser("list", help="List every topic.").set_defaults(handler=_cmd_topics_list)

    topic_add = topics.add_parser("add", help="Add a topic.")
    topic_add.add_argument("--slug", required=True)
    topic_add.add_argument("--name", required=True)
    topic_add.set_defaults(handler=_cmd_topics_add)

    for name, handler, helptext in (
        ("enable", _cmd_topics_enable, "Enable a topic."),
        ("disable", _cmd_topics_disable, "Disable a topic; it leaves the API catalogue."),
    ):
        sub = topics.add_parser(name, help=helptext)
        sub.add_argument("slug")
        sub.set_defaults(handler=handler)

    sessions = commands.add_parser("sessions", help="Maintain the session table.").add_subparsers(
        dest="sessions_command", required=True
    )

    prune = sessions.add_parser(
        "prune",
        help="Delete dead session rows; run daily by sre-tab-prune-sessions.timer.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Nothing else deletes from this table, so it grows by one row per sign-in\n"
            "until this runs. Expired sessions go immediately; revoked ones are kept\n"
            "for a grace period first, because the revocation timestamp is the only\n"
            "record that a logout happened. A revoked session cannot authenticate at\n"
            "any point in that window — see app/auth/sessions.py for the reasoning.\n"
            "\n"
            "Safe to run at any time: a live session is never a candidate."
        ),
    )
    prune.add_argument(
        "--revoked-grace-days",
        type=_grace_days,
        default=REVOKED_RETENTION_DAYS,
        help=(
            "Keep revoked sessions this long after revocation "
            f"(default: {REVOKED_RETENTION_DAYS}). 0 deletes them on the next sweep."
        ),
    )
    prune.set_defaults(handler=_cmd_sessions_prune)

    commands.add_parser(
        "generate-vapid-key",
        help="Print a new Web Push (VAPID) private key for VAPID_PRIVATE_KEY.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "The key goes to stdout and nothing else does, so it can be piped into a\n"
            "secret store:\n"
            "\n"
            "  sre-tab generate-vapid-key | podman secret create sretab_vapid_private_key -\n"
            "\n"
            "Touches no database. Replacing a key in use strands every existing\n"
            "subscription: each device has to turn notifications on again."
        ),
    ).set_defaults(handler=_cmd_generate_vapid_key)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        exit_code: int = args.handler(args)
    except (ops.OperatorError, InvalidMediumTag) as exc:
        # An operator mistake, not a crash: no traceback, just the reason.
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return exit_code


if __name__ == "__main__":  # pragma: no cover - exercised via __main__.py
    raise SystemExit(main())
