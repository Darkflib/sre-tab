# Worklog

Newest entries first. One entry per meaningful unit of work; note decisions
and deviations, not just activity.

<a id="feed-administration"></a>
## 2026-12-22 — Managing feeds on the web, and OPML

Built to the two ROADMAP entries under Product, after re-reading the security
findings they point at; what that settled is recorded there.

**One service, two surfaces.** The source writes moved out of `app/cli` into
`app/services/source_admin.py` so the web cannot accept what the CLI refuses.
Moving them showed that `website_url` and `icon_url` had never been checked
at all. That was tolerable when an operator typed them and is not when a
stranger's OPML file supplies them.

**A dry run is an import nobody commits.** The preview runs the real import
and rolls back, so there is no second code path to disagree with the first.

**The browser uploads bytes, not text.** An OPML file declares its own
encoding; reading it as text first would have garbled any that is not UTF-8.

**A second source on one feed is now refused.** Item URLs are unique across
sources, so the second one would have stayed empty with nothing to say why.

**The status registry never forgot anything.** `forget()` had no caller, so a
removed or disabled source counted as failing until a restart, and a
corrected feed URL sat out the broken one's back-off. `reconcile()` replaces
it, once per tick.

**`app/api/v1/router.py` gained a line.** It was frozen for the parallel
build; `/admin` belongs under no existing router.

Checked on macOS with Python 3.13, because the 3.14 container could not be
started. `tests/postgres` and the 3.14 run were therefore left to CI.

<a id="language-detection"></a>
## 2026-09-25 — Reading by language

Built to the ROADMAP entry "Non-English items". What it settled is recorded
there; this is how the choices were made and checked.

**The library was chosen by measurement, and then by a wheel.** On six
awkward titles fast-langdetect was right six times, py3langid five (it
called "Rust vs Go" Nigerian Pidgin), and lingua five with scores too weak
to threshold (Portuguese at 0.18 for German). fasttext-predict, which
fast-langdetect needs, publishes no cp314 wheel, and its listed upstream
repository now returns 404. It compiles from the sdist with `g++` on
Linux, which is what the builder stage now carries; on the macOS used for
this work the link failed against the Command Line Tools SDK, and the gate
was run in a `python:3.14-slim-trixie` container with `g++` instead.

**The two numbers came from 342 live items.** The catalogue's feeds plus
dev.to's `braziliandevs` and `spanish` tags, fetched on 25 September and
run through the real parse and normalise path. Title alone made
confident mistakes on English (`2DWillNeverDie` German at 0.89); title
plus summary removed them, and the library's own 80-character truncation
cut most summaries before their first sentence. 300 characters and a
0.8 floor labelled every Portuguese and Spanish item but one and no
English one as anything else.

**The library's default would have downloaded a model at runtime.**
`LangDetectConfig(model="auto")` fetches the 126 MB `lid.176.bin` into a
temp directory on first use. The detector is pinned to the bundled
`lite` model in the config and at the call, and a test replaces the
download loader with one that fails.

**The feed predicate costs no statement.** A first version read the
reader's languages before building the query; `test_feed.py` holds a page
to five statements and it made six. The choice is now an uncorrelated
`NOT EXISTS` and `IN` over `user_preference_languages` inside the feed's
own statement.

**Every new guard was broken on purpose and went red for the right
reason:** the fail-open clause, the user pin, the no-choice clause, the
`lite` pin, the confidence floor, code validation, the CLI's re-detection
of non-`NULL` rows, and detection at ingest. One slip on the way: the first
mutation helper restored files with `git checkout`, which also discarded
uncommitted edits to three of them; they were re-applied and the whole
suite re-run before the mutations were repeated with a copy-based restore.

<a id="url-mutes"></a>
## 2026-09-18 — Muting by URL prefix

Built to the ROADMAP entry under "Topics describe the publisher, not the
article". What building it settled is recorded there; this is what
changed from the spec on the way, and how it was checked.

**Three deviations, each a refusal.** A port, a host that is `www.` twice
over, and an empty first path segment are 422s. The first two break the
reduction's idempotence, which the spec did not ask for and the
replace-the-whole-list field requires: every save reduces every stored
term again. The third would reduce to the bare host and mute the site.

**Case folding covers the path as well as the host.** The spec said the
host is case-folded and was silent on the path. A mute of an author that
missed the one post a publisher capitalised is the quiet failure the
feature is written against, so both sides are folded.

**The predicate the spec described did not survive review.** One `OR` of
twelve clauses a term hit SQLite's thousand-deep expression limit at
about 84 URL mutes, and every feed request failed. Codex caught it on
PR #47. Reproduced first — `Expression tree is too large (maximum depth
1000)` from a feed at the hundred-term cap — then replaced with a
correlated `NOT EXISTS` over `user_muted_terms` that compares by `substr`
equality, which is one size at any number of terms and has no `LIKE` to
escape. The lesson is the one AGENTS.md already names: the cap had a
test for a hundred and one being refused, and none for a hundred
working.

**Verification.** Every gate in AGENTS.md, plus the PostgreSQL suite
against `postgres:18`. Each guard was then broken on purpose and the
suite rerun, against the predicate that shipped: dropping `lower()`, the
`www.` prefixes, or the `http` scheme; ordering the bare scheme before
its `www.` form; dropping each boundary, or the boundary check; losing
the subquery's user or kind filter; and not adding the predicate at all.
Also shrinking the input bound to 64, and in the revision, passing the
full constraint name to the batch operations, dropping the downgrade's
`DELETE`, and a no-op upgrade. Frontend: not counting sites, sending the
preview instead of the paste, replacing the list, and capping the input
at 64. All were caught on SQLite. On PostgreSQL all but the user and
kind filters were, which are plain equalities and are not what that
suite is for.

**One of those checks passed falsely first.** The PostgreSQL run of the
mutation harness handed pytest two paths as one argument. pytest then
failed on a path that does not exist, so every mutation read as
"caught". An empty failure summary gave it away. Rerun with the paths
split, every one was caught again, now by the assertion meant to catch
it. This is the AGENTS.md trap exactly: a check that fails for a reason
unrelated to its subject.

**`npx tsc --noEmit` checks nothing in `frontend/`.** The root
`tsconfig.json` is `"files": []` with project references, and plain
`tsc` does not follow references, so it exits 0 with a deliberate type
error in `src/`. `npm run typecheck` (`tsc --build --force`) is what CI
runs and is what catches it. That is what was used here.

<a id="anchored-footer"></a>
## 2026-09-17 — A footer that infinite scroll cannot push away

Reported once the build stamp shipped. The feed loads more as the reader
nears its end, so the footer, the stamp included, only appeared once
everything had loaded.

**Sticky, not fixed.** The header is already `position: sticky` at the top,
and the same at the bottom keeps the footer in the flow. On a page that
ends, it comes to rest below the content rather than over the last card.
The feed's sentinel observes with a 400px root margin, so a footer over the
bottom of the list does not change when the next page loads.

**Checked in a browser, on a scratch instance.** Signing in needs a GitHub
OAuth app, so a SQLite database was seeded with a user, a completed
profile, and a session created through `create_session`. The session
cookie was set by hand, and the four default sources were refreshed for
80 real items. Port 8000 was taken by an unrelated local app and the Vite
proxy is fixed to it, so the check used a temporary, uncommitted config
override, on 8010 and 5183. What it found:

- Scrolling loaded all 80 cards. At the true end, the "That is everything"
  line sat 72px clear of the footer.
- Stepping with `j`, whose `focus()` scrolls the browser, left 4 of 12
  cards partly under the footer (up to 18px) until `scroll-padding-bottom`
  was set. With it set, 30 steps left none.
- At 375px the footer first wrapped to three lines, 75px, because the
  privacy note wrapped by itself. It is now one line at every width, 34px:
  the note truncates with an ellipsis and keeps its full text as a title,
  and the stamp does not shrink. There was no horizontal overflow.

The `env(safe-area-inset-bottom)` terms are inert for now. `index.html`
does not set `viewport-fit=cover`, so the browser keeps the page clear of
a home bar itself. They are there for the day it does.

<a id="release-tag-version"></a>
## 2026-09-17 — A release tag has to match the manifests

The half of #41's version review that was deferred there: the parity test
keeps the four copies of the version in line with each other, and nothing
checked any of them against the tag being released.

**The resolver reads the files itself, and a missing one is a refusal.**
`--pyproject` and `--package-json` default to the checkout's paths, which is
where the publish job runs, and the workflow now passes them explicitly as
well. Defaults can hide a skipped check, so two tests cover them.
Run from the repository root with no arguments, the resolver accepts the
repository's own version and refuses `v99.0.0`, naming both files. The
refusal is the evidence that the defaults are read. Run from an empty
directory, it refuses with "cannot read pyproject.toml". Both mismatches
are reported in one run, so a release that forgot both files hears about
both.

**No `packaging`, so a subset of PEP 440 written out.** The script imports
only the standard library, which is why it can run on the runner image's
interpreter with no setup step. It therefore cannot borrow the parity
test's `Version`. A release version here is MAJOR.MINOR.PATCH with an
optional a, b, or rc, with PEP 440's aliases (alpha, beta, c, pre,
preview), its separators, and an implicit zero. Epochs, post-releases, dev
releases, and local versions are refused as things this project does not
tag. A pyproject version of "1.2" is refused as well, although PEP 440
would call it equal to 1.2.0. Tags always have three parts, and matching a
tag against two would be leniency nothing needs.

**That narrowed the tags that can be released, deliberately.** The tag
pattern accepts every legal semver pre-release, and
`test_a_legal_pre_release_identifier_is_accepted` existed to stop the
pattern overshooting and refusing `-rc01`. Three of its five examples (`-0alpha`, `-0`, and
`-x-y-z.1`) have no PEP 440 spelling, so `pyproject.toml` could never carry
them, and a build of one could never report the version it is published
as. They are now refused, and the test is split in two. The two
expressible tags must be accepted. The other three must be refused with
the PEP 440 reason, and must not be refused for their shape. That second
assertion keeps what the original test was for.

**The interpreter this now depends on had never been run.** `tomllib` needs
3.11, and `publish` runs the script with whatever `python3` the runner
image ships. The only jobs that run on a pull request replace that
interpreter with `setup-python`. So the `python` job's first step, placed
before `setup-python`, runs the resolver against the checkout's own version
with the image's `python3`. Run locally with a current interpreter it
passed. Pointed at macOS's system Python 3.9.6, it failed with
`No module named 'tomllib'`, which is the failure it exists to raise.

That step first built its tag from `pyproject.toml`, and review caught
the problem. PEP 440 writes a release candidate as `1.2.0rc1`, which
made the tag `v1.2.0rc1`, and the resolver refuses that shape. So an
ordinary pre-release bump would have failed the `python` job before its
tests ran. The step now takes the version from `package.json`, which npm
keeps in semver, and the resolver still reads `pyproject.toml` and imports
`tomllib`. The step was run against scratch checkouts at 1.1.0, at
1.2.0rc1 with 1.2.0-rc.1, and at 1.2.0b2 with 1.2.0-beta.2. The last two
failed with the old line and all three pass with the new one. Pointed at
Python 3.9.6, it still fails on the import. The first CI run of the step
reported the runner image's interpreter as Python 3.12.3.

**Checked by breaking it.** Seven mutations, each caught:

- the check never called;
- versions compared as strings;
- the pre-release number ignored;
- a missing pyproject read as agreeing;
- package.json skipped;
- any pre-release accepted;
- the default paths removed.

The string comparison was caught only by the spelling test, and the
ignored number only by `rc.2` against `rc1`. Both are narrow, which is why
those parametrisations exist.

<a id="build-version"></a>
## 2026-09-17 — The build's own commit, in the footer

Asked for straight after the KEV deploy. Until now, the build in service
could be read only on the host, from the units' `Image=` line or from
`podman inspect`.

**Baked in at build time, not served by the API.** Two routes were
available. The backend could read the commit from its environment and
report it on `/api/v1/healthz` or `/me`, which would mean a new setting, a
schema change, a regenerated `openapi.json` and `schema.d.ts`, and a
request on page load. Or the image build could hand it to Vite, which
writes it into the bundle as a literal. The assets and the application
ship in one image, and CI refuses a promotion that leaves the units on
different digests, so the bundle's commit is the server's commit. The
second route needed no contract change. `/healthz` reporting its commit
would still be useful to a script checking an upgrade, but nobody has
asked for that, so it is not in this change.

**Two stages, two declarations, one assertion each.** A build argument is
scoped to its stage, so the frontend stage and the runtime stage each
declare `SRE_TAB_COMMIT`, one for the bundle and one for the OCI labels.
That makes the obvious CI check, the label, insufficient: with the frontend
declaration removed, a local Docker build still carried the right revision
label while the bundle had no commit in it and every page said "development
build". The step in `ci.yml` therefore greps the built assets for the SHA as
well as reading both labels. The labels are read as `.Labels` with
`.Config.Labels` as the fallback; Docker populated only the latter, and a
missing key compares as null and fails. Against an image built without the
arguments the label comparison exited 1, as it should.

**Declared late on purpose.** A changed argument value misses the cache for
every instruction after the declaration, and the value changes on every
commit. In the frontend stage the declaration comes after `npm ci` and the
source copy, and in the runtime stage after the setuid strip, so only the
Vite build and a metadata-only `LABEL` are rebuilt.

**The values are checked even though our own build supplies them.** The
commit must be exactly 40 lower-case hex characters after trimming. The
source must parse as an `https` URL with no credentials, query, or
fragment before it becomes an `href`. Anything else keeps the text and
drops the link, or drops the commit altogether. The link carries
`noopener noreferrer`, because following it should not tell the code host
which instance the reader came from.

**Review found two checks that could pass for the wrong reason.**

- *The footer's link had no check.* CI searched the image's bundle for the
  commit only, so a frontend stage that stopped passing the source URL
  would have kept every check green while the footer lost its link. Both
  values are now searched for. A match proves something only if nothing
  else puts them there, and a GitHub link added anywhere in the frontend
  would satisfy a URL search in every image. The frontend job's build
  receives no arguments, so it now asserts that the bundle contains
  neither value. That control checks what reaches the bundle, not how
  Vite spells it; Vite writes the value as a key followed by a backtick
  string, and matching that shape would break at the next bundler
  upgrade. Both steps were run locally with the job's variables. The
  control passed on a bundle built without arguments and failed on one
  given either value. The container step passed on the real image and
  exited 1 on an image whose frontend stage dropped only the source URL.
- *The footer's version was checked only against itself.* The first test
  compared `BUILD.version` with `package.json`, its own source, so a
  release that bumped `pyproject.toml` alone would have passed and shipped
  a footer naming the previous version. `tests/test_version_parity.py`
  now holds `pyproject.toml`, the installed distribution,
  `frontend/package.json`, and its lockfile to one PEP 440 version, and it
  failed as expected with either frontend file set back to 1.0.9. The
  review also asked for the tag to be compared, which belongs in the
  release resolver, handles pre-release spellings, and is recorded in
  ROADMAP.md rather than done here.

`package.json`'s version reaches the bundle through `define` rather than a
JSON import, which would have shipped the whole manifest. The Containerfile
header's `docker build --tag sre-tab:dev .` failed on Docker Desktop here,
which does not look for a `Containerfile`, so it now passes `--file`, as
CONTRIBUTING.md already did.

<a id="cisa-kev"></a>
## 2026-09-17 — CISA's Known Exploited Vulnerabilities, one card per CVE

The request arrived with a suggested implementation attached: a standalone
FastAPI app that fetched the catalogue with `httpx`, cached it with
`async-lru`, and filtered it behind its own `/api/kev` endpoint. None of
that fitted. This service already has a fetcher, and the fetcher is most of
the security model: pinned addresses, redirects driven by hand, a wire-byte
cap, a whole-fetch deadline. A second HTTP client beside it would have gone
round all of it. The two new dependencies would have been a supply-chain
decision taken for a cache the scheduler already makes unnecessary. What
the request actually wanted was new KEV entries in the incoming feed, and
that is a source.

**Before a source, a check that an RSS source would not do.** CISA's
`alerts.xml` does announce each batch, as "CISA Adds Two Known Exploited
Vulnerabilities to Catalog", and seeding that would have needed no code at
all. It was rejected on what it shows: a title with a count in it, and the
CVEs one click away. The point is to see *which* vendor's flaw is being
exploited, so the JSON catalogue it is.

**Then the rule it breaks.** The plan defers every non-RSS source to v2
and says the fetcher "does not grow special cases". What that rule protects
is that no upstream decides how its own body is parsed, so that is the part
kept. `parse_feed` is untouched and still refuses JSON. The KEV parser is a
separate module, and `IngestService` looks the parser up in a dict keyed by
the source's configured `feed_url`, falling back to `parse_feed`. Two tests
pin the direction: a catalogue-shaped body from an ordinary source fails as
RSS, and an RSS body from the KEV source fails as JSON rather than falling
back. A `sources.format` column was the alternative and would be the right
answer for Hashnode, where one format is served from many addresses. For one
document at one address it would have been a migration to store a fact
the URL already states. The roadmap now says the second adapter is where
the column arrives.

**`json.loads` is a DOM parser, and the fetch cap does not bound it.** It
has no entities to defuse, which made it tempting to call it safe. Measured
under 3.14.7 at the 5 MiB cap: `[{},{},…]` peaked at 132 MB, `[[],…]` at
118 MB, a single object with half a million keys at 62 MB, and five million
open brackets raised a clean `RecursionError` in 7 ms. The real catalogue
peaked at 4.6 MB. Every array element and object member follows `{`, `[`
or `,`, so counting those three bytes before the parse bounds what the
parse can allocate. Strings are counted too, which only ever refuses
more. At a ceiling of 100,000 the worst shapes tried peaked at 16 MB. The
real document counts 26,921 at 1.73 MB, about 82,000 when scaled to the
default byte cap, so a growing catalogue hits the byte cap before this
gate.

**Three details of the entry mapping that were not obvious.**

- *The link is CISA's catalogue page filtered to the CVE, not NVD.*
  `canonical_url` is the instance-wide dedup key and insert-or-ignore keeps
  whichever row arrived first, so an NVD link would lose to, or beat,
  any other source that linked the same CVE. The filtered page was checked
  by hand: 200, and the CVE appears 298 times on it.
- *Release time for entries added on release day.* `dateAdded` is a bare
  date. At midnight, an entry CISA published at 18:47 UTC would sort below
  everything the other sources published that day, which is where nobody
  looks for something new. Comparing on the UTC date misses a release late
  in the US evening, and that costs position, not correctness.
- *Sort before capping.* `MAX_ENTRIES` is 500 and the catalogue is 1,713.
  It is newest-first today; if CISA reversed that, trusting the order would
  keep only the entries retention is about to discard.

`requiredAction` is not in the summary. It is now mostly the same BOD 26-04
boilerplate on every entry, up to 520 characters of it, and would push the
description out of the card.

**Checked by breaking it.** Nine mutations, each against the test meant to
catch it: the node gate removed, the sort removed, the `RecursionError`
handler removed, release time ignored, the parser chosen by sniffing the
body, a fallback to RSS on failure, no routing at all, the CVE pattern
unchecked, and the ransomware flag ignored. Every one went red. Then once
for real, against cisa.gov through the production fetcher into a scratch
SQLite database: 500 entries parsed, 90 inside retention, 90 inserted, then
0 inserted on the second refresh, and `sre-tab status` reported `ok`.

The seven-source literals in `test_operations.py`, `test_seeded_ingest.py`
and `smoke.sh` became eight rather than `len(SOURCES)`, because a count
derived from the catalogue would still pass if the catalogue were empty.

**Review found the silent pass that had been missed.** A catalogue with an
empty `vulnerabilities` list, or one where every entry had become unreadable
because CISA renamed a field, parsed to zero entries and was reported as a
success. The failure count reset, `sre-tab status` said `ok`, new entries
stopped arriving, and within ninety days retention would have removed every
card. It is the first of AGENTS.md's two questions, what a guard says when
its subject is empty, asked of a parser, and the mutation pass above never
asked it because none of the nine mutations produced an empty result. The
catalogue only grows, so zero usable entries is now a `ParseError`. One
existing test had leaned on the old behaviour: the ceiling test used a
document of nothing but `{}`. It now pads a document with one real entry to
exactly the ceiling, which also makes the boundary exact rather than
approximate. A second test needed the opposite change: the digit-limit case
had an empty list, so the new check alone would have kept it passing. It
now carries a usable entry, and it was confirmed red with
`sys.set_int_max_str_digits(0)`.

**CI then caught a test that only held on the machine it was written on.**
The deep-nesting test asserted that 99,990 nested brackets raise
`RecursionError`. They do on the macOS main thread. On the Linux runner the
same document parsed. Python 3.14's recursion guard for C code measures the
stack rather than counting frames, so where it fires depends on how much
stack the thread has: the same document raised on a 512 KiB thread and
parsed on a 256 MiB one, in 30 ms and 9 MB. Both outcomes are safe, and the
node ceiling bounds the cost either way, as it bounds nesting on the XML
side. So the test was asserting a property of the platform, not of the
adapter, and the "handler removed" mutation above had only been caught
because the tests ran on a Mac. It is now two tests: a real deep document is
refused as a `ParseError` whichever path the stack takes, confirmed on a
256 MiB thread; and the handler is pinned by a stubbed `json.loads` that
raises, which fails if the handler goes. The same run also failed
`smoke.sh` on a seven-source literal the first sweep missed, because it was
spelt `-eq 7` beside a different message.

<a id="channel-artwork"></a>
## 2026-09-03 — The artwork a feed declares about itself

The fourth [Reading experience](ROADMAP.md) item, and the one that also
closes a quarter of the first-screen entry that has been open since v1:
`sources.icon_url` existed, `FeedSourceRef` carried it, `ItemCard`
rendered it, and nothing had ever set it. The affordance was built and
never fired.

**The whole decision was which table it goes in, and the obvious answer
was wrong.** `sources.icon_url` is right there and writing it from the
refresh loop is two lines. It would also have broken both properties
`source_status` was split out to protect, and those are written down in
the model: that the operator and the refresh loop never contend for a
row, and that `sources.updated_at` keeps meaning "the operator changed
the configuration" rather than "a feed was polled". Writing only when the
column is null avoids the second problem once per source and leaves the
first, and makes an operator who clears an icon get it silently
rediscovered.

So `source_status.discovered_icon_url` holds what a fetch found,
`sources.icon_url` holds what an operator set, and `source_icon()`
coalesces in that order. Two answers kept intact rather than one
overwriting the other, and an operator override falls out for free. What
that cost is the widening of `source_status` from *when the refresh loop
last ran* to *what the refresh loop learned* — an honest widening, since
the reason the table exists is the writer rather than the subject, and it
is recorded in the class docstring rather than left to be inferred.

**The join had to be outer, and getting that wrong would have lost
articles rather than icons.** `source_status` is 1:1 with `sources` and
exists only once a source has been polled, so an inner join drops every
item from a source whose first refresh has not finished. There is a test
for exactly that, and breaking the join to `.join()` fails it along with
two others.

It rides the join the source already needs — `contains_eager` chained off
`contains_eager` — so the discovered icon costs no extra statement. A
`selectinload` would have been one more per page and a lazy load one per
card, which `lazy="raise"` turns into a failure rather than a slowdown,
but only if a test happens to look. One does now.

**Three smaller decisions, each with a test.** Atom's `<logo>` beats its
`<icon>`, because the specification separates them by size and intent and
this value is read at two sizes — only the larger one survives being a
card's fallback. `None` from a parse is an absence rather than a value, so
a refresh that finds no artwork leaves the last good icon alone: a missing
`<image>` element is far more often a truncated fetch than a publisher
retiring their logo, and blanking every card on one bad poll is the worse
mistake. And an unchanged icon is reported rather than written, since
every refresh of every source carries the same URL and an unconditional
UPDATE would be a write per source per poll for a value that changes about
never.

**The channel image goes through the same URL guard as everything else**,
which meant making `_safe_optional_url` public rather than adding a second
copy of the rule. It is rendered in a browser with the reader's
credentials ambient, so "it is only an icon" is not a reason to check it
less carefully than an item's own image. Parametrised over loopback, a
private address, `javascript:`, and a dotless host.

**On the card it is styled as a mark, not as a photograph.** A logo is
square-ish and branded where an article image is wide; `object-fit: cover`
at the item image's height crops it to a slice of gradient. The fallback
gets `contain` in a shorter padded box. Checked in a browser against the
real stylesheet, light and dark.

The failure state needed rethinking too. `ItemCard` tracked one boolean,
which cannot say *which* of two candidates broke — so a dead item image
would either take the fallback down with it or be retried forever. It
tracks failed URLs now, and three tests cover the chain: fall through,
give up, and do not retry.

**A fixture name cost twenty minutes and is worth writing down.** This
module defined a `source` fixture; the ingest conftest already owns that
name and builds `source_ref` from it, so the end-to-end test silently
pointed at a different feed and failed the SSRF guard rather than the
assertion. It said so in the log, which is the only reason it took twenty
minutes rather than an hour.

<a id="what-the-review-of-the-mutes-found"></a>
## 2026-09-03 — What the review of the mutes found

Four findings on [PR #34](https://github.com/Darkflib/sre-tab/pull/34),
all P2, all real, and all the same shape: a guard or a claim that was true
of something *next to* what it described. That is the failure AGENTS.md
names, and it is worth recording that it survived a change in which every
guard had already been made to fail on purpose. Breaking a guard proves it
can fail. It does not prove its subject is the thing you care about.

**`casefold` is not length-preserving.** Sixty-four `ß` satisfy the
schema's `max_length` and become a hundred and twenty-eight `s` before
anything stores them. On PostgreSQL that reaches `VARCHAR(64)` and raises
`DataError`, which is not a `ValueError`, so the route's 422 mapping does
not catch it and the reader gets a 500. On SQLite, which does not enforce
the width, the row was stored and the *response* failed validating —
which surfaced as a 422 only because `pydantic.ValidationError` subclasses
`ValueError`, with a body reading "1 validation error for PreferencesOut"
at a client that had never heard of `PreferencesOut`.

The first test written for this asserted the status code, and passed
before the fix existed. It now asserts the message too. The PostgreSQL
suite carries the other half: that the column really does refuse the
value, so the guard is about something that can happen, and that the
service never gets there.

**A topic an operator disables strands the mutes on it.** The catalogue
returns only enabled topics; the feed's mute predicate matches slugs and
never consults `topics.enabled`. So the mute went on hiding items and its
checkbox disappeared with the topic. Validating a patch against *enabled*
topics completed the trap: since the field is replace-the-whole-list,
every patch changing any other mute carried the retired slug and was
refused. Fixed at both ends — the patch validates against every topic, and
Settings lists a muted slug the catalogue no longer knows, named by the
slug and marked retired.

Two candidate fixes, and the one not taken is worth naming: making the
predicate skip disabled topics would have *unmuted* something the reader
asked to hide, with no action from them. The items really do carry that
topic and the reader really did mute it; what was broken was the control,
not the behaviour.

**`mutesBlocking` analysed a different query from the one the request
makes.** It built its word set from the whole query while the server
searches the first `MAX_SEARCH_TERMS` and no more, so a muted word past
the cutoff produced a definitive "nothing can match" over a page that
could return rows. The client now applies the same cap. This one is the
purest example of the pattern: the function was correct, its tests passed,
and it was answering about a query nobody would run.

**Every committed search replaced its history entry, including the
first.** So a reader who started typing on an unfiltered feed lost the
unfiltered feed, and Back left the page — contradicting the resynchronising
behaviour `SearchBox` documents. Editing replaces, entering and leaving
push; `shouldReplaceHistory` is that rule with its own tests.

**A second reviewer found two more, and one of them is the same lesson
again.** A whitespace-only term normalised to nothing and was *dropped*,
which is safe in the sense that mattered — an empty term is a substring of
every item and must never be stored — and unsafe in a way its own test
could not see. Dropping turns `["  "]` into `[]`, which is the wire form
of "unmute everything": a request that looks like adding one mute removed
every mute the reader had. The test started from an empty list, where
dropping and clearing give the same answer. It now starts from a populated
one, and terms that normalise to nothing are refused rather than dropped.

Twice in one change, then, a test passed for a reason unrelated to its
subject, and neither was caught by the discipline of breaking the guard:
both broke correctly, and both were about the wrong thing. What catches
this is asking what the assertion would say if the subject were *absent*
rather than wrong — an empty starting list, a status code with no message,
a query word past a cap. That is already the second question AGENTS.md
asks, and it is the harder one to remember.

The other was smaller: `TagList` had no equivalent of the `MAX_TERMS`
guard `WordList` carries, so at a hundred muted topics checking one more
sent a hundred and one and the API answered 422 — a failed save and a
checkbox springing back, for a limit the screen never mentioned. Only the
unchecked controls go dead now; a cap that also blocked removal would be a
trap rather than a limit.

<a id="muted-words-and-tags"></a>
## 2026-09-03 — Muted words and tags

The third item of [Reading experience](ROADMAP.md), and the one the second
was sequenced to make cheap.

**It was cheap, and then it was not, and the reason is worth writing
down.** Muting is `_text_match` negated, which was the whole argument for
landing search first. The negation did not work. `search_predicate` had
been built from `text()`, and a `TextClause` cannot be negated — `~` on
one trips an assertion inside SQLAlchemy rather than producing `NOT (…)`.
Raw SQL was fine while it had one caller and wrong the moment it had two.

So the PostgreSQL branch was rebuilt from expressions —
`func.to_tsvector(literal_column("'english'"), literal_column(SEARCH_DOCUMENT_SQL))`
and `bool_op("@@")` — which negates, and which renders character for
character what the raw string did. That last part is the whole risk of the
change and is not something to eyeball: the expression has to keep
matching the index, and a mismatch is silent. The plan assertion in
`tests/postgres/test_search.py` is what settled it, and was re-broken on
purpose afterwards to confirm it still bites.

**One table, one revision, deliberately.** `user_muted_terms`, primary key
`(user_id, kind, term)` — the composite-key idempotence
`user_preference_topics` has, so saving a mute twice is one row. `kind`
carries a CHECK constraint for the reason `api_tokens.scope` records.
There is no index beyond the primary key: every read is "this user's
terms", which the leading column already serves.

**The direction a mistake runs is different here, and it shaped the
tests.** A search that matches too little shows the reader an empty page
they asked for and can undo by typing something else. A mute that matches
too much removes items silently, permanently, with nothing on screen. So
the tests that earn their place are the over-matching ones rather than the
matching ones, which `test_feed_search.py` already covers:

- **An empty term is the worst available bug** — it is a substring of
  every item, so storing one empties the feed with no visible cause. The
  schema cannot catch it: pydantic validates before the service
  normalises, so `"   "` satisfies `min_length=1` and is empty by the time
  it would be stored. Dropped in `normalise_terms`, and the comment in the
  schema was rewritten when it turned out to claim the opposite order.
- **A metacharacter in a mute** — without `autoescape`, muting
  `snake_case` also hides `snakeXcase`. Same guard as search, higher
  stakes, and a decoy in the corpus so the test can see the difference.
- **Bookmarks are not muted**, the argument `prune_feed_items` already
  makes for exempting them from retention.
- **An untagged item survives a muted tag** — `NOT IN` over the topic
  subquery must not take items carrying no topics, which is the failure
  `_effective_topics` records for the positive direction, inverted.

**A muted tag naming no topic is a 422; a muted word is never validated.**
The asymmetry is the point of each. Muting language the catalogue has
never heard of is what word-muting is *for*; a muted tag that matches no
topic is a typo that would report success and mute nothing.

**Two statement-count guards had to move from four to five**, and that is
the honest cost: the mute lookup is one query per request. The equality
beside each bound — a page of ten costs what a page of one costs — did not
move, which is what those tests are actually about.

**Muting is the one narrowing with no evidence of itself.** A deselected
source is a chip you can see; a search is text in a box above the results;
a mute simply removes things. So the filter bar says how much is muted
whenever anything is, and Settings lists every term with a one-click
removal on each rather than a textarea of comma-separated words — which
would have been fewer components and would have made "why am I not seeing
anything about Rust?" an editing exercise.

There is a second message for the case where muting is actively confusing
rather than merely invisible: the reader searches for a word they have
muted and gets nothing. `mutesBlocking` names the mutes that guarantee it,
and the claim is provable rather than approximate — a search requires
every word it names, a mute excludes any item carrying all of its own, so
a mute whose words are a subset of the query's removes everything the
query could match.

**A guard was written, found to change no test, and removed rather than
kept.** `mutesBlocking` had an early return for the empty query;
deleting it broke nothing, because `every` over a term's words is already
false when none were asked for. The test stayed — the behaviour is worth
pinning — and the branch went, because a line that cannot fail is
decoration.

**`alembic check` reports a false positive on SQLite, and it predates this
work.** It reports `ck_api_tokens_api_token_scope` as a removed constraint
against a database that has it, and now `ck_user_muted_terms_mute_kind`
too: SQLAlchemy does not reflect a non-native enum's CHECK constraint on
SQLite, so autogenerate believes every one of them is missing. Confirmed
by stashing this change and running it against the previous commit, where
the api_tokens constraint alone is reported. Nothing in CI runs it and the
migration tests exercise the real thing in both directions, so it is a
tool limitation rather than a defect — but the claim in the Phase 0
entry below that `alembic check` was verified stopped being true when
`create_constraint=True` first appeared, and that is worth knowing before
anyone reaches for it as a gate.

<a id="feed-search-and-a-wider-shell"></a>
## 2026-09-03 — Feed search, and a shell the screen's width can reach

The first two items of the new
[Reading experience](ROADMAP.md) section, which was written the same day
and orders the rest.

**Six of the seven asks turned out to be one shape, and that decided the
order rather than any judgement about which was most wanted.**
`_apply_filters` in `app/services/feed.py` is the only place the feed
narrows and it is private with a single caller, so search, muted words,
muted tags, and a language filter all belong inside it. The question was
therefore which predicate to build first and what the next one gets for
nothing — search, because muting is the same expression negated, and
building muting first means writing that expression twice and making the
second copy agree with the first about stemming, case folding, and word
boundaries on two engines.

**The wide-screen fix was a `max-width`, and measuring it corrected a claim
made about it an hour earlier.** `.shell__main` and `.shell__bar` were
capped at 1180px, which against a `minmax(20rem, 1fr)` grid is three
columns and then an empty margin on anything above a laptop. Both now take
`--shell-max`, at 106rem — five columns plus the shell's padding — so the
header and the grid still share an edge and a 2560px display does not get
seven columns.

The roadmap entry had asserted that widening without raising the page size
"turns infinite scroll into a loop". Measured against the real stylesheet
in a browser rather than reasoned about, it is wrong in both directions: at
1920×1080 a 25-item page is five rows and 1361px, which leaves the
`loadMore` sentinel 54px *inside* its 400px root margin — so the second
page is fetched on arrival with no scrolling at all, which is worse than
the estimate — and 50 items is 2739px, putting the next trigger 1324px
below the fold, so it fires exactly once and settles, which is much better
than a loop. One extra request for a viewport that genuinely holds more
than five rows is close enough to correct to leave alone. The entry now
says that, with the numbers.

**Search: `plainto_tsquery` over `websearch_to_tsquery`, and publication
order over relevance.** The first because `websearch_to_tsquery`'s quoted
phrases and `-` exclusions have no honest counterpart in the SQLite branch,
and an engine divergence in *semantics* is worse than the one in recall
that stemming already costs. The second because the cursor *is*
`(published_at, id)`: ranking needs a different key and invalidates every
cursor already issued, to reorder a corpus a reader is searching by
recency anyway.

The two engines do differ, and the docstring says so rather than implying
they agree. PostgreSQL stems, so `bookmarks` finds "bookmark" and `cat`
does not find "catalogue"; SQLite matches substrings, so it does. That is
a thing to know before reading a search result on a laptop as evidence
about production.

**The index is a guard, not a test, and it is the kind this repository has
shipped six times under other names.** PostgreSQL uses an expression index
only when the indexed expression matches the query's character for
character. Diverge them and nothing anywhere reports a problem: the index
builds, `CREATE INDEX` succeeds, every result is correct, and every query
is a sequential scan with a `to_tsvector` call per row. So
`tests/postgres/test_search.py` asserts the *plan*, with `enable_seqscan`
off — which is deliberately not cheating, because the question is "can this
index serve this query at all" rather than "does the planner prefer it on a
small table", and the latter would make the test flap with the row count.
Confirmed by pointing the migration's expression at `feed_items.title`
alone and watching it report `Seq Scan on feed_items … Disabled: true`.

**Two guards were written, believed, and then found to be answering the
wrong question.** The `LIKE`-metacharacter tests — that `%` and `_` are
literals rather than wildcards — passed with `autoescape=True` removed.
They asserted that searching for `snake_case` finds "snake_case", which is
true whether or not the underscore is a wildcard. A wildcard is only
visible against something it would *wrongly* reach, so the corpus now
carries a decoy differing from each metacharacter item exactly where the
wildcard would match: `snakeXcase` beside `snake_case`, and
`100% overnight` beside `100%overnight`. Escaped, the search finds one;
unescaped, both. Both tests now go red without the escape.

Every other guard in the change was made to fail on purpose too — the
search predicate disabled (eleven failures, each naming its own
behaviour), and each of the search box's three effects removed in turn
(one failure each, and only its own, rather than a cascade).

**The search box is in the filter head, which never collapses.** A search
is the narrowing a reader is likeliest to have forgotten they left on — a
few words in a box rather than a chip they can see — so putting it behind
the disclosure would be the failure `FilterBar.tsx` is written against, in
its worst form. It is debounced at 300ms because each commit is a new
`filterKey`, which discards every loaded page and refetches from the top;
per keystroke that is eight requests and eight thrown-away feeds to type
one word. Its committed value and its typed value are separate state for
the same reason, and the effect that resynchronises them compares against
what the box itself last committed — echoing its own commit back into the
input would reset the caret mid-word for anyone still typing.

**Everything the new dimension touched, the type checker found.** Adding
`query` to `FeedFilters` failed the build at fourteen call sites across
three test files, which is the argument for the field being required
rather than optional.

<a id="per-user-api-tokens"></a>
## 2026-09-03 — Per-user API tokens

**A new table and one revision, deliberately.** `api_tokens`, one model
class, one enum, one Alembic revision. AGENTS.md forbids generating a
revision *without meaning to* rather than generating one, and this is the
distinction it draws: the feature genuinely needs a table, and folding it
into `sessions` would have meant a nullable scope and a nullable expiry on
the busiest table in the authentication path. The revision was
autogenerated and then hand-corrected the same way the initial one was —
autogenerate emitted SQLite's `(CURRENT_TIMESTAMP)` literal for the
timestamp defaults and wrapped the index creation in `batch_alter_table`,
which is a SQLite workaround with nothing to work around on a table being
created in the same migration.

**Scope enforcement went in middleware, and that was the decision the rest
followed from.** The rule is "a read-only token may not use a mutating
method", which is the same shape of rule CSRF is: it has to hold on every
route including ones nobody has written yet. `csrf_middleware.py` already
records why that means middleware rather than a dependency, and repeating
the argument would have been the wrong kind of consistency. The
consequence is that `get_current_user`'s signature did not change at all —
the credential arrives through `request`, which was already a parameter —
so nothing depending on `CurrentUser` was edited and `authed_client` still
overrides it the same way.

**CSRF needed no code change, which was the answer rather than a shortcut.**
`CSRFMiddleware` already fires exactly when the session cookie is present,
and a bearer request has none. What was missing was the reason that is
*exact* rather than incidental, and it is a rule in the new middleware:
it declines to bearer-authenticate any request carrying the session
cookie. So "cookie present" and "the cookie is what authenticates" are one
condition across both files, and adding an `Authorization` header to a
browser request is ignored rather than a way past the check. The
both-credentials case is pinned by a test where the cookie is user A's and
the token is user B's, both live and both allow-listed: the answer names
A.

**Two decisions worth arguing with, and neither is forced.**
`/api/v1/me/tokens` refuses a bearer credential, so a leaked full-access
token cannot mint a replacement before its owner revokes it — that is what
makes revocation end the access rather than inconvenience it, and it is
one router dependency to delete if the trade is judged wrong. And no rate
limiter was added on failed token authentication: the credential is 256
bits, so guessing is not the threat, and a refusal costs the same indexed
lookup a refused session cookie costs on a path that has never had a
limiter either. Limiting only the new path would be uneven cover dressed
as a control. ROADMAP.md carries the version worth building, which covers
both credential paths at once.

**Fourteen mutations, one at a time, each with a control.** Scope removed;
the allow-list check removed; CSRF exempted on the header instead of the
cookie; CSRF enforced unconditionally; revoked and expired tokens
admitted; the raw value stored instead of its digest; the router
dependency dropped; a mutating route added that the scope table did not
name; the token handed to the logger; `last_used_at` never written;
another user's tokens listed and revoked; and the migration's `downgrade`
made a `pass`. Every one turned its guard red while a control test stayed
green — the second half being the part that distinguishes "the guard
failed" from "the suite broke".

**One of those guards was written wrong first, in exactly the shape
AGENTS.md warns about.** The test that asserts the read-only refusal covers
every mutating route builds its list by asking the application, and the
first version walked `app.routes` looking for `APIRoute`. Recent FastAPI
nests included routers behind `_IncludedRouter`, so the traversal found
none, and the comparison would have passed vacuously against an empty set
— "what does this say when its subject is empty?", answered by the wrong
half. It reads the published schema now, and asserts the set is non-empty
before comparing it.

**The frontend has its first mounted screen.** `ApiTokensSection` is the one
component in this client that handles a credential, so it is the one worth
rendering in a test rather than only compiling. Both halves of the central
claim are asserted against the DOM: the value appears once, and it is gone
after dismissal. The test spent its first twenty minutes rendering
"Loading…" for ever, which is a failure mode with no error attached — the
cause is recorded in `src/api/client.test.ts` already and is worth
restating here, because it will happen again: `createClient` destructures
`globalThis.fetch` when `api/client.ts` is *evaluated*, so a `vi.stubGlobal`
beside a static import arrives too late and every request goes to the real
one. `vi.resetModules()` and a dynamic import are what fix it.

**Review caught a claim that was false, and it was mine.** The model said
the database refused a scope it did not know. It did not:
`Enum(native_enum=False)` emits no CHECK constraint of its own —
`create_constraint` has defaulted to False since SQLAlchemy 1.4 — so the
column was a bare `VARCHAR(16)` on both engines, and a restore or a
hand-written `UPDATE` storing `'admin'` would have surfaced as a
`LookupError` out of the authentication path on the next request that
presented the token. This is the shape the "green check" rule warns
about arriving through a different door: not a guard that could not
fail, but a property asserted in prose with nothing enforcing it, next
to a test that looked like it covered the case and was testing Pydantic.
Three tests now, because there are three schemas that can drift — the
migration, `create_all`, and PostgreSQL — each doing a valid insert
first, and all three watched failing with the constraint removed.

**Regenerating the contract after that fix turned up a second one.**
Pydantic publishes a class docstring as the component's `description`,
so the reasoning about SQLAlchemy's `create_constraint` default was
being served to API clients as the documentation of `ApiTokenScope`.
`app/api/v1/schemas/feed.py` already records the precedent for
`ReadFilter` and I had not applied it to an enum in `models.py`:
reasoning in comments, and a docstring written for whoever reads the
schema. Worth knowing that `openapi.json` is a place internal prose can
escape to, and that nothing would have said so.

**Verified.** The full gate; the PostgreSQL suite against a throwaway
`postgres:18`, with the migration stepped one revision at a time in both
directions so a defect in either `downgrade` could not be masked by the
other; Semgrep's local DOM-sink rules over the tracked frontend, with a
canary to prove the run was not empty; the mermaid diagrams rendered and
looked at rather than only parsed; and the README's `curl` example run
against a live server with a real token, along with the read-only refusal,
the token-management refusal, and the unknown-token 401.

## 2026-09-02 — Locking the mermaid parser, and changing my mind about it

**Branch protection caught up in the same branch.** `Mermaid diagrams parse`
is now the ninth required context on `main`. Verified the way that section
says to — set-differencing the required contexts against the check-runs the
repository actually reports, empty in the direction that matters — rather than
by reading the rule back. The `(not yet required)` marker the table carried in
the interval is gone, which is what the note next to it asked for; a marker
that outlives its condition is the same class of stale as the claim it was
guarding against.

**`.github/scripts/package.json` and a committed lockfile; the gate runs
`npm ci`.** The first version installed `mermaid` and `happy-dom` ephemerally
at exact versions, on the `uvx semgrep==` precedent in `ci.yml`. Review said
that leaves the transitive graph unpinned, which is true — the script imports
and executes that code — and the counter-argument, that this repository has
already accepted the same trade for semgrep, is a precedent rather than a
reason.

**What actually settled it was not the security argument.** It is that a
`package.json` puts these under Renovate's ordinary npm manager, which let the
custom regex manager go. A regex that matches nothing looks exactly like a
regex with nothing to do — the manager would have gone quiet the moment
someone reformatted the workflow line, and nothing would have said so. Trading
a silent-failure mode for 47KB of lockfile is a good trade on its own; the
reproducible dependency graph is the bonus.

**Both halves were exercised.** `npm ci` from a clean tree installs 122
packages and the gate passes. Desynchronising the manifest from the lockfile
makes it exit 1 naming the package — `lock file's mermaid@11.17.2 does not
satisfy mermaid@11.17.1` — so forgetting to run `npm install` after editing
the manifest is loud rather than silently resolving something else. Every one
of the 122 locked entries carries a pinned version and an integrity hash,
checked rather than assumed. And before deleting the custom manager, the two
that remain were run against the tree to confirm they still match seven and
one thing respectively; a manager matching nothing is the failure this whole
change is about.

**What did not change:** `--ignore-scripts` stays, the job still checks out
with `persist-credentials: false`, and `.github/scripts/node_modules` is
already covered by the gitignore. happy-dom is now pinned in two manifests —
here and in the frontend. They are not required to agree and nothing breaks if
they drift; reusing it was always about not vetting a second DOM
implementation, and the comment now says that rather than implying the
versions are coupled.

## 2026-09-02 — The review found the fence bug, and it was in both scripts

**A closing fence carries no info string, and neither checker knew it.**
CodeRabbit flagged it on the new `check-mermaid.mjs`; verifying the finding
turned up the identical omission in `check-doc-links.py`, which has been in
the tree since that script was written and is a **false pass in a required
status check**.

The mechanism is the same in both. A line like ```` ```markdown ```` inside a
```` ``` ````-opened block reads as a close, so every fence after it pairs one
out of step: content becomes prose and prose becomes content. For the mermaid
gate that meant a plainly invalid diagram was skipped and the run reported
green. For the link checker it meant a link to a file that does not exist was
never reported. Both were probed, both did the wrong thing, both now do the
right one.

**Reachability is low and that is not the point.** Producing the state needs a
```` ``` ````-opened block containing a ```` ```lang ```` line, which is
malformed markdown for what the author meant — they would have written
```` ```` ````. Nobody has done it. But the failure is silent in the direction
this repository keeps getting hurt in, the fix is one condition, and two
scripts implementing the same rule differently is worse than either.

`tests/test_doc_links.py` covers it now, and the test was made to fail against
the unfixed script before it was believed. The mermaid side has no test file
of its own; its probe was run by hand and is described in the pull request.

**Also from the review, and also correct:** the changelog claimed Mermaid 11
is "the renderer GitHub uses". GitHub does not publish the version it renders
with. The claim is gone, and what replaces it is the fact that matters — the
pin is *approximately* GitHub's grammar, the gap can only be seen by putting a
fenced `info` block on github.com and reading what it renders, and a diagram
newer than whatever GitHub runs would pass here and still render as a red box.
An unsupported claim, in a file arguing that unsupported claims are the
problem.

## 2026-09-02 — A gate for the diagrams, and what it deliberately does not check

**`check-mermaid.mjs`, run by the `Docs` workflow.** Nine diagrams landed with
nothing stopping the tenth from being unparseable, and the failure mode is
unusually bad for a documentation defect: GitHub renders a rejected block as a
red box reading "Unable to render rich display", in place of the picture, on
the file most likely to be opened first. The diff shows source, and rejected
Mermaid reads exactly like accepted Mermaid, so review does not catch it
either.

**Two questions from the green-check rule, answered in the script rather than
in a comment.**

*What does it say when its subject is missing or empty?* It fails. A
repository with no diagrams and an extractor that has stopped finding them
produce identical output, so zero blocks is an error with a message saying
which of the two to go and check. If the diagrams are ever all deleted, the
honest response is deleting the check, not softening it.

*Would it still pass if what it protects were reverted?* The script proves the
parser rejects things **in this environment** before believing that it
accepted anything: a known-good diagram must parse and a known-bad one must
not, or it exits 2 having said nothing about the corpus. Both directions were
made to fire on purpose before this was believed.

That second guard is not decorative, and the reason is worth writing down.
**Mermaid needs a DOM to parse** — DOMPurify is loaded at parse time and
throws `DOMPurify.addHook is not a function` without a `window`. Run it
without one and it does not fail cleanly: seven of the nine diagrams error and
two parse anyway. So a botched environment reads as seven broken diagrams,
which is a plausible-looking result that sends the reader to the wrong place
entirely. `happy-dom` rather than `jsdom` because `frontend/package.json`
already pins happy-dom at 20.12.2 for its two Vitest files that need a
document, and vetting a second DOM implementation to lint documentation is not
a trade worth making.

**Installed ephemerally, pinned, and tracked.** `npm install --prefix
.github/scripts --no-save mermaid@11.17.2 happy-dom@20.12.2`, on the same
reasoning as `uvx semgrep==` in `ci.yml`: a linter for the documentation has
no business in `uv.lock`, in the client's lockfile, or in the image. Renovate
finds npm dependencies through `package.json` files and there deliberately is
not one, so a custom manager matches the two `name@version` strings in the
workflow — and it was verified by running the regex over the workflows and
asserting it matched exactly two things, rather than by reading it and
agreeing with it.

**The gap this leaves is larger than the gate.** All nine diagrams parsed on
the first attempt and four were still wrong; one had the layout engine draw an
edge between two services that never talk to each other. A syntax check cannot
see that, and saying so in `CONTRIBUTING.md` next to the check is the only
honest way to ship it — otherwise the green tick starts meaning "the diagrams
are fine", which is the failure this repository keeps finding under new names.

**Not in this change: branch protection.** The required set is a GitHub
setting, not a file, so the ninth context has to be written with `gh api`
after the job has reported on a pull request. `CONTRIBUTING.md` now lists nine
and carries the updated command; until it is run, the job reports without
being required, and the table says so.

## 2026-09-02 — The architecture, drawn rather than described

**Nine Mermaid diagrams in a new `ARCHITECTURE.md`.** The reasoning behind
this system is unusually well written down and unusually badly located: it
lives in module docstrings — `urlguard.py` on the eight checks and their
order, `locks.py` on why the lock is per source, `pagination.py` on why the
cursor carries an id, `csrf_middleware.py` on why the check moved out of
`Depends` — which makes it excellent reference material and no help at all to
someone asking what this is. The README's ASCII topology was the only picture
in the repository.

**Drawn from the code, not from the README.** Each diagram was built by
reading the module it describes and the unit files it deploys as. Worth
recording: the ingest diagram
shows four distinct failure edges converging on `record_failure`, which is the
per-source isolation property as a shape rather than as a sentence, and the
guard diagram's staircase — every refusal leaving to the same node — is the
one that makes "the checks are ordered cheapest and most decisive first"
legible at a glance.

**A diagram that parses is not a diagram that reads, and the difference cost
four rewrites.** All nine were checked against a pinned Mermaid 11.17.2 and
then rendered to PNG and looked at. Parsing caught nothing; looking
caught four:

- the topology diagram put the two external services side by side and routed
  the app-to-GitHub edge straight through the feed-origins box, so the render
  showed an arrow **between two services that never talk to each other** —
  a false statement produced entirely by the layout engine;
- the source-health state diagram's self-loop labels landed on top of the
  transition labels, leaving overlapping text;
- the request-path and topology diagrams were both tall enough to need
  scrolling for no reason, because long node labels inflate the shapes.

The fixes were the obvious ones once seen — merge the two external nodes,
move the back-off arithmetic from edge labels into notes, and cut label text
that the prose already carries. None of them would have been found by any
check that only asks whether the source is valid, which is the same shape as
the six green checks in `AGENTS.md` that verified nothing: the guard answered
a real question, just not the one it was being relied on for.

**Ends with the table that should have existed already.** One row per property
this service claims, naming the single place that makes it true, and two
properties deliberately left out of it — the backup timer's overnight
catch-up and the fetcher's accept-a-redirect branch — because nothing verifies
either, and a table that listed them would be the thing it exists to prevent.

## 2026-09-02 — A host with podman, and no container DNS

**`aardvark-dns` is a *Recommends* of Debian's podman package, and a
Recommends is not installed on a host built with
`--no-install-recommends`.** ny01 — Debian 13, podman 5.4.2 — had podman and
netavark and not it. `deploy/scripts/smoke.sh` failed at its first
cross-container step with a SQLAlchemy connection traceback, and the only
clue anywhere was a line podman prints and then carries on past:

```
level=warning msg="aardvark-dns binary not found, container dns will not be enabled"
```

`sudo apt-get install aardvark-dns` fixed it.

**Not a test-harness problem.** Every hop in the deployed stack is by name —
five units on `sre-tab.network` reach the database as `sre-tab-db`, and the
Caddyfile's upstream is `sre-tab-app:8000` — so the same host would have
taken `install.sh --start` to a `sre-tab-migrate.service` failing on
psycopg's "could not translate host name", which reads like a database that
is down rather than a package that was never installed.

**Both halves, because neither is enough on its own.** `deploy/README.md`'s
host preparation now names the two packages and installs them under a
`docs:run` marker, so the throwaway Debian host that executes that document
bootstraps itself instead of being assumed ready — which is why the document
could not have caught this before, having never installed podman either. And
`install.sh --start` refuses, before the timers are enabled, because a note
only helps the reader who reads it, and this deployment's other first-deploy
trap is documented at length and *also* fails closed.

Neither check looks for the binary: Debian installs it under
`/usr/lib/podman`, other distributions under `/usr/libexec/podman`,
`containers.conf` can move it, and it is on `PATH` nowhere. Both ask podman.

**The first version asked with a `--format` template naming the field that
holds the path, and the review of PR #25 was right that it had a hole.** A
template naming a field the local podman does not carry exits non-zero having
reported nothing, which is not distinguishable from aardvark-dns being
absent. That version warned and continued in that case, reasoning that
refusing would be deciding on evidence it did not have — true, and beside the
point, because continuing is the green check that checks nothing, and this
repository has six of those in its history for a reason. Both horns are real,
which is the signal that the state itself was the mistake. `--format json`
and a substring has no third state: either the string is in the document or
it is not, and no podman at all is the empty document, which refuses like any
other host that cannot resolve a container name. It also settled a question
this development host could not answer, having no podman to run the template
against.

Present, absent, and a podman that will not answer were each run against a
stubbed engine, in both scripts, before either was believed — as was
`smoke.sh`'s Docker path, which has no aardvark-dns to be missing.

## 2026-09-01 — The review's remaining findings, filed

A production-readiness review of the tree and of the repository's own
metadata ran today, and its findings are in [ROADMAP.md](ROADMAP.md) rather
than in the conversation that produced them. Five existing entries gained
what was measured against them: the least-privilege cutover ranked first of
everything found, `insert_ignore` as the cheap close for `upsert_user`, the
`OnFailure=` timer's shape and why `/healthz` calls a failing source healthy
on purpose, the `.sha256` sidecars that leave only the off-host copy
missing, and the templates entry widened to no topics, no homepage, and no
social preview. Ten are new: release hygiene, the `>=3.12` floor CI stopped
testing today, a setuid inventory counted on the 3.12 base image, and seven
under Product from a `compose.yaml` to `/metrics`.

**Filing is the point.** The security section already argues that a finding
living only in a worklog gets re-reported by the next review; one living
only in a chat transcript is worse, because it is re-discovered at full
price by somebody with no way to know it was ever found.

One claim was corrected rather than copied across: the review had `smoke.sh`
bringing the stack up under Docker in CI. It is engine-agnostic, CI runs it
under podman, and `CONTAINER_ENGINE=docker` is the documented developer path.

## 2026-09-01 — Test on the interpreter we ship

**A Renovate PR sat red for two weeks, and not for the reason it looked.**
PR #2 raised `python-version:` in five setup-python steps to 3.14 and left
`.python-version` on 3.12. uv honours `.python-version`, so the 3.14 that
setup-python had just installed was never used; finding no 3.12 on the
toolcache path, uv fell back to the runner's system interpreter. Run
33514960524, job "Format, lint, types, security, tests":

```
Successfully set up CPython (3.14.7)
Using CPython 3.12.3 interpreter at: /usr/bin/python3.12
```

The PostgreSQL job's pytest header in the same run agrees — `platform linux
-- Python 3.12.3, pytest-9.1.1, pluggy-1.6.0` — and on `main`, run
33514847567, uv reports `Using CPython 3.12.14 interpreter at:
/opt/hostedtoolcache/Python/3.12.14/x64/bin/python3.12`. So the two failing
urlguard cases were never evidence about 3.14. They were Ubuntu 24.04's
CPython 3.12.3, reached by accident, and what separates it from 3.12.14 is
which of the `ipaddress` mapped-address delegations had been backported.

**The failure was reproduced before the fix was believed, and not on the
interpreter everyone assumed.** Measured here: on 3.12.13, 3.14.0, and
3.14.7 alike, every IPv6 predicate delegates to `ipv4_mapped`, and the
unmodified suite passes on 3.14.7 — 108 passed. The divergence only appears
on a build that delegates `is_private`/`is_global` but not `is_loopback`,
and whose `is_reserved` still catches `::/8`; simulating exactly that by
un-delegating those two properties produces `assert 'private' ==
'loopback'` and `assert 'reserved' == 'blocked-range'` — the two labels the
CI run reported, on 3.12.13 and 3.14.7 both, 2 failed and 106 passed before
the change and 110 passed after. That the interpreter with that combination
is Ubuntu's 3.12.3 is inferred from the log lines above, not measured here:
this machine has no such build.

**The rule lives in one place now.** `classify_address` unwraps an
IPv4-mapped address at the top and returns `classify_address(mapped) or
"blocked-range"`, the `or` standing in for the `::ffff:0:0/96` entry the
loop below would otherwise have reached — so a mapped literal carrying a
routable IPv4 is still refused, and the reason is the embedded address's,
whatever the interpreter thinks of the mapped form. That made the
`ipv4_mapped` branch of `_embedded_addresses` unreachable; it had in fact
been dead on every interpreter, because that blocked entry already meant
`classify_address` never returned `None` for a mapped address. It is gone,
so nothing is classified twice. The tests gained `::ffff:10.0.0.1` and
`::ffff:169.254.169.254`, the first cases pinning an exact reason rather
than merely a refusal, and the comment that credited the behaviour to
`ipaddress` now states the guard's own rule.

**The interpreter moves to 3.14, and the next bump is a decision rather
than a Monday.** `.python-version` and both Containerfile stages agree on
`python:3.14-slim-trixie`, pinned to the manifest-list digest
`sha256:656d12e7…` — checked against the registry as a manifest list rather
than a per-architecture one, which is what keeps an arm64 workstation and an
amd64 runner on the same base. `requires-python` stays `>=3.12`: it is the
floor the code supports, not the version under test, and `uv.lock` is
universal over both.

**The workflows no longer name a version at all.** All five setup-python
steps take `python-version-file: .python-version`, so what setup-python
installs is by construction what uv selects. That closes the class rather
than the instance: the previous arrangement failed silently *because* two
files could disagree, and a fix that only corrected today's value would
leave the same trap for whoever next edits one of them. The docs.yml comment
about matching ci.yml is now about action digests, which are still
duplicated deliberately.

**`groupSlug` on the new Renovate rule is not redundant, and the reason is
easy to miss.** Package rules merge field by field, so a minor interpreter
bump matches the weekly group's rule as well and would inherit its
`all-minor-patch` slug — which is the branch name. A new `groupName` over an
inherited slug would put the approval-gated update on the weekly group's own
branch, which is most of the way back to the bug. Digest refreshes of the
tag already in use stay in the weekly group: a rebuilt base image, usually
carrying security fixes, is not a different interpreter.

**The trade-off, stated rather than buried: CI now exercises 3.14 only.**
`requires-python = ">=3.12"` is a declared floor with nothing testing it on
every commit. It was checked once by hand for this change — the full suite
on 3.12.13 in a separate environment — but a claim that holds only until
someone uses a 3.13-or-later syntax is worth either a matrix job or a
narrower `requires-python`, and that is a decision, not an oversight.

## 2026-08-29 — v1.0.0 named, and six deferred items closed

**The release existed and had no name.** The changelog had one section,
`[Unreleased]`, and there were no tags — so a supply chain that signs,
attests, and digest-pins every artefact still could not say which version
was running. `v1.0.0` is tagged at `700bea3`, the completed v1, rather than
at the branch head: merges here are squashed, so a tag on a branch commit
would never become an ancestor of `main`.

**Coverage was configured and unmeasured.** `pytest-cov` installed,
`[tool.coverage.run]` set, and CI running bare `uv run pytest` — the same
family as the six green-but-empty gates AGENTS.md lists, except that here
there was no check at all rather than a check that verified nothing. Floor
at 90 against a measured 94.23%, in `pyproject.toml` so the number sits
with the tool configuration. Made to fail at a temporary 96% first.

**The image-URL asymmetry was the smaller half of what it found.**
Closing it meant one shared host rule for both feed URLs, which is what the
entry asked for. What fell out was that `_looks_like_ip` tested
`all(part.isdigit() …)` — and `"0x7f".isdigit()` is `False`, so
`0x7f.0.0.1` was not recognised as a literal. That check guards
`normalise_item_url` too, so a **canonical URL** pointing at the reader's
own loopback was being accepted and rendered as a link: a live defect in
the item path, reachable without the asymmetry at all. The fix reuses
`urlguard.parse_numeric_ipv4` rather than adding a third decoder — the
first attempt wrote a local copy, justified as "a different problem", which
was true of the callers and false of the parsing that had been duplicated.
Breaking the one body now fails three test files across two modules, which
is what makes the sharing real rather than nominal.

**A mutation test found a hole in its own suite.** The read filter was
mutated to drop the `WHERE` predicate and filter the page in Python after
the `LIMIT` — the wrong implementation the design exists to avoid — and
only *one* test failed. Ids came back complete and correctly ordered; only
page *sizes* went ragged, and nothing asserted on those. Adding
`_assert_pages_are_full` to ten parametrised walks took the same mutation
to eleven failures. The suite would have certified a broken implementation.

**`read_state` is an enum, not a nullable boolean.** Three states, and a
nullable boolean spells one as *absent* and another as *false* — the
distinction then lives in whether a parameter is present rather than in its
value, which is invisible in a URL a user can read or share. No schema
change: `user_read_items` has existed since Phase 0.

Making `hasOverride` count the new dimension then lit up "Save as my
default" for a read-state-only filter, which would have sent an empty patch
and reported success having stored nothing — the same shape as the
`saveAsDefault` inversion already on the roadmap, caught before shipping.
Split out as `hasSavableOverride` rather than by adding a preferences
column nobody asked for.

**Sessions grow at the rate users open the app.** Not the rate they log
out: sign-in rotates, revoking the previous row and inserting a new one.
Expired-and-never-revoked rows are swept immediately; revoked rows are held
seven days, because `revoked_at` is the only trace a logout or rotation
happened. A row both revoked *and* expired is held by the grace window, not
taken by the expiry branch — verified end to end against a real migrated
database, six seeded sessions, exactly the right three deleted.

**`install.sh` staged timers it never enabled.** The `*.timer` glob copied
each one in and `systemctl enable --now` then named the backup explicitly,
so the sweep's timer would have been installed and silently never fired.
Found while adding the fourth unit, and it would have applied to any timer
added since the first.

**The database roles exist and nothing uses them.** Three roles, verified
against a real `postgres:18-trixie` rather than reasoned about, because the
whole finding turns on one claim: `COPY … TO PROGRAM` is refused for all
three, the DDL role included. Two things that would otherwise have been
learned in production — `pg_dump` needs `SELECT` on *sequences*, without
which it fails outright rather than producing a subtly wrong dump; and
`ALTER DEFAULT PRIVILEGES` must say `FOR ROLE sretab_migrate`, because
default privileges attach to the role that creates an object rather than to
whoever runs the `ALTER`. `restore.sh` does `DROP`/`CREATE DATABASE`, which
none of the three can do, and `smoke.sh` exercises only the superuser and
would pass through a reverted cutover — both named in ROLES.md rather than
guessed at.

**Keyboard navigation uses real focus.** Roving `tabindex` with `.focus()`
actually called, so the browser scrolls, screen readers announce, and
`:focus-visible` applies — a parallel "selected index" rendered in CSS
looks correct to a sighted mouse user and does not exist for assistive
technology. `shiftKey` is deliberately outside the modifier guard: `?` is
Shift+/ on most layouts, so "ignore anything with a modifier" would have
silently removed the help overlay's own key.

**Parallel agents, disjoint paths.** Seven ran against one worktree with
file ownership assigned up front and instructions to run only their own
area's tests and to report rather than fix anything outside it. That
surfaced three cross-boundary findings — the stale `ci.yml` comment, an
`E501` in another agent's file, and a fourth `DATABASE_URL` consumer that
existed only because another agent had just added it — none of which any
single agent could have seen alone.

## 2026-08-28 — Anchors declared rather than computed

The `Docs` link check verified half of what a link is. It confirmed the file
existed and stripped the fragment, with a comment saying fragments were not
checkable without parsing headings. That comment was true about the *method*
and wrong about the *conclusion*: parsing headings is five lines, and the
actual work is the slug rule.

**Which is where this got interesting.** GitHub's heading anchors come from
an algorithm that is not a documented contract, and the obvious
reimplementation is wrong. Measured against GitHub's own render of this
repository, `## 2026-08-17 — Phase 0 foundation` is served as
`#2026-08-17--phase-0-foundation` — the em-dash is stripped and each space
around it becomes its own hyphen, because whitespace is replaced one-for-one
rather than collapsed. The version of this checker written first collapsed
whitespace. It agreed with all five anchors then in the tree, which is the
only reason it looked right: every one of them pointed at a
punctuation-free heading. Every WORKLOG.md heading would have broken it, and
it would have broken by *agreeing with a wrong link* — a false pass, on a
gate whose whole job is catching a silent failure.

So the fragment is not computed. It is declared:

    <a id="branch-protection"></a>
    ## Branch protection

Column zero, its own line, unique within the file, and the check is an exact
string match against something this repository owns. No third-party
algorithm anywhere in it. The shape is fixed so that abandoning the
convention costs one `sed`, which is the property that made it worth adopting
rather than merely correct.

Two things fall out for free. GitHub still emits its generated heading
anchors and rewrites a declared id into the same `user-content-` namespace,
so adding these broke no existing link — verified against the live render.
And a declared id survives its heading being reworded, which matters here
specifically: every roadmap entry that lands gets its heading rewritten, and
every such rewrite currently invalidates inbound links from commit messages,
issues, and pull requests, none of which would ever report it.

**The checker found a real defect on its first run, in the document that
introduces it.** The worked example in CONTRIBUTING.md declares
`<a id="branch-protection"></a>` inside a fenced block, which collided with
the real one twelve lines above. Fenced content is an example of the
convention, not a use of it, and the same reasoning turned out to apply to
inline code spans — a backticked `[label](path.md)` is showing syntax, and
checking it produces a failure the author cannot fix without rewriting the
sentence. Both are now skipped.

**The gate is tested, because a gate that cannot go red is decoration.**
`tests/test_doc_links.py` drives the script against a throwaway git
repository through all six behaviours: unknown fragment, missing file,
duplicate id, an indented anchor not counting as a declaration, fenced and
inline examples being ignored, and parent-relative paths resolving. Then the
implementation was mutated three ways to confirm the tests notice — dropping
fence handling, dropping the fragment check, and loosening the column-zero
constraint.

Worth recording that the third mutation appeared to survive, which read
exactly like a test gap and was nothing of the sort: the shell quoting in the
mutation command had mangled the substitution, so the file was unchanged and
the tests were right to pass. Applied properly, it fails. The near-miss is
the point — "the test did not catch my mutation" and "my mutation did not
happen" look identical from the outside, and only one of them is a finding.

The convention is recorded in CONTRIBUTING.md with the reasoning and in
AGENTS.md as a standing rule, since the failure it prevents is one an agent
adding a cross-reference would otherwise walk straight into.

**Review found two more, and one of them was already live.** Both bots
raised the same pair independently, and both were right.

The fence handling toggled on any line starting with three backticks. That
is not what a fence is. CONTRIBUTING.md documents the `docs:run` marker
inside a ````-delimited block containing two ``` blocks — and against that
block the parser was reading `uv sync` and the uvicorn command as *prose*.
It recovered by luck, the toggles being even, so nothing downstream
desynchronised and nothing failed; a link or an anchor inside that example
would have been misread. The other half of the same defect is worse: an
indented ``` is an indented code block rather than a fence, and treating it
as one leaves the parser inside a block that never closes, silently skipping
every line after it. That is a false pass, and on this gate specifically.
Fences now track the opening marker's character and length and close only on
a compatible one, which is what CommonMark actually specifies.

The second was adjacency. The convention says the anchor sits immediately
above its heading and CONTRIBUTING.md claimed the script enforced "all of
it", which was not true — any `^<a id="…">` line counted, wherever it sat.
That matters because a detached anchor still *works*: the browser scrolls to
wherever it is. So when a heading moves and the anchor is left behind, every
link to it keeps resolving and starts pointing at the wrong content, with
nothing to report. That is the exact failure this convention exists to
prevent, reappearing one level up — the same shape as the roadmap's recurring
lesson that a limit bounds the quantity it counts and nothing else. A
declaration is now only a declaration if a heading is on the next physical
line, and the claim in CONTRIBUTING.md is true as written.

Both fixes have regression tests, and both were mutation-tested: reverting
to the naive toggle fails the two fence tests, and removing the adjacency
check fails the detached-anchor test.

## 2026-08-28 — Filing the deferred findings, and a gate that runs without a diff

No behaviour changed. This is bookkeeping, and the kind that stops being
bookkeeping the moment someone new reads the repository.

**The five absorbed security findings now live in the roadmap.** They were
recorded in the 18 August entry below and nowhere else, which is the wrong
place for them: a worklog entry is a record of a decision at a moment, and
these are standing conditions. The cost of leaving them there is paid twice
— the next reviewer re-reports them, and the assumption each one rests on
stays invisible, because nothing in `app/` says "this is acceptable because
there are three operators". Each is now filed under its own heading in
ROADMAP.md with the assumption that holds it open stated next to it, and
the section says plainly which event invalidates which item.

Two of the five were sharpened by re-reading the code rather than the
review. `upsert_user`'s race cannot produce a duplicate — `users.github_id`
is `unique=True`, so the loser takes an `IntegrityError` and the symptom is
a 500 on one callback, not two rows. And the superuser finding is not about
a role named `postgres`: `sre-tab-db.container` sets `POSTGRES_USER=sretab`,
which the official image creates *as* the cluster superuser, and the
application, the migration unit, and the backup all share one
`DATABASE_URL`. The precision matters because it is the difference between
a finding an operator can dismiss on sight and one they cannot.

**`failure.sh` and `success.sh` are gone.** They were the shell reproductions
that proved the backup-timer trap bug in d54800d, and they were committed to
the repository root, where they read as part of the deployment. The output
they produced is already quoted in the 18 August entry, which is the durable
form; the scripts themselves were scaffolding.

**Both workflows now run weekly and on demand.** The gate was wired to
`pull_request` and `push` only, which means it reported on the diff and said
nothing about the world. That is the wrong shape for a project that goes
weeks between commits: `audit` fails on a CVE published against a dependency
that was clean at merge time, `container` builds from a base image that
moves, and `Docs` executes a quickstart against software this repository
does not control. None of those needs a commit to break, and all of them
currently break silently until someone next needs to ship.

Two details were not free. The concurrency group is now keyed on
`github.event_name` as well as the ref — without that, a Monday run on
`main` shares a group with a push to `main` and `cancel-in-progress` lets
the timer cancel a publish. And the schedule has a failure mode that lands
precisely when it is most needed: GitHub disables scheduled workflows after
60 days of repository inactivity, by email rather than by failing. Sixty
quiet days turns this off. That is written down in CONTRIBUTING.md rather
than left to be discovered, because the alternative is believing a check is
running when it is not, which is the same class of mistake as the green
Semgrep gate that had scanned nothing.

No job `name:` changed, so the eight required status checks are untouched —
the trap CONTRIBUTING.md documents at length.

**And the filing itself overstated one of the five, which review caught.**
The superuser entry said `COPY … PROGRAM` gives "command execution on the
database host". It does not. `COPY … PROGRAM` runs under the postmaster, and
the postmaster is uid 999 inside `sre-tab-db.container` — `ReadOnly=true`,
`DropCapability=all` bar the five the entrypoint's chown needs, no published
port, reachable only from `sre-tab.network`. The blast radius is that
container, its data volume, and the internal network; the host needs an
escape this deployment does not provide. Corrected, with the bound stated
from the unit file rather than assumed, and with one honest gap left open:
`NoNewPrivileges` is unset on this unit alone, so whether uid 999 can regain
root *inside* the container is untested.

Worth recording that the wrong number came from carrying the review's
framing forward instead of re-deriving it — the same failure mode the
18 August entry congratulates itself for avoiding on the traceback finding,
two paragraphs after doing it here. AGENTS.md's rule is that a claim with no
measurement behind it is unsupported whoever wrote it, and that applies to a
severity as much as to a benchmark. An overstated finding is not a safe
error in the cautious direction: it distorts what gets fixed first, and it
teaches the reader to discount the next one.

**One stale claim in the README, found while checking the rest.** "Known
gaps" said nothing covered the feed or the filters, which stopped being true
when the 73 filter and volume tests landed. Corrected to name what is
actually uncovered — `src/api/client.ts`, `usePagedResource`, and every
component and route, all of which need a DOM and a mocked `fetch`.

## 2026-08-18 — An external review, measured rather than believed

Codex reviewed the tree and returned three High findings, twelve Medium,
and four lower. Every one was checked against the code and against what
this deployment actually is — single instance, three allow-listed
operators, an operator-curated source catalogue with no route that adds a
feed. Most of the review survives that check. Two claims did not, and one
finding turned out to be considerably worse than it was filed as.

**The reused `HTTPException` is not a leak, it is an unauthenticated
denial of service.** `app/api/deps.py` and `app/api/v1/auth.py` each held
a module-global exception instance and raised it on every failure. Python
appends a frame to `__traceback__` on each raise, and the object is a
module global, so nothing ever collects it. The review reported traceback
depths of 9, 18, 27, 36, and 45 across five requests; that reproduces
exactly. What it did not do was carry the number forward:

    2000 unauthenticated 401s
      traceback depth: 18009 frames
      RSS growth:      65.4 MB  (32,719 bytes/request)

Each retained frame pins the `Request`, the raw token, and the
SQLAlchemy `Session`. Against `MemoryMax=768M` that is roughly 23,000
requests to an OOM, on `/api/v1/me`, which needs no credentials and has
no rate limiter — the two limiters cover the auth routes only.
`Restart=always` makes it a crash loop rather than a kill, which is a
distinction worth exactly as much as it sounds.

**Two corrections to how the review framed that one, both in the
direction of precision.** The session tokens retained via `deps.py` are
invalid by construction: `_UNAUTHENTICATED` only raises once resolution
has already failed, so "retains credentials" is not true of that half.
The real credential retention is the other instance — `github_callback`
raises the shared 429 at the top of the function, where `code` and
`state` are already bound, so genuine OAuth codes were being pinned in
frame locals. Narrow, since the failure limiter has to have tripped
first, but it sits directly against the AGENTS.md rule about never
logging OAuth codes, and for the same reason.

**The parser cap does not cap the parser.** `assert_safe_document` parses
the whole document with defusedxml, `feedparser.parse` parses it again,
and only then does `[:MAX_ENTRIES]` apply. A valid RSS document built to
sit just under `source_fetch_max_bytes`:

    feed: 5.24 MB, 91978 entries (MAX_ENTRIES=500)
    RSS peak after parse: +97 MB, 2.27s, kept 500 entries

The review measured 197 MB from a denser document; the ratio is the
finding either way. `refresh_all` is a serial list comprehension, so this
is one hostile or compromised upstream against a 768 MB ceiling.

**DNS resolution sits outside the fetch deadline.** `fetch()` starts a
deadline, then calls `UrlGuard.validate()`, which calls `getaddrinfo()`
with no bound, before anything checks the clock. The review called this
"indefinitely", which is not right — glibc bounds it by `resolv.conf`,
typically ten to forty seconds — but outside a deadline and in front of a
serial loop is enough.

**One finding was simply stale.** "Generated API types have no drift
gate" is answered by the entry two below this one: `tests/test_openapi.py`
compares the committed document against the live schema byte for byte,
and `ci.yml` regenerates `schema.d.ts` and diffs it, with a
`git ls-files --error-unmatch` guard precisely because an untracked file
would otherwise diff clean. That landed in d608291. The review read
`package.json` and stopped there, which is a fair way to be wrong and
still worth recording: a gate that lives in CI is invisible to anyone
reading the package manifest for it.

**What the security model genuinely does absorb**, and which is therefore
filed rather than fixed. The OAuth state cookie can be tossed from a
sibling subdomain, but the exploit needs the attacker's own GitHub ID on
the allow-list, which makes it inert at three operators; `__Host-` is
also not free, since it mandates `Path=/` and would trade the current
`/api/v1/auth` scoping for domain integrity. Feed image URLs get a weaker
check than item URLs — no IP-literal rejection, no dot requirement — and
`img-src https:` lets the browser fetch them, but sources are CLI-curated,
the request is blind, and `referrerPolicy="no-referrer"` is already set.
The application connects as the PostgreSQL superuser, which upgrades an
application compromise to `COPY … PROGRAM`; that one is real and is the
only deferred item with real cost, because role separation touches
migrations, restore, and the smoke test. Unpruned sessions and the
`upsert_user` insert race are both true and both negligible at three
users.

**Fixed here**, in the order the fix is small and the security model
gives nothing back: fresh exceptions per raise, with a regression test
that asserts traceback depth stays flat; the backup timer stopped for the
duration of a restore, which it was not; `|| true` off the setuid strip,
which was the fail-open guarding the thing that stands in for
`NoNewPrivileges`; the tested image carried through to `publish` so the
signed bytes are the bytes that passed the smoke test; the parser bounded
before expansion; DNS bounded by the deadline; HSTS, which was nowhere at
all — not in the middleware, not in the Caddyfile mirror, not in the list
of things `deploy/README.md` tells the outer proxy it must not get wrong;
and the deploy template's allow-list emptied, since it shipped three real
GitHub accounts directly underneath a banner explaining that empty is the
correct fail-closed default.

**The backup-timer fix was itself wrong, and review caught it.** A trap on
`INT`/`TERM` runs its handler and then carries on from where the signal
landed — it does not exit. Sharing one handler with `EXIT`, which is what
the first version did, therefore released the timer and continued
straight into `DROP DATABASE` with the schedule live again, ran the
handler a second time on the way out, and returned 0. Ctrl-C during a
restore was the one input that reopened the window the pause exists to
close, and it reported success while doing it:

    === first version ===        === after ===
    paused timer                 paused timer
    TIMER RESTARTED              TIMER LEFT STOPPED (restore incomplete)
    REACHED DROP DATABASE        exit=130
    TIMER RESTARTED
    exit=0

Fixing that surfaced a second one nobody had reported, and broader: the
`EXIT` trap re-armed the timer on *every* exit, so a failed `pg_restore`
also handed the next scheduled backup an empty database. Releasing the
schedule is now conditional on the restore having been verified, and when
it has not been the timer is left stopped with an instruction rather than
silently — a schedule disabled forever being the other way to get this
wrong. Worth recording that the guard against "a backup of an empty
database" shipped, in its first form, with two paths that produced
exactly that.

**And the parser bound had a hole, found by probing the fix rather than
the original.** Counting nodes bounds memory and says nothing about
time. feedparser is quadratic in the attribute count of a *single*
element, so a document with four elements and 380,000 attributes on one
of them sailed through a ceiling built for a million tiny tags: 20,000
attributes is 0.21 MB and 2.27s, 60,000 is 0.65 MB and 21.3s, and the
5 MiB version ran for minutes. An eighth of a permitted body stopping a
serial refresh cycle for twenty seconds is a better attack than the one
that started this. The streaming gate reaches the same 60,000 attributes
in 0.03s, which is what makes it the right place to refuse them — the
expense is entirely downstream. Capped at 256 per element, far past
anything real, and the 5 MiB bomb now stops in 0.24s.

The general lesson is the one this repository keeps relearning in
different clothes: a limit bounds the quantity it counts and nothing
else. `MAX_ENTRIES` bounded rows and not the parse; the node ceiling
that replaced it bounded allocation and not time. Both looked like
"the parser is bounded" from the outside.

**Then review found a third version of the same mistake, in the same
function.** The counters ran on `end` events, and end events arrive
innermost-first — so a document that only nests produces none at all
until it has stopped descending. 200,000 nested tags is 1.40 MB, inside
every byte limit here, and the first `end` arrived after 200,002
`start` events with 57 MB already allocated and the ceiling not
consulted once. Counting moved to `start`, which is also where expat
delivers a tag's attributes, so both counts are now taken at the
earliest point either can be known. The same document is refused in
0.05s.

Three rounds on one function, each fixing a bound that was real and
measured, and each leaving another quantity unbounded. Worth writing
down as the shape rather than the incident: "bounded" is not a property
a parser has, it is a property of one quantity at a time.

**And the DNS fix held the process open at shutdown.** CPython joins
live `ThreadPoolExecutor` workers during interpreter shutdown, so an
abandoned lookup kept the whole process alive until the resolver gave
up: a test file pytest reported as taking 0.25s took **31 seconds** of
wall clock, and in production the same mechanism would have delayed
every SIGTERM arriving while a resolver was wedged — bounding the
request path by leaking the cost onto the shutdown path. A bare daemon
thread is discarded at exit instead, and one per lookup is affordable
because the refresh loop is serial. Same file, 1.1s. The regression test
runs a subprocess and times its exit, because "does the process
actually exit" is the claim and nothing about inspecting the thread
would have said so.

**Two more from the same round, both fair.** The empty allow-list still
shipped three real GitHub IDs in a comment directly above it, which is
an identity somebody pastes into a live deployment without meaning to;
they are placeholders now, and no real account is named in the template
at all. And `release_backup_timer` ended in `|| true` — the same
fail-open this branch removed from the Containerfile, reintroduced by
me four files away. A restore would have reported success over a host
whose backup schedule it had switched off and never switched back on.

## 2026-08-18 — The deploy documents, now executed by CI too

The harness half, after the hand-run below. `docs.yml` gained a
`deploy-procedures` job that runs seven `docs:run` blocks out of
`deploy/README.md` — preparation, configuration, secrets, first start,
verification, network replacement, and an assertion that the recreated
range starts above Caddy's pinned `.20`.

**The roadmap was right that the runner was the expensive part, and
wrong about why — and I was wrong to say it had been wrong.** The entry
said a runner with systemd was the obstacle. `ubuntu-latest` has systemd,
root, and podman a package away, so the job got written and the roadmap
got a line saying the cost had been misplaced. Then the job failed:

    [conmon:e]: Include journald in compilation path to log to systemd journal
    Error: conmon failed: exit status 1
    sre-tab-web.service: Main process exited, code=exited, status=126

Ubuntu's `conmon` is built without journald support, and the three
long-running units set `LogDriver=journald` on purpose — the Operations
section argues for it, because `podman logs` is worth having on those
three. So the stack cannot start on a GitHub runner at all, and nothing
downstream of that was ever going to be tested.

Making it pass would mean overriding `LogDriver` for CI, which is testing
a deployment other than the one that ships. A green gate over the wrong
artefact is worse than no gate — that is the same argument the semgrep
`p/bash` guard exists for — so the job came out and the error text stays
in `docs.yml` where the next person to write it will find it first.

The lesson is narrower than "CI cannot run this": it is that "the
runner has systemd" and "the runner can run these units" are different
claims, and only the first one is easy to check. Closing it needs a
runner whose conmon has journald.

The harness itself is real and stays: seven blocks, exit 0 end to end on
Debian 13 with podman 5.4.2, and the command is in CONTRIBUTING.md. The
other half of the original cost was two documented commands that cannot
run as written — `sudoedit`, and a client secret written as
`/path/to/github-client-secret`.

Both were fixed by naming the input rather than scaffolding around it.
The path became `${GITHUB_CLIENT_SECRET_FILE:?}` — a variable holding a
*path*, so the document's own rule that argv never carries the secret
survives intact — and the configuration section documents the
non-interactive edit next to `sudoedit`, which is what a
configuration-management run does anyway. The test of whether bending a
document toward execution is legitimate is whether the result reads
better to a human, and `/path/to/…` was always a substitution the reader
had to make silently.

**The verification block changed for a reason from the entry below.** It
polled instead of requesting once, because `systemctl` returning is not
the all-clear. The document had been telling an operator to run a check
that fails a good fraction of the time — which is how the deploy-window
finding was made in the first place.

**The harness found something on its first run.**
`create-secrets.sh` refuses when `sre-tab-postgres-password` exists,
because a new password is one the existing database does not have — good
behaviour, and its own usage text said the opposite: "Existing secrets
are replaced." That sentence described the `podman secret create
--replace` call inside the helper rather than what the script does before
reaching it. Corrected.

Then it found the same thing again, about me. Clearing the secrets by
hand and re-running produced a failed migration unit: the regenerated
password did not match a database volume initialised with the old one,
which is precisely the state the guard exists to prevent and which I had
walked around to get a clean run. A genuinely clean host means secrets,
volumes, *and* containers. Recorded on the roadmap, because the next
person to reproduce this will make the same mistake in the same order.

One thing improved in the runner itself: it labelled log groups with the
document's basename, so two different `README.md` files both appeared as
`README.md:58`. It uses the path now.

**And one found by watching a run stall.** `apt-get install podman` in
the container job sat for eight minutes against a normal thirty seconds,
and nothing in `ci.yml` bounded it: not one of its seven jobs set
`timeout-minutes`, while both jobs in `docs.yml` do. GitHub's default is
360 minutes, so a hung network step burns six hours of runner before
anyone gets a red cross — and on a pull request it reads as "still
running" the whole time, which is the same shape as the branch-protection
rule that failed safe by never reporting. All seven now carry a budget:
15 minutes for the fast jobs, 30 for the two that build images.

## 2026-08-17 — The deploy documents, executed on a real host

A second Debian 13 host with podman 5.4.2, and a hand-run of the four
`deploy/README.md` sequences that nothing has ever executed: host
preparation, secrets, first start, and network replacement. Hand-run
rather than harnessed first, on the reasoning that a real host is the
scarce resource and the extraction harness can be written anywhere
afterwards.

**Four of the four procedures are correct as written**, which is worth
saying as plainly as the failures. `install.sh` is idempotent, seeds
`app.env` once and preserves it while replacing everything else,
and creates `/srv/sre-tab/backups` `999:999` mode `0700` — with gid 999
confirmed as `systemd-journal` on the host the claim is about, which is
the whole reason for the mode. `create-secrets.sh` takes the secret on
stdin and the documented invariant holds: the password inside
`sre-tab-database-url` matches `sre-tab-postgres-password`. First start
resolves the ordering correctly from cold. The network-replacement
sequence works including its subtle claim — with the network removed,
`sre-tab-network.service` still reports `active`, which is exactly why
the document says to use `podman network rm` rather than stopping the
unit — and the recreated network puts the range at `.32–.254`, leaving
Caddy's pinned `.20` outside the pool, so the Phase 3 collision fix is
intact. `systemctl --failed` stayed empty throughout, which is the
`NoNewPrivileges` reasoning holding somewhere other than where it was
written.

**The one wrong claim was the deploy window, and the error was in the
mechanism rather than the number.** "A sub-second blip while Caddy
restarts" measured 43.7 seconds. The application was never the slow
part: it stops answering for 0.5s and is serving again 2.8s in.
`Notify=healthy` gates on the image's healthcheck, whose first run comes
one whole interval after start whatever `--start-period` says, and the
interval was 30s — so systemd waited 32s for a unit that was ready in
under three, holding Caddy down behind it because Caddy is ordered after
the application.

The interval had drifted for a structural reason worth recording:
`sre-tab-db.container` has carried `HealthInterval=10s` in its unit all
along, while the application's lives in the image. Two definitions in two
files, and only one of them got tuned. Bringing the image to 10s cuts the
`systemctl` wait from 35.6s to 15.4s, and was verified by building the
image on the host and re-measuring rather than by reasoning about it.

**It did not fix the outage, and that is the more useful finding.**
Total unreachability went only 43.7s → 36.1s, because roughly 20s of it
happens *after* `systemctl` returns — and that portion grew as the
healthcheck wait shrank. During it a TCP connect to the published port is
**black-holed rather than refused**, while Caddy's own log shows it
serving 50ms after its container starts. So it is neither Caddy booting
nor the application: something between the published port and the
container is not carrying traffic yet. Not root-caused, and written down
as unexplained rather than guessed at.

**The obvious follow-up measurement was malformed, and finding that out
improved the finding.** The tail was first written up hedged: polling came
from the host's own loopback, so perhaps an off-host client would not see
it. There are no off-host clients. `sre-tab-web.container` publishes
`127.0.0.1:8080:8080` deliberately, because TLS terminates at the host's
existing proxy — which reaches Caddy over loopback, exactly as the polling
did. The hedge was backwards: nothing insulates users from this, it
reaches them as 502s. Opening the port to test it would have measured a
topology this deployment does not have.

Chasing the mechanism on the host instead was the right spend, and it is
not conntrack, which was the first guess. Two things serve
`127.0.0.1:8080`: netavark's hostport DNAT rule to Caddy's pinned
`10.89.61.20`, and a *reservation* listener podman holds on the same port
so nothing else claims it — `conmon`, in `ss -lntp`. Probing across a
restart walks all three states in order: `refused` while both are gone,
then **accepted and then hung**, then serving. The middle state is the
tail: the reservation listener takes the connection and never forwards
it, because the DNAT rule is not back yet. That is why it reads as
black-holing, and why none of the three services logs anything about it.
Whether the ordering is fixable from the unit files or is podman's to fix
is still open — and since `PublishPort=127.0.0.1:8080:8080` is the same
line orbit-data uses, whatever the answer is applies to both.

The remaining limit is ordinary: a 4-core cloud instance, so the absolute
numbers are that host's.

The operational conclusion survives every one of those caveats, and is
now in the document: a deploy is not over when `systemctl` returns, so
wait for `healthz` rather than the prompt. The documented verification
step run immediately after a restart fails — which is how this was found,
because it failed on me.

One contradiction fell out alongside. The Containerfile's header claimed
`sre-tab.container` sets `HealthCmd=` explicitly and that the deployment
therefore did not depend on the image's `HEALTHCHECK` surviving an
OCI-format build. The unit sets no `HealthCmd=`, deliberately, and its own
comment and CI's both say so. The dependency is total, and the comment
was reassurance pointing the wrong way.

## 2026-08-17 — The contract, gated at both links

The roadmap's cheap version of the static-OpenAPI item: CI asserting the
live schema matches the reviewed committed file. It came out smaller than
the entry costed it and one link larger than the entry described, and both
differences are the interesting part.

**Smaller, because a drift check is not a serving change.** The item was
parked on ownership across three files — `app/main.py` is frozen Phase 0
property, `deploy/Caddyfile` is the only place the served artefact could
be decoupled from the live app, and the committed artefact lives in
`frontend/openapi.json`. The check touched neither of the contentious
two. What the committed document matches the served schema is a property
of the application, so it belongs in the test suite, next to the
assertions about the endpoint table that were already there. No CI wiring
at all for that half.

**One link larger, because there are two committed artefacts, not one.**
`src/api/schema.d.ts` is generated from `openapi.json`, so the contract
reaches the client through a two-step chain, and frontend/README.md held
it together with "regenerate both files in one commit". That sentence was
the entire enforcement mechanism.

The second link is the one worth having. Skip the first regeneration and
the committed document is visibly stale. Skip the second and nothing
looks wrong anywhere: the types stay internally consistent with a
document that has stopped describing the server, so `tsc` passes —
faithfully, against the wrong contract. Neither the typecheck nor the
Python suite could have caught it, because each is correct about the
thing it can see.

Split by toolchain, so each link is checked where the toolchain for it
already exists: `tests/test_openapi.py` for the document, a step in the
`frontend` job for the types. Neither job gained a dependency and no new
job was created — deliberate, a week after learning that protection lives
in GitHub's settings and not in a file anyone reviews.

**Avoiding the protection change entirely was the wrong instinct, though,
and it took saying it out loud to see why.** The job was still called
`Frontend lint, types, tests, build` while doing something the name did
not mention, which is the same least-surprise argument the last three
fixes turned on, pointed at whoever next reads a red cross and tries to
work out what failed. Keeping a stale name to dodge a settings edit
optimises for the person making the change over the person debugging it.

So it is `Frontend lint, types, contract, tests, build` now, and the
required context was updated in the same change, following the procedure
CONTRIBUTING.md was given for exactly this. Order matters and is worth
recording: rename, push, let the new context report, *then* rewrite the
required set. Protection then never names a context that has not
reported, and the only intermediate state is a pull request waiting —
which is the safe direction, and the one the broken rule already proved
the repository survives. Verified afterwards by set-differencing the
required contexts against the reported ones, not by rereading the rule.

Doing that turned up a limitation in the documented verification command
itself. It set-differences the required contexts against the check-runs
on `origin/main`, and while a rename is unmerged `main` has not reported
the new context — so the command lists it and reads exactly like the
failure it exists to detect. Comparing against the pull request's head
instead is empty, which is the true answer; both are now in
CONTRIBUTING.md, along with why the ordering has to be this way round.
Rewriting the rule first would leave the required set naming a check
nothing had ever reported, which is indistinguishable from the broken
rule until CI next runs.

Measured end to end on #5: all eight required contexts reported and
passed under the new name, and the request came back `MERGEABLE`.
`mergeStateStatus` was `UNSTABLE` again, and again it is CodeRabbit
posting a check outside the required set rather than a protection
failure.

Two smaller things fell out. The old name appeared in CONTRIBUTING.md
three times, once as a third copy of the whole context table inside the
narrative about the broken rule; that copy is now a pointer to the table,
because a list repeated three times is two opportunities to drift. And
the rename is annotated in `ci.yml` itself, next to the `name:` — the one
place someone editing it will actually be looking.

Both were green on the first run, which is the outcome to want: the gate
pins a property that is true rather than repairing one that is not.
Mutation-tested on the theme suite's precedent, one per link — a field
added to `HealthResponse` with no regeneration fails the document test
and, tellingly, fails nothing else, because the existing endpoint-table
assertion is about which operations exist and not about their shape; a
regenerated `openapi.json` with stale types fails the CI step. The first
mutation attempt was malformed and worth recording: hand-editing
`schema.d.ts` and then running the check passes, because regeneration
simply overwrites the edit. That is correct behaviour and a bad test of
it — the check is for a stale *input*, not a tampered output.

**Review found two holes in the gate, and one of them was the gate's own
failure mode.** Both bot reviewers independently flagged that `git diff`
reports tracked files only, so absence reads as agreement: delete the
committed `schema.d.ts` and the step regenerates it as an untracked file,
diffs nothing, and goes green — and `tsc` passes too, against the copy
just written, while a clean checkout would have neither. Reproduced
before fixing, and the reproduction is the part worth keeping: the job
went entirely green on a tree that does not build. That is the semgrep
`p/bash` failure again in a different costume — a gate that checked
nothing while looking like coverage — which makes it a poor thing to
have shipped in a change whose entire subject is gates that check
nothing. `git ls-files --error-unmatch` now asserts the file is tracked
before the diff is trusted.

The second is smaller and was my claim rather than my code.
`Path.read_text` applies universal-newline translation, so it decodes a
CRLF file to the same string as an LF one and reports them equal — while
the test, this worklog, and CONTRIBUTING.md all said "byte for byte".
There is no `.gitattributes` pinning line endings here, so a checkout
with `core.autocrlf` is exactly how that arises. Comparing `read_bytes()`
makes the stated property true rather than nearly true. Verified by
rewriting the committed document with CRLF endings and watching the test
fail, which it did not before.

One documentation claim was falsified in passing. CONTRIBUTING.md said
`npm run check` was the local equivalent of the `frontend` job, and it no
longer is: the job now regenerates and diffs, and `check` deliberately
does not, because a command called `check` should not write to the
working tree. Amended rather than papered over, along with the asymmetry
it creates — a response-model change fails locally under `uv run pytest`,
while forgetting `generate:api` is caught only in CI.

The serving change itself stays on the roadmap. It now has a trustworthy
artefact to serve, which is the prerequisite it was actually waiting on.

## 2026-08-17 — Least surprise, applied to two audiences

Three fixes that came out of the filter-model work below, decided by
asking who is surprised and where.

**An empty selection is a step, not a destination.** "Save as my default"
wrote the resolved chip state into preferences, so deselecting every
source and saving stored an empty saved selection — which the server
reads as "no preference, use the instance defaults". Two clicks turned
"show me nothing" into "show me everything", and specifically into the
state `preferences.py`'s default-selection comment exists to argue
against, where general news drowns the low-volume sources the product is
for.

The store has no way to represent "my default is nothing", so the honest
answer was to stop offering it rather than to make it representable. That
was considered — a sentinel, or an explicit "has a selection" flag — and
rejected: a schema change and a server-logic ripple to persist a state
whose only value is as a transient editing step. You clear the chips so
you can pick two, not so you can keep none. The control is disabled while
nothing is selected, with the reason stated in the filter bar; a dead
button with no explanation is its own small surprise.

**A second fault shared the root and is fixed with it.** `saveAsDefault`
wrote *both* dimensions from `effectiveSelection`, which resolves an
un-overridden dimension into the whole catalogue so chips can render.
Writing that back converts "follow the instance" into a pinned snapshot
of today's catalogue, after which a source added later never appears for
that user and nothing says why. It only bites once saved preferences are
empty — which is what the inversion above caused, so the two compounded:
invert, then freeze. The patch now carries only the dimensions the user
actually overrode.

The generalisation is the part worth keeping. `effectiveSelection`
returns a **display** value, lossy by design because it resolves *unset*
into a concrete list for rendering. Persisting a display value into a
store with a different vocabulary is what inverted the meaning. Persist
intent, not appearance.

**The slug question resolved the other way, because the audience is
different.** That surprise belongs to an operator at a terminal:
`sre-tab sources add --slug 'a,b'` succeeded, and the consequence
appeared later, in another component, as a source that lists correctly
and filters to nothing. For a CLI, least surprise means failing at the
point of the mistake — the same trade `validate_feed_url` already makes
one field along, and the same conclusion the SSRF work reached about
config-time validation. So the fix is enforcement at creation rather than
tolerance in the client: `add_source` and `add_topic` refuse anything but
lower-case alphanumerics with single hyphens, reusing the pattern that
already guarded the Medium tag, and `sre-tab status` reports rows that
predate the check and exits non-zero. Existing slugs are reported rather
than migrated, because rewriting one in place breaks every saved
selection naming it.

Writing that down turned up a dialect divergence: `medium_source` capped
the *tag* at 64 characters and then prefixed `medium-`, so a 60-character
tag made a 67-character slug — accepted by SQLite in development and
refused by PostgreSQL, where `String(64)` is real. The composed slug is
checked now, not just the tag.

The client is left fragile on purpose, and the `it.fails` marker stays to
say so. Its comma limitation is contained by a constraint held somewhere
else entirely, and that is exactly the kind of thing a reader needs told
rather than left to infer — which is the mistake the entry below records.

## 2026-08-17 — The filter model under test, and what it exposed

73 Vitest tests over `src/feed/filters.ts` and `src/feed/volume.ts`, the
cheap half of the frontend-coverage item and the half the roadmap said to
take first. It was right about the ordering for the stated reason — both
modules import types only, so they needed no DOM, no request mocking, and
no new dependency — and the suite goes from 114 to 187 tests still running
in under half a second.

The subject is one distinction with three meanings. `null` is "no
override, use my saved selection"; `[]` is "the user deselected
everything". The server completes the set: `_effective_sources` honours an
explicit `[]` verbatim and returns an empty page, but an *empty saved
selection* means the instance defaults, which is everything. So the same
empty array means "nothing" on the request side and "everything" on the
saved side, and which one you get is decided by nothing more visible than
which side of a `??` it sits on.

Mutation-tested rather than merely run, on the theme suite's precedent:
thirteen mutations, each the plausible mistake rather than an arbitrary
one — `selectsNothing` rewritten as a falsy check, an empty selection
serialised as an absent parameter, `filterKey` losing its sort, the
dominance comparison becoming exclusive, the twelve-item floor slipping to
eleven. All thirteen fail the suite.

**Two of those tests were wrong, and review caught it.** They pinned a
comma in a slug being split by the URL, and `filterKey`'s `*` and `+`
sentinels aliasing, as documented assumptions — on the stated grounds that
slugs are kebab-case and so cannot contain either character. That premise
was never checked. It is false: `add_source` validates uniqueness, the
feed URL, and the refresh interval but not the slug's shape, `add_topic`
validates uniqueness alone, and both columns are plain `String(64)` with
no CHECK. The only strict slug pattern in the tree guards the Medium tag
expansion, where the value is interpolated into a feed URL, and says
nothing about the general creation paths.

So both were reachable defects, and the tests had made them expected
results — which would have failed whoever later fixed them. Worth naming
the mechanism, because the repository has been careful about exactly this
elsewhere: the constraint was inferred from what the seeded catalogue
looks like, then written down as though it were enforced. A catalogue
where every slug is kebab-case and a system that requires it are not the
same claim, and only one of them was true.

`filterKey` is fixed — it encodes as JSON, so no slug can alias one
selection onto another's cache entry, which mattered because
`usePagedResource` refetches only when the key changes and an alias
therefore serves the previous filter's items. The comma case is now
`it.fails` asserting the behaviour we want: it records the gap without
pinning the defect, and errors with "expected to fail but passed" the day
someone closes it. Verified by applying the repair and watching the marker
trip. The choice between enforcing a slug format and preserving arbitrary
slugs in the URL is on the roadmap, costed both ways.

**The tests found a live bug they do not fix.** `FilterBar`'s "Save as my
default" writes `effectiveSelection`'s result into preferences, which
carries `[]` across from the override side to the saved side, where it
means the opposite. Deselect every source, save, and the feed goes from
empty to the entire catalogue — the user's "show me nothing" stored as
"show me everything", in two clicks, with no error. Left unfixed
deliberately: disabling the control while `selectsNothing` is the narrow
answer, but what saving an empty selection *ought* to mean is a product
decision, and inventing one inside a testing task is how a defect becomes
a behaviour. It is on the roadmap with the reproduction.

This also became the repository's first pull request, which finally
exercised the corrected branch-protection rule on a real merge path
instead of by set-differencing the required contexts against the reported
ones. All eight reported and passed, and the request came back
`MERGEABLE` — the property the set-difference could only infer. The
excluded `Publish, sign, and attest image` reported as `SKIPPED` rather
than not reporting at all, which rules out the failure mode the broken
rule actually had; whether protection would *accept* a skipped conclusion
is still unmeasured, and can only be measured by taking the risk the
exclusion exists to avoid. `mergeStateStatus` was `UNSTABLE` rather than
`CLEAN`, which turned out to be CodeRabbit posting a non-required check
and not a protection failure — worth knowing before someone reads that
word as a problem.

Two documentation corrections alongside: `CONTRIBUTING.md` carried the
same paragraph about `audit` and `sast` twice, and the roadmap still
listed "make `Docs` a required check" as pending when it had landed inside
the branch-protection rewrite — that write replaced the context list
wholesale, so both of its checks came along and nobody went back to strike
the item.

## 2026-08-17 — Licence, and the notes brought up to date

MIT `LICENSE` added, matching the declaration that had been sitting in
`pyproject.toml` with nothing in the repository to back it. Backfilled the
worklog entries below, which had stopped after Phase 2 while the work did
not, and the changelog entries for the decompression fix, the frontend
suite, the docs workflow, and the theme contrast work.

Worth recording why the backlog happened: five agents were committing in
parallel to one working tree, and `CHANGELOG.md`/`WORKLOG.md` are owned by
nobody in that arrangement, so each agent correctly declined to race for
them. Shared-file ownership needs assigning explicitly, the same way the
code paths were.

## 2026-08-17 — Branch protection was never enforcing anything

The rule was created with the job *keys* from `ci.yml` — `python`,
`postgres`, `audit`, `frontend`, `container`. GitHub keys a required check
on the check-run **context**, which for Actions is the job's `name:`
whenever one is set, and every job here sets one. So all five required
contexts named checks that had never reported and never could.

It failed safe — a pull request waits on a status that never arrives rather
than merging unchecked — but the real checks were not required either, and
80 commits of direct pushes never consulted the rule, so nothing surfaced
it. Now set to the eight reported check-run names, excluding
`Publish, sign, and attest image`, which only runs on push to `main`.
Verified by set-differencing the required contexts against the check-runs
the repository actually reports: empty, in the direction that matters.

The general trap: a job rename is a branch-protection change. Nothing in
the repository can detect it, because protection lives in GitHub's
settings and not in a file anyone reviews.

## 2026-08-17 — Documentation, dark mode, supply chain

Three parallel workstreams after the release-blocking fixes.

- **Supply chain.** Application image digest-pinned with a promotion
  script that refuses to write a digest cosign cannot verify; cosign
  keyless signing, SLSA provenance, and an SPDX SBOM, all bound to the
  digest. Admission verification is *not* possible and the gap is
  measured rather than asserted: podman's `sigstoreSigned.fulcio` policy
  requires `oidcIssuer` **and** `subjectEmail`, and a GitHub Actions
  keyless certificate carries a URI SAN, so the identity cannot be
  expressed. A `{"type":"reject"}` policy on the same repository does
  refuse the pull, which is how we know the machinery works and the
  identity is the blocker.
- **Documentation.** README from 58 to 311 lines, `CONTRIBUTING.md`, and a
  workflow that extracts the quickstart from the README and runs it on a
  clean checkout. Checking the prose found eight things documented and
  wrong, the sharpest being `deploy/README.md`'s claim that the fetcher is
  the only component making outbound requests — the OAuth flow also calls
  GitHub, so an egress policy allowing only feed hosts would have broken
  sign-in.
- **Dark mode.** Verified rather than assumed, and it was not as
  advertised: body text passed everywhere, which is why it read as done,
  while every interactive boundary failed WCAG AA. 114 tests added, then
  mutation-tested by reverting tokens and drifting the palette to confirm
  they fail.

## 2026-08-17 — Phase 3 verification

Four parallel read-only passes over the integrated tree: an adversarial
security review, SAST, an acceptance walk of the v1 criteria, and a
deployment validation on a real Debian 13 host with podman 5.4.2.

The Linux pass is the one that earned its cost. Two release-blockers
existed that no amount of macOS testing would have found, and both trace
to the same root cause — `no_new_privs` blocks the AppArmor profile
transition crun performs on exec, after which AppArmor denies signals
between the resulting profiles. PostgreSQL wedged for the full five-minute
timeout; uvicorn exited 1 on every clean stop. `smoke.sh` already set that
flag, so it *was* under test — it just does not trigger under Docker on
arm64.

Also found there: Caddy's pinned `.20` sat inside the network's dynamic
IPAM pool, so an unrelated restart could hand that address to another
container and leave Caddy in a permanent restart loop; and backup dumps
were group-readable by `systemd-journal`, because gid 999 is `postgres`
inside the postgres image but `systemd-journal` on Debian.

Acceptance measured the feed at 12.7 ms p95 against a 400 ms target, and —
more convincingly than the number — flat from 5,000 to 100,000 items,
which is what proves the keyset pagination rather than the hardware.
`EXPLAIN` confirms the index is used on PostgreSQL in every query shape;
on SQLite it is not, once a filter is present. Recorded rather than fixed:
PostgreSQL is the production engine.

## 2026-08-17 — Phase 1 fan-out

Five agents in parallel on disjoint paths: auth and sessions, ingest and
scheduling, feed and user state, frontend, and build/deploy/CI. Phase 0's
contract — complete models, complete schemas, and `501` stubs so
`openapi.json` was real on day one — is what made that possible; without
it five agents would have invented five incompatible data layers.

Three conflicts were designed out rather than discovered: the Alembic
revision graph (Phase 0 wrote the only migration, Phase 1 wrote none),
`pyproject.toml` (the dependency set was pinned up front, and no agent
ran `uv add`), and the router aggregator (pre-wired to the stubs, so no
agent edited a shared file). One conflict was *not* designed out and had
to be fixed mid-flight: `/me` routes live in one module owned by the auth
agent while the preferences logic belonged to the API agent, resolved with
a frozen service-signature seam committed before either started.

What the parallelism actually cost: agents share one working tree, and
`git commit` takes the whole index, so one agent's staged files landed in
another's commit twice. Pathspec-scoped commits fixed it. Uniform git
authorship also means no commit records *which* agent wrote it, which
later made two agents each credit the other with the same work.

## 2026-08-17 — Phase 3 security remediation

Six reproduced findings from the adversarial review. The SSRF guard and
the address pinning withstood the whole campaign — ~40 redirect `Location`
forms, NAT64/6to4/Teredo, split DNS answer sets, obfuscated literals,
socket-level checks that `Host` and SNI survive to the wire, TOCTOU, XXE
— and cross-user isolation held completely. Neither was touched beyond
the one line noted below.

- **The fetch deadline did not bound the body.** `httpx.Timeout` is
  per-operation and the deadline was only re-checked between redirect
  hops, so a dribbling server was limited by max-bytes ÷ dribble-rate
  rather than by time. Measured at twenty minutes for a "0.3 second"
  fetch. The scheduler ticks sources serially under `max_instances=1`, so
  the cost was every source's refresh, then readiness, then a restart
  loop. `_read_capped` now takes the deadline and re-checks it per chunk.
- **The CSRF token was not bound to the session.** The signature proved
  the server minted the token, not who for — a token minted with no
  session in existence was accepted on another user's session. It now
  commits to `sha256(session_token)`, verified with no extra query. The
  cookie stays script-readable, because it has to be; the binding is what
  adds the security, not secrecy. Rotation falls out for free.
- **`hmac.compare_digest` raises on non-ASCII `str`** rather than
  returning false, and headers arrive latin-1 decoded, so one 0x80-0xff
  byte was an unauthenticated 500. Three call sites, not the two
  reported: the third is `StateStore.consume`, reached with a three-part
  state token. `compare_secret` compares bytes instead. The OAuth variant
  now also reaches the failure limiter it used to crash in front of.
- **Traceback rendering bypassed redaction entirely.** `redact_sensitive`
  ran *before* `dict_tracebacks`, so it inspected an event that did not
  yet contain what it exists to remove — and structlog 26.1.0 defaults
  `show_locals=True`. Latent only because the sole `exc_info` call sites
  are in the scheduler; `code` and `client_secret` are live locals on the
  OAuth path, so the first `log.exception` there would have written both
  in cleartext. Ordering reversed, locals off.
- **`OverflowError` on an absurd cursor integer** answered 500 rather
  than the documented 400.
- **`copy_with` could raise `httpx.InvalidURL` out of the guard**, which
  was classified as `error_class="InvalidURL"` instead of an unsafe
  target. Wrapped — the only change made to `urlguard.py`.

Two hardening items, both wider than reported:

- `validate_feed_url` ran `check_static` once, and `check_static` judges
  IP literals *before* normalising the host. A host can only become an
  obfuscated literal after normalisation, so `https://0x7f.0.0.1./rss`,
  `https://127.1./rss`, `https://0177.1./rss`, and `https://0.0.0.0./rss`
  were all stored at `source add` time and refused hours later at fetch
  time — the exact failure the function exists to prevent. Config-time
  validation is now required to be a fixpoint, which catches the family
  rather than the instance. No SSRF was reachable: `validate` re-judges
  the normalised host as a literal before resolving, and always did.
- `tests/conftest.py` overrides `get_current_user`, so `authed_client`
  never sends a session cookie and `CSRFMiddleware` never fired: the
  whole of `tests/api/` ran with CSRF unenforced. Confirmed by neutering
  `require_csrf` and watching the suite stay green. The override stays —
  it is the right trade for tests about what routes do — and
  `tests/api/test_csrf_enforcement.py` covers one mutating endpoint per
  module against a real session instead.

## 2026-08-17 — Phase 2 integration

- **Scheduler wired.** `create_app` calls `install_scheduler`, so the
  refresh loop starts with the application and `/api/v1/healthz` carries
  its readiness probe. Root test settings disable source refresh;
  without that every test using the `app` fixture would spawn a real
  APScheduler thread and fetch live feeds.
- **One transaction convention**, recorded in AGENTS.md: whoever opens
  the session commits it. The tree had three — routes committing,
  mutation services self-committing, and `preferences` flushing while
  its docstring claimed `get_db` owned the boundary, which it never did.
  Chosen for composability: the OAuth callback already needs four writes
  in one transaction, and a self-committing service cannot be called
  twice in one unit of work.
- **Bookmarked items are never pruned.** A bookmark is an explicit "keep
  this" and must not evaporate on a retention schedule the user never
  set. Needed no DDL — a `NOT EXISTS` predicate on the delete. Read
  marks still cascade; only bookmarks confer immunity, and immunity ends
  when the bookmark does.
- **`source_status`** (revision `29038199b328`): scheduler-written
  refresh state, 1:1 with `sources` and deliberately not columns on it,
  so the operator and the refresh loop never contend and
  `sources.updated_at` keeps its meaning. The in-process registry writes
  through to it, which is what lets a separate CLI process read status,
  and persisting `last_fetched_at` stops a restart treating the whole
  catalogue as due at once.
- Migration verified `upgrade`/`downgrade` on SQLite and on a real
  PostgreSQL 18 (Docker; podman is not installed on this machine),
  against both an empty and a populated database.
- **Seed catalogue and operator CLI** (`sre-tab`, argparse, no new
  dependency): the PLAN catalogue and taxonomy, source and topic
  management, `add-medium-tag`, and a refresh-status view that exits
  non-zero when a source is failing. Feed URLs are validated by the SSRF
  guard's DNS-free half at *add* time.
- **`tests/postgres/`**, opt-in on `SRE_TAB_POSTGRES_URL` and gated in
  CI: `pg_try_advisory_lock` against a live server, the PostgreSQL
  `ON CONFLICT` branches, and the migration on the engine it will
  actually run on.
- **The client-address chain was broken**, and the fix was not where the
  documentation said. Caddy 2.7+ refuses an `X-Forwarded-For` from an
  untrusted peer and *replaces* it, so the outer TLS proxy setting the
  header bought nothing: every request reached uvicorn as one address
  and per-IP rate limiting was global with no symptom. Fixed at both
  ends — `trusted_proxies` in the Caddyfile so Caddy appends, and
  `FORWARDED_ALLOW_IPS` naming both hops so uvicorn's right-to-left walk
  reaches the real client. Verified end to end against real uvicorn and
  real Caddy under Docker.
- `GET /auth/github/callback` no longer 422s on GitHub's user-denial
  redirect; `COOKIE_SECURE` added for plain-http dev on a non-localhost
  host; 429 documented and `frontend/openapi.json` regenerated;
  `ALLOWED_GITHUB_IDS` seeded with the three verified operator IDs and
  documented as the fail-closed trap it is on first deploy.
- `deploy/scripts/smoke.sh` extended: it now asserts the scheduler probe
  is present and on `postgres-advisory`, seeds through the CLI, checks
  the CLI refuses hostile targets, and demonstrates that liveness and
  readiness are different answers by taking the database away.

## 2026-08-17 — Phase 0 foundation

- Repo initialised (`main`), baseline docs, `.gitignore`.
- `uv` project with the complete pinned dependency set; Ruff, mypy, pytest,
  Bandit, and pre-commit configured.
- Settings (`app/settings.py`) and structlog JSON logging with request-ID
  middleware and secret redaction (`app/logging.py`).
- Full ORM layer for all twelve PRD entities, sync SQLAlchemy 2.x, single
  initial Alembic revision; upgrade/downgrade and `alembic check` verified
  on SQLite and on a real PostgreSQL 16 (throwaway Docker container —
  podman is not installed on this machine). The autogenerated revision
  needed hand-editing for dialect neutrality: SQLite-compiled boolean and
  timestamp server defaults would have failed on PostgreSQL.
- App factory, security-headers middleware, CSRF primitive (double-submit
  cookie, HMAC-signed), health probe registry, `get_current_user` stub.
- Complete Pydantic schemas and 501 stub routes for all twelve endpoints;
  `/api/v1/openapi.json` complete.
- Smoke test suite and root fixtures.
