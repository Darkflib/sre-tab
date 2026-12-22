# Roadmap

Work deliberately deferred past v1. Items are grouped by why they were
deferred, not by size. See [prd-v1.md](prd-v1.md) for v1 scope and
[PLAN-v1.md](PLAN-v1.md) for how it was built.

Items marked **landed** stay listed rather than being deleted: the reasoning
that put them here is usually still worth reading, and a roadmap that only
ever grows tells you nothing about what moved.

## Open work

The index below is the open subset of the sections that follow: landed items
are left out, and where an item is only partially landed, only the part that
remains is named here. It links to sections, not to individual bullets — the
bullets below are not headings, so there is nothing for a fragment link to
name — and it does not restate any item's reasoning; read the section for
that.

- [Supply-chain hygiene](#supply-chain-hygiene)
  - Verify signed images at container start, not just before the fact.
  - JS/TS taint-flow coverage is thinner than the Python equivalent's.
  - The build path's dependency on `codeload.github.com` — vendor the
    actions, or replace `download-syft` with a registry pull.
- [Security findings this deployment absorbs](#security-findings-this-deployment-absorbs)
  - No cookie carries a `__Host-` prefix, so a sibling subdomain can write
    the OAuth state and CSRF cookies.
  - PostgreSQL traffic inside the deployment is cleartext.
- [API surface](#api-surface)
  - `user_preferences.theme` and `.layout` carry no CHECK constraint.
  - Serve `/api/v1/openapi.json` from the committed file in
    `deploy/Caddyfile`, not from the running application.
  - Token scopes finer than read and full.
  - A per-token audit trail; `last_used_at` answers only "still in service".
- [Scaling](#scaling)
  - Shared state store for OAuth state and the rate limiters.
  - Separate scheduler worker.
  - Rate limiting keyed on a trusted client address — fragile pending a
    shared store.
  - One failed-authentication limiter covering both the session and API-token
    paths, rather than one for tokens alone.
- [Operations](#operations)
  - Release hygiene: the machinery is in place and has never been run. No
    `v1.1.0` tag has been pushed, so no Release object and no versioned image
    tag exist yet.
  - Frontend coverage for the components and routes — `src/api/client.ts`
    and `usePagedResource`'s effects are covered now; nothing under
    `src/components/` or `src/routes/` is.
- [Things that are true but unproven](#things-that-are-true-but-unproven)
  - The off-host copier against AWS proper rather than MinIO, and its ssh
    transport across a real network rather than a second sshd on one host.
  - The backup timer's `Persistent=true` catch-up, demonstrated rather than
    assumed.
  - The fetcher's accept-a-redirect branch, against a live server.
  - Quadlet runtime under a real soak — still just three cold installs and a
    handful of restarts.
  - The ~20s of deploy outage after `systemctl` returns — cause still
    unknown.
  - The `>=3.12` floor, checked by hand once and by CI never.
  - The Containerfile's setuid inventory, counted on the 3.12 base image.
- [Documentation](#documentation)
  - `deploy/README.md` in CI, which needs a journald-capable runner, and
    the upgrade sequence, still unexecuted.
- [Product](#product)
  - Per-device preferences (v2).
  - Non-RSS sources beyond the CISA KEV catalogue, which is now in
    production, and a per-source format column once there is a second one.
  - Richer authorisation.
  - A `compose.yaml`, for the deployment that sits between the quickstart
    and the quadlets.
  - A denied sign-in should land on the page, not on a JSON 403.
  - An admin surface for `is_admin` — landed for sources; topics are still
    CLI-only.
  - Search over the retained items — landed.
  - A data export. OPML, in the CLI and on the web, has landed.
  - First-screen polish: mark-all-read, per-source freshness, and a second
    mobile breakpoint. Source icons have landed.
  - A `/metrics` endpoint.
- [Reading experience](#reading-experience)
  - The order the next seven land in, and the reason it is that order.
  - Wide screens wasted space at a 1180px cap — landed; the page size stays
    coupled to the column count, which is noted rather than fixed.
  - Search first, as the text predicate the two below reuse — landed; the
    design and what building it settled are under [Product](#product).
  - Muted words — landed, with muted tags, which stay thin until the topic
    entry below lands.
  - Channel images as the fallback when an item carries none — landed;
    caching them here is the larger, separate item and is still open.
  - Non-English items — landed, as detection and a per-reader language
    list; translation proper is still a positioning decision, and learning
    each dev.to author's languages is the next step if detection proves
    too coarse.
  - Topics that describe the article rather than its publisher, derived
    from the item's URL — landed; reading an item's own `<category>`
    elements is still open, and subtracting a source's topic remains a
    per-rule opt-in to weigh.
  - Muting by URL prefix, for the authors and third-party domains no tag
    can name — landed.
  - Telling the reader that new items have arrived.

<a id="supply-chain-hygiene"></a>
## Supply-chain hygiene

Raised by the Phase 3 SAST pass. The dependency trees came back clean — zero
CVEs and zero verified secrets across the full git history — so this section
is about the pipeline, not the code.

- **Digest-pin the application image** — **landed.** `sre-tab.container`,
  `sre-tab-migrate.container`, and `sre-tab-assets.container` tracked
  `:latest` with `Pull=newer`, the single unpinned link in an otherwise fully
  pinned chain: a restart for any reason — a reboot, an OOM kill, clearing a
  stuck connection — silently adopted whatever CI had last pushed to main, so
  the running version was decided by whoever merged most recently. All three
  now pin `:sha-<commit>@sha256:…` with `Pull=missing`, and an upgrade is a
  reviewable commit rather than a restart. `deploy/scripts/promote.sh` is the
  promotion step; it resolves a commit to the digest the registry serves,
  refuses to write one cosign cannot verify, and moves all three units
  together, because migrations, the application, and the frontend assets ship
  in one image precisely so they cannot skew. CI asserts both that the three
  agree and that the digest they name is signed.
- **Sign and verify** — **partially landed, and the gap is worth naming.**
  Images are signed with cosign keyless against GitHub's OIDC identity, and
  SLSA provenance is attested. What does *not* exist is verification at
  admission, and it is not an oversight: podman's `containers-policy.json`
  `sigstoreSigned.fulcio` block requires both `oidcIssuer` and `subjectEmail`,
  and a GitHub Actions keyless certificate carries a URI SAN
  (`https://github.com/Darkflib/sre-tab/.github/workflows/ci.yml@refs/heads/main`)
  rather than an email — so this identity cannot be expressed in a podman
  signature policy at all. Verification therefore happens before the fact,
  four times: the publish job re-verifies what it just pushed, `promote.sh`
  refuses to pin a digest cosign cannot verify, CI re-verifies the pinned
  digest on every push, and `deploy/scripts/verify-image.sh` lets an operator
  check before a restart. **A container start still checks nothing.** Closing
  that needs either a policy format that can express a URI SAN or a
  verification step wired into the units themselves.
- **Generate an SBOM** — **landed.** syft produces SPDX JSON from the pushed
  image, `actions/attest-sbom` publishes it as an attestation alongside the
  image in the registry, and the document is also retained as a workflow
  artefact.
- **Extend Renovate to the CI workflows** — **landed, and the original premise
  was wrong.** GitHub Actions were never unwatched: `config:recommended`
  enables the Actions manager, and the dependency dashboard has been listing
  ci.yml's actions — with pending majors — all along. The genuine blind spots
  were narrower and are now covered by custom managers: an image named inside
  a `run:` script (the Caddy image the Caddyfile validation uses) is invisible
  to every built-in manager, and so was the pinned semgrep version.
  `helpers:pinGitHubActionDigests` keeps new actions arriving as commit SHAs
  with the version in a trailing comment, and `.github/workflows/docs.yml`
  reuses ci.yml's exact pins so both move in one PR.
- **Fail CI on a non-empty Semgrep `errors[]`** — **landed.** A `sast` job now
  fails the build on a non-empty `errors[]` *and* on `paths.scanned == 0`. The
  original failure was reproduced before the guard was written: `p/bash` 404s,
  and that aborted the whole scan while still emitting a well-formed report
  with `results: 0`, `scanned: []`, and exit 0 — a green gate that had scanned
  nothing. Rulesets are named individually rather than via `auto`.
  `p/dockerfile` is deliberately absent: semgrep does not recognise a file
  named `Containerfile`, so it would have run zero rules over zero files while
  looking like coverage.
- **Supplement JS/TS coverage** — **partially landed, and half the original
  evidence was a false conclusion.** The canary's AWS key went unflagged
  because it was AWS's own documentation key, `AKIAIOSFODNN7EXAMPLE`, which
  `p/secrets` allow-lists on purpose; a realistic `AKIA…` key is flagged. The
  DOM sinks genuinely were missed by the OSS registry rules and still are,
  which is what `.semgrep/frontend-dom-sinks.yml` exists for — three local
  rules covering `innerHTML`/`outerHTML`/`insertAdjacentHTML`,
  `dangerouslySetInnerHTML`, and `eval`/`new Function`/`document.write`, each
  verified against a canary. Registry coverage of JS/TS taint flow is still
  thinner than the Python equivalent. ShellCheck covers the shell scripts
  (7 files, clean).
- **The build path now depends on `codeload.github.com` being up.** New, and
  a consequence of the work above rather than a defect in it. Every action is
  pinned to a commit SHA, which guarantees the *right* bytes and says nothing
  about getting them *at all* — and the signing, SBOM, and attestation steps
  each add another tarball to fetch over that CDN. During GitHub's incident on
  17 August, `anchore/sbom-action` and `astral-sh/setup-uv` both failed to
  download with 429/502/503 after three retries, failing `publish` and
  `postgres` on commits that could not have broken either; reruns were green.
  The fix is emphatically **not** to unpin, which would trade the integrity
  property for an availability one. The options worth costing are vendoring
  the two or three actions that matter into the repository, or replacing
  `download-syft` with a digest-pinned syft container image so the fetch goes
  to a registry rather than to codeload. Until then, a red supply-chain job
  deserves a look at *which* step failed before anyone concludes the change
  broke something.

<a id="security-findings-this-deployment-absorbs"></a>
## Security findings this deployment absorbs

Raised by the external review on 18 August, checked against the code rather
than taken on trust, and then deliberately not fixed. Each is real. What
holds them open is the shape of the deployment — one instance, three
allow-listed operators, a catalogue only administrators can add to — and not a
judgement that the code is right.

They are recorded here rather than in [WORKLOG.md](WORKLOG.md) alone for two
reasons. A finding that lives only in a worklog entry gets re-reported by the
next review, which costs the reviewer's time and the reader's confidence.
And the assumption each one rests on is invisible from the code: nothing in
`app/` says "this is fine because there are three users". **This is the
section to re-read before adding a fourth operator, a second instance, or a
route that lets a user add a source** — most of what follows changes
severity at that moment.

**Re-read on 22 December 2026, when administrators gained a route that adds
one.** It is held to `is_admin`, a browser session, and the allow-list, and
what it stores goes through the guard the CLI uses, so who may choose a feed
has widened from "has a shell" to "has an administrator's browser session".
Of the entries still open, cleartext PostgreSQL traffic is unaffected. The
`__Host-` one keeps its severity: a cookie-toss signs the victim in as the
attacker, which confers nothing of the victim's, administrator or not. What
is new is that a stolen administrator session can aim the fetcher at any
public https host. The guard, applied on every hop, is what stops that
reaching a private one. **A route for ordinary users would be a different
decision** and still needs this section read again.

That caveat used to carry a second half: one item here did not depend on the
operator count at all, and so was not really absorbed by the deployment's
shape so much as parked. It is the first bullet below, and it is now closed —
which is why the sentence is shorter than it was. Everything that remains is
genuinely held by the three-operator assumption.

- **The application connected to PostgreSQL as a superuser** — **landed, and
  it was the one item here whose severity the operator count did not cap.**
  `sre-tab-db.container` sets `POSTGRES_USER=sretab`, which the official image
  creates as the cluster superuser, and the application, the migration unit,
  and the backup all shared that single `DATABASE_URL` secret. An
  application-level SQL injection therefore did not stop at reading the
  tables: `COPY … PROGRAM` is available to a superuser, and it executes
  commands.

  Every unit now connects as one of three non-superuser roles — the
  application and the session sweep as `sretab_app`, the migration unit as
  `sretab_migrate`, the backup as `sretab_readonly` — and only
  `sre-tab-db.container` still carries a superuser credential, which it needs
  to own the cluster. The rest of this entry is the reasoning, which is worth
  keeping: it is what a future reviewer needs in order to tell whether a
  change reopens this.

  **Where those commands run is the part worth stating precisely, because
  the first draft of this entry got it wrong and said "the database host".**
  `COPY … PROGRAM` runs under the postmaster, and the postmaster here is
  uid 999 inside `sre-tab-db.container`, which is `ReadOnly=true`, has
  `DropCapability=all` with five capabilities added back for the
  entrypoint's chown, publishes no port, and is reachable only from
  `sre-tab.network`. So the blast radius is the database container and what
  it can reach — the data volume, the three tmpfs mounts, and the internal
  network — and reaching the host needs a container escape this deployment
  does not hand anyone. One nuance in the other direction, recorded as an
  open question rather than an answer: `NoNewPrivileges` is deliberately
  unset on this unit alone, for the AppArmor reason documented at length in
  the file, so whether uid 999 can regain root *inside* the container has
  not been tested. Even container-root holds only those five capabilities
  against a read-only rootfs.

  That is a smaller finding than "command execution on the host" and a
  larger one than nothing: an attacker who reaches it reads and writes every
  row, including sessions, and gets a foothold on the internal network. And
  nothing currently reachable gets there at all — the query layer is
  SQLAlchemy Core throughout with no string-built SQL — so this is a
  severity multiplier on a bug that does not exist yet rather than a live
  hole.

  Closing it meant at least three roles rather than one: DDL for
  `alembic upgrade`, DML for the application, and read for the dump. That
  touched the migration unit, `restore.sh`'s ownership handling, and
  `smoke.sh`, which is why it was filed rather than fixed, and why it was done
  deliberately rather than squeezed into an unrelated change.

  **The roles landed first, and nothing used them for a while, deliberately.**
  `deploy/roles.sql` defines `sretab_migrate` (DDL), `sretab_app` (DML),
  and `sretab_readonly` (the dump), all `NOSUPERUSER NOCREATEDB
  NOCREATEROLE NOREPLICATION NOBYPASSRLS`;
  `deploy/scripts/create-roles.sh` installs them and is still deliberately
  *not* called by `install.sh`. Splitting "create the roles" from "use them"
  is what makes the cutover a single commit touching only
  `deploy/quadlet/`, and therefore what makes the rollback one `git revert`.
  `deploy/ROLES.md` carries the reasoning, the full list of consumers, the
  verification record, and that rollback.

  Verified against a real `postgres:18-trixie` rather than reasoned about,
  because the whole entry turns on one claim. `COPY … TO PROGRAM` is
  refused for all three roles — including `sretab_migrate`, so DDL rights
  do not imply it — and `sretab_app` cannot `CREATE TABLE`.

  Two details that would have been discovered the hard way. `pg_dump`
  needs `SELECT` on **sequences**, not only on tables: a control role
  granted table-`SELECT` alone made `pg_dump` fail outright, so a
  tables-only read role produces no backup rather than a subtly wrong one.
  And `ALTER DEFAULT PRIVILEGES` is written `FOR ROLE sretab_migrate`,
  because default privileges attach to the role that *creates* an object,
  not to whoever runs the `ALTER` — get that wrong and every future
  `alembic upgrade` yields tables the application cannot read, with
  nothing to say why.

  **Both sub-decisions the cutover was waiting on closed first.**
  `restore.sh` does `DROP`/`CREATE DATABASE`, which is database-level admin
  none of the three roles holds; it keeps the superuser credential for exactly
  that step and runs `pg_restore` as `sretab_migrate`, rather than granting
  the DDL role `CREATEDB` and widening what the migration unit carries
  unattended on every deploy. And `smoke.sh`, which exercised only the
  superuser, now installs the roles, runs migrate, app, session sweep, and
  backup as them, and asserts the refusals by their error text —
  `COPY … TO PROGRAM` for all three, `CREATE TABLE` for `sretab_app`,
  `INSERT` for `sretab_readonly` — so widening a role by accident fails CI
  instead of leaving ROLES.md quietly wrong.

  **Then the units moved, and one claim about that preparation turned out to
  be wrong.** `smoke.sh` running as the three roles was taken to mean a
  reverted cutover would fail CI. It would not have: the harness invents its
  own connection strings — it has no podman secrets, and under
  `CONTAINER_ENGINE=docker` cannot have any — and never opened a file under
  `deploy/quadlet`, so every assertion in it would have gone on passing with
  all four units pointed back at the superuser. That is the same shape as the
  six green checks this repository has already shipped. It now reads the unit
  files first and refuses to run if they name anything other than the
  credentials it is about to use, watched failing under four separate
  mutations. `install.sh --start` had the mirror-image problem — it checked
  for four secrets that predate the cutover and none of the four the units
  now need — and now checks all eight.

  The privilege boundary is demonstrated where it matters rather than only in
  a harness: from inside the running application container on a real Podman
  host, `current_user` is `sretab_app`, `is_superuser` is `off`, and
  `CREATE TABLE`, `COPY … TO PROGRAM`, and `TRUNCATE` are all refused while
  the `DELETE` the application genuinely needs succeeds. The backup produces a
  restorable dump as `sretab_readonly` with sequences intact, the session
  sweep still deletes, a migration still creates tables the application can
  use with no manual `GRANT`, and the rollback has been executed rather than
  described. `deploy/ROLES.md` records each.

  The production-readiness review of 1 September 2026 put the cutover first
  among everything it found, on the ground this entry opened with: it was the
  only item in this section whose severity three operators did not cap.

  **The last consumer has moved, and the gate is what found it.**
  `deploy/quadlet/sre-tab-status.container` — an hourly `sre-tab status`
  check — was written on the status-alerting branch while the cutover was
  written on another, so neither could edit the other's file and it arrived
  still naming `sre-tab-database-url`. `smoke.sh`'s unit-file step failed on
  the merge, which is the gate doing exactly what it was added for. It now
  connects as `sretab_readonly`: the command is two `SELECT`s and never
  commits, so there is nothing to widen the role for. The obstacle was the
  shape of the credential rather than the decision — `sretab_readonly`'s only
  planned consumer was `pg_dump`, which takes a bare `PGPASSWORD`, and the CLI
  takes a `DATABASE_URL` — and it was closed by minting a fourth secret,
  `sre-tab-readonly-database-url`, from the same password rather than by
  putting a read-only job on the DML role to suit a format. Both new guards
  were watched failing: the unit-file check with the status unit pointed back
  at the superuser and then at `sretab_app`'s secret, and a new
  "`sretab_readonly` cannot `DELETE`" assertion with the read-only role
  widened, which is what keeps it and the session sweep non-interchangeable.
- **PostgreSQL traffic inside the deployment is cleartext.** Raised by review
  of the role cutover, and it is correct: the generated `DATABASE_URL`s and the
  backup's `PGPASSWORD` path use libpq's default `sslmode=prefer`, and
  `sre-tab-db.container` enables no TLS, so `prefer` degrades to a plaintext
  connection every time. Passwords are SCRAM-authenticated and so are not on
  the wire in the clear, but every row is — which for this schema means every
  session token hash, every bookmark, and every user record.

  Held, on the shape of the deployment rather than on a judgement that
  cleartext is fine. The database publishes no port, is reachable only from
  `sre-tab.network`, and every peer on that network is a container this
  repository defines on the same host. An attacker positioned to read that
  traffic is already inside the network namespace, at which point the podman
  secrets holding the credentials are readable too and TLS buys nothing
  against them. **This changes the day the database moves off the host, or a
  second host joins that network**, and it is the first thing to revisit at
  that point rather than after it.

  Closing it is not a configuration line, which is the honest reason it is not
  done here: `sslmode=verify-full` is only meaningful with a CA the client
  trusts and a server certificate naming `sre-tab-db`, so it wants a decision
  about who issues that certificate, where the key lives, how a read-only
  container gets it, and what rotates it. That is a piece of work with its own
  design, not a flag on a connection string, and it does not belong in a
  change about *roles* — `sslmode=require` without verification would look
  like progress while authenticating nothing.

- **No cookie carries a `__Host-` prefix, so a sibling subdomain can write
  any of them.** `set_state_cookie` scopes the OAuth state to `/api/v1/auth`
  with `HttpOnly`, `SameSite=Lax`, and `Secure`, which is careful about
  everything except *which host* may write it: any subdomain sharing the
  registrable domain can set a cookie the browser will send here, so a
  cookie-toss overwrites the state and turns the flow into login CSRF — the
  victim ends the flow authenticated as the attacker. The exploit therefore
  needs the attacker's own GitHub ID on `ALLOWED_GITHUB_IDS`, which at three
  operators means it needs an operator, and an operator has better options.

  **The CSRF cookie is the same finding, and this entry now covers both.**
  It was reported separately, as the reachability argument behind the
  malformed-cookie defect, and keeping the two apart would have invited two
  separate half-fixes. `issue_csrf_cookie` is deliberately not `HttpOnly` —
  the frontend has to read it, which is the whole double-submit mechanism —
  so a sibling can read it as well as write it. Neither gains an attacker a
  forged request: the token commits to `sha256(session_token)`, so one minted
  for another session is refused, and one invented outright is unsigned. What
  a write *can* do is break the client, and until this release it did so
  completely — an injected value containing a stray `%` made `readCookie`
  throw and every write in the application report an offline error that was
  not happening. That is now a 403 carrying the server's own message, which
  is the correct blast radius for a cookie-toss: annoy a user who shares your
  registrable domain, and nothing further.

  **API tokens do not widen this, and are worth naming so nobody assumes they
  do.** A bearer credential is a header, not a cookie, so a sibling subdomain
  can neither read nor write one, and the CSRF middleware's condition is
  unchanged: it fires exactly when the session cookie is present, and
  `app/auth/bearer.py` declines to bearer-authenticate any request that
  carries it. If anything the new path narrows the exposure, because an
  integration that would otherwise have been handed a session now holds
  something no cookie-toss can reach. What the entry's prerequisite — a
  single source of truth for the cookie names across `app/settings.py` and
  the frontend build — is worth is also unchanged: tokens do not need it and
  do not supply it.

  **`__Host-` was weighed while fixing that and deliberately not taken.** It
  is the prefix that buys domain integrity — only the exact host that set a
  `__Host-` cookie may rewrite it — so it closes this at the source rather
  than containing it downstream. Three costs, and only the third decided it:

  - It mandates `Path=/`, so the state cookie gives up the `/api/v1/auth`
    scoping it currently has. Real, and survivable.
  - It renames all three cookies, so every live session is invalidated on
    the deploy that takes it. At three operators that is a shrug, and it is
    honest to say so rather than to dress it up as a migration problem.
  - **It mandates `Secure`, and `COOKIE_SECURE` exists precisely to turn
    `Secure` off.** That setting is not decoration: it is the documented path
    for development against a host that is not `localhost` over plain http,
    where browsers drop every cookie and a sign-in reads as broken rather
    than as misconfigured (`tests/auth/test_cookie_flags.py` pins both
    halves). A static prefix breaks that path silently. A prefix conditional
    on `COOKIE_SECURE` is worse: it makes the cookie *name* depend on an
    environment variable, and the frontend's copy of that name is a
    different variable — `VITE_CSRF_COOKIE_NAME`, read at module scope and
    baked into the bundle by an `npm run build` the `Containerfile` passes
    nothing to. The two would then disagree exactly when someone sets
    `COOKIE_SECURE=false`, and every write in the application would 403 with
    nothing anywhere saying why.

  So the prerequisite is not the prefix but a single source of truth for the
  cookie names across `app/settings.py` and the frontend build — the shape
  `check-env-example.sh` and `check-header-parity.sh` already have for their
  own pairs of surfaces, and which this pair does not have. Worth doing when
  the domain hosts anything else, because that is the condition — a sibling
  subdomain existing at all — and not the user count.
- **Feed image URLs are validated more weakly than item URLs** — **landed,
  and closing it turned up a live hole in the *item* path.** The two
  functions now share one host rule (`_feed_url_host`), so they can no
  longer disagree: the image path applies the same control-character,
  credential, dotless-host, and IP-literal checks, and still returns `None`
  rather than raising, because an unusable decorative image must not fail
  the ingest of an otherwise-good item.

  The find was in `_looks_like_ip`, which tested `all(part.isdigit() ...)`.
  `"0x7f".isdigit()` is `False`, so `https://0x7f.0.0.1/...` was not
  recognised as a literal — and that check guards `normalise_item_url` too,
  so a **canonical URL** pointing at the reader's own loopback was being
  accepted and rendered as a link. That is a wider defect than the
  asymmetry this entry was filed for, and it was reachable without the
  asymmetry at all.

  Rather than write a third decoder, the check now calls
  `urlguard.parse_numeric_ipv4` — renamed from its private form, since a
  leading underscore crossing a module boundary is an undocumented contract
  that invites a fourth copy. One body, three test files: breaking the hex
  branch now fails `test_urlguard.py`, `test_fetch.py`, and
  `test_normalise.py` together, which is what makes the sharing real rather
  than nominal.

  The original entry follows, because it is what made the fix cheap.

- **Feed image URLs are validated more weakly than item URLs.**
  `normalise_item_url` rejects control characters, credentials, a host with
  no dot, and an IP literal, and raises on anything it will not take.
  `_safe_optional_url`, which handles `image_url`, checks the scheme, the
  presence of a host, userinfo, and the length — and stops. So an image
  host may be an IP literal or a bare name that an item URL could not be,
  `img-src 'self' https: data:` in [middleware.py](app/middleware.py) lets
  the browser fetch it, and the browser makes that request from the
  operator's network rather than from the server. Three things blunt it:
  sources are added through the CLI by an operator and there is no route
  that adds a feed, the request is blind in that nothing reads the response,
  and `referrerPolicy="no-referrer"` means the fetch carries nothing about
  where it came from. The asymmetry is still not defensible on its own
  terms — the two functions disagree about what a URL from a feed is
  allowed to be — and the cheap close is to give the image path the same
  host rules and keep returning `None` instead of raising.
- **`user_sessions` rows are never deleted** — **landed.** `sre-tab sessions
  prune` sweeps the table and `sre-tab-prune-sessions.timer` runs it daily
  at 04:17 UTC — after the backup's jitter window closes at 03:42, so a
  `pg_dump` snapshot never races the `DELETE`, and a swept row survives in
  the latest dump for a further day.

  Two classes of dead row, dead at different moments. Expired-and-never-
  revoked goes immediately; it records only that a session ran out. Revoked
  is held seven days, because `revoked_at` is the sole trace this system
  keeps that a logout or a token rotation happened, and the week that
  matters is the week after a suspected compromise. Retaining it grants
  nothing — `resolve_session` refuses on `revoked_at IS NULL` either way —
  and seven days is shorter than the default `session_ttl_days` of 14, so
  the window never holds a row longer than doing nothing would have. A row
  that is both revoked and expired is held by the grace window rather than
  swept by the expiry branch.

  The original entry understated the growth rate. Sign-in *rotates*: it
  revokes the previous session and inserts a new one, so rows accrue at the
  rate users open the application, not the rate they remember to log out.

  Filed against the entry below, which stands as written otherwise.

- **`user_sessions` rows are never deleted.** `create_session` inserts,
  logout sets `revoked_at`, and reads filter on `expires_at`; nothing
  removes an expired or revoked row, so the table grows by one row per
  sign-in forever. `prune_feed_items` exists and runs on a schedule, so the
  place to put the equivalent is already built. Negligible at three
  operators — tens of rows a year — which is the only reason it is not
  done.
- **`upsert_user` is select-then-insert with no conflict handling** —
  **landed.** The lookup, the insert, and the profile refresh are one
  `ON CONFLICT (github_id) DO UPDATE ... RETURNING` in
  [app/auth/users.py](app/auth/users.py), on a new `upsert_returning` that
  sits beside `insert_ignore` in
  [app/services/upsert.py](app/services/upsert.py) and keeps the same
  two-dialect split. There is no window between reading and writing because
  there is no second statement, and the create path and the update path
  stopped being two branches.

  **The entry below names the wrong fix, and why it is wrong is the part
  worth keeping.** It proposed insert-ignore followed by a select on
  `github_id`, reasoning that the loser would read the winner's row rather
  than raise. Measured against PostgreSQL 18 — one connection holding an
  uncommitted insert, another signing in — that shape *does* work: DO
  NOTHING's speculative insertion waits on the conflicting transaction, and
  the follow-up `SELECT` takes a fresh snapshot that sees the committed
  row. So the objection is not the one that first suggests itself, which is
  that DO NOTHING takes no row lock and leaves the loser holding `None`.
  It is quieter than that: the pairing is correct only because the
  connection is at READ COMMITTED, which `create_db_engine` does not set
  and no test asserts, and under REPEATABLE READ the same two statements
  raise a serialization failure. DO UPDATE returns the surviving row from
  the statement that resolved the conflict, so nothing about it turns on a
  second snapshot, and it carries no `None` branch that can never be
  reached and therefore never be tested.

  Two things the work turned up. `users.updated_at`'s `onupdate=func.now()`
  is an ORM-flush hook and does not reach a hand-written DO UPDATE set
  clause, so the timestamp had to be set by hand or it would have frozen at
  its insert value with nothing to say so. And the race needed a real
  server to test at all: `tests/postgres/test_signin_race.py` holds an
  uncommitted insert open on one connection while a thread signs in on
  another, asserts the block against `pg_stat_activity` rather than against
  a sleep, and was made to fail against the restored old body —
  `UniqueViolation` on `uq_users_github_id` — before it was believed.

  The entry below stands as written except for the fix it proposes.

- **`upsert_user` is select-then-insert with no conflict handling.** Two
  concurrent first sign-ins for the same GitHub ID both find no row and
  both insert. `users.github_id` is `unique=True`, so the loser gets an
  `IntegrityError` rather than a duplicate — the integrity of the table is
  never at risk, and the symptom is a 500 on one of the two callbacks and a
  retry that then succeeds. It needs the same person signing in twice at
  once, on their very first sign-in, which is a narrow enough window that
  it is filed rather than fixed. `ON CONFLICT DO UPDATE` would close it,
  at the price of a dialect-specific statement in a function that is
  currently dialect-neutral.

  That price is already paid, once, somewhere else.
  [app/services/upsert.py](app/services/upsert.py) provides `insert_ignore`,
  an `INSERT … ON CONFLICT DO NOTHING` implemented for both dialects behind
  one signature — so the select-then-insert becomes an insert-ignore
  followed by a select on `github_id`, the loser of the race reads the
  winner's row instead of raising, and `upsert_user` stays as
  dialect-neutral as it is today. What holds this open is the narrowness of
  the window, not the size of the fix.

<a id="api-surface"></a>
## API surface

- **`user_preferences.theme` and `.layout` are unconstrained in the
  database.** Found while adding the API token scope column, and left as it
  was rather than widened into that change. `Enum(..., native_enum=False)`
  reads as though it constrains the column and does not: `create_constraint`
  has defaulted to `False` since SQLAlchemy 1.4, so both are a bare
  `VARCHAR(16)` on either engine. Nothing in `app/` can write a bad value —
  Pydantic validates the patch and the enum is the only writer — so this is
  reachable only from outside the application: a maintenance script, a
  hand-written `UPDATE`, or a restore from a dump somebody edited. The
  consequence is a `LookupError` materialising the row, which is a 500 rather
  than a validation error, on a request that has done nothing wrong.

  The token scope column carries `create_constraint=True` for the same reason
  stated one severity higher — it decides what a credential may do, so
  "the enum documents the values" is not enough. These two decide what colour
  the page is, which is why they are recorded here rather than fixed in a
  change about authentication. Closing it is a migration adding two CHECK
  constraints, and the migration has to cope with rows that already violate
  them.

- **`docs_enabled` should default to `False`** — **landed.** A deployment that
  inherits only the defaults — a container run by hand, a second instance,
  anything not derived from `deploy/app.env.example` — no longer publishes an
  interactive client against its own API because nobody said not to.
  `.env.example` still sets `DOCS_ENABLED=true`, since that file is the
  development template. `/api/v1/openapi.json` is unaffected and served
  either way: the flag governs the UI, not the contract.
- **Serve a static OpenAPI document in production** — **the drift check has
  landed; the serving change has not, and the ownership problem was
  overstated.** Publishing the schema at `/api/v1/openapi.json` is a v1
  requirement and stays; the change is decoupling it from the running
  application so the served artefact is a reviewed, versioned file.

  This was parked on ownership rather than difficulty: `app/main.py` mounts
  no static files and is frozen Phase 0 property, the only place the served
  artefact could be decoupled from the live app is `deploy/Caddyfile`, and a
  committed artefact needs a drift check whose natural home is
  `frontend/openapi.json`. The cheap version turned out to touch neither of
  the contentious files, because a drift check is not a serving change: it is
  a property of the application, and it went in the test suite.

  It also had one more link than the entry accounted for. The contract
  reaches the client through *two* committed artefacts —
  `frontend/openapi.json`, and the `src/api/schema.d.ts` generated from it —
  and the regeneration of both was held together by a sentence in
  frontend/README.md asking for discipline. Both links are now checked, each
  in the job that already has the toolchain for it, so neither job gained a
  dependency and no new job was created: `tests/test_openapi.py` compares the
  committed document against the served schema byte for byte, and the
  `frontend` job regenerates the types and fails on a diff. Both were green
  on the first run and both were mutation-tested — a field added to
  `HealthResponse` with no regeneration fails the first, and a regenerated
  `openapi.json` with stale types fails the second.

  The interesting half is the one `tsc` could never have caught: stale types
  stay internally consistent with a document that has stopped describing the
  server, so the typecheck passes faithfully against the wrong contract.

  The `frontend` job was renamed to say so — `Frontend lint, types, contract,
  tests, build` — and the required context updated with it. Dodging the
  settings edit by keeping a name that no longer described the job was the
  first instinct and the wrong one: it optimises for whoever makes the change
  over whoever next reads a red cross, which is the same least-surprise
  argument the preceding three fixes turned on.

  What remains is the serving change itself — `deploy/Caddyfile` answering
  `/api/v1/openapi.json` from the committed file rather than from the
  application. That still wants an owner, and now has a trustworthy artefact
  to serve, which was the prerequisite it was really waiting on.

- **Token scopes finer than read and full.** Two scopes were the right first
  answer — they separate the leak that discloses a reading history from the
  leak that is an account, which is the distinction that actually changes
  what an operator does about it — and they are deliberately coarse. A token
  for a status board wants the feed and not `DELETE /me`; a token for a
  bookmarking script wants `/items/{id}/bookmark` and nothing else. Neither
  is expressible.

  The shape is not obvious and that is why this is an entry rather than a
  follow-up commit. Per-route scopes are the honest version and they leak the
  route table into a user-facing choice, so every new endpoint becomes a
  question about which existing tokens should reach it — the same problem
  OAuth scopes have and never solved well. Per-resource scopes (`feed`,
  `bookmarks`, `preferences`, `account`) are coarser, stable across route
  changes, and need a mapping from route to resource that has to live
  somewhere a new route cannot forget it — which is what
  `app/auth/bearer.py` already is, so the enforcement point exists.

  What makes this cheap to defer: the column is an `Enum(…,
  native_enum=False)`, so adding a value is a migration rather than a
  re-model, and `read`/`full` remain meaningful as aliases whatever replaces
  them.

- **A per-token audit trail.** `last_used_at` is one timestamp, overwritten
  on every request, and it answers exactly one question: is this token still
  in service? It cannot answer the question somebody actually asks after a
  suspected leak, which is *what did it do, and from where*. The rows to
  write are obvious — token id, timestamp, method, path, source address,
  status — and everything else about it is not: where they go (a table grows
  without bound and the log aggregator is the natural home), how long they
  are kept, and whether writing one per request is acceptable on a deployment
  whose entire authentication path is currently two indexed lookups.

  Worth having before the second person is issued a token, not before the
  first: with one operator the ordinary request log answers the same question
  approximately, because there is only one candidate.

<a id="scaling"></a>
## Scaling

None of these bite at v1's target of 100 users and 25 sources; each is a
prerequisite for going past it.

- **Shared state store.** OAuth state and the rate limiters are process-global
  — correct for a single instance, wrong the moment there are two.
- **Separate scheduler worker.** The PRD already requires this before
  horizontal scaling. Per-source PostgreSQL advisory locks mean replicas
  never fetch the same source concurrently, but aggregate fetch frequency
  can still exceed `refresh_minutes` with N replicas.
- **Rate limiting keyed on a trusted client address.** Works today, but it
  depends on the `trusted_proxies` / `FORWARDED_ALLOW_IPS` pair staying in
  step; a shared store would let this move somewhere less fragile.
- **One limiter covering both credential paths, rather than one for API
  tokens alone.** API tokens deliberately added no rate limiter, and the
  reasoning is worth keeping because it is the reasoning for what to build
  instead. Guessing is not the threat — the credential is 256 bits from
  `secrets`, so a limiter would be defending a door nobody can pick. The cost
  of a refusal is one indexed lookup on `token_hash`, which is precisely what
  a refused session cookie already costs on a path that has never had a
  limiter and is reachable with no credential at all (`app/api/deps.py`'s
  `_unauthenticated` says as much). So a limiter on the token path alone
  would be uneven cover dressed as a control: it would throttle a legitimate
  integration sharing an egress address with a failing one — the exact case
  API tokens exist for — while leaving the cheaper path open.

  The useful version limits *failed authentication* across both credentials,
  and it wants the shared store above rather than the in-process limiter,
  because an integration and a browser do not necessarily reach the same
  process once there are two.

<a id="operations"></a>
## Operations

- **Off-host backups** — **landed.** `deploy/scripts/backup-offsite.sh` copies
  the newest dump and its sidecar to an `ssh://` target, an `s3://` target, or
  both, and verifies each where it landed. The original entry was right that
  the missing half was the copy and the verify rather than a format, a
  checksum scheme, or a restore procedure — see
  [deploy/README.md](deploy/README.md#off-host-backups) for the configuration
  and the operator procedures.

  Three things were worth more than the copying. The verification is a
  comparison of values and not an exit status, because "the upload command
  returned 0" is a claim about the transfer: ssh re-derives the checksum on
  the far end's disk, and S3 is asked for the SHA-256 it recorded against the
  stored object rather than for an ETag, which is an MD5 of part MD5s on a
  multipart upload and would silently stop meaning anything once a dump grew.
  Both rejections were demonstrated rather than assumed.

  Neither credential can destroy what it has already sent, which is the
  difference between a second copy and a second thing to lose in the same
  incident. The ssh far end runs a forced command with four verbs, none of
  which deletes, refuses to overwrite a published name, and takes its own
  retention decision only after verifying the new dump; the S3 recommendation
  is a policy limited to `PutObject` and `GetObject` on one prefix, with
  versioning and Object Lock in compliance mode, and a lifecycle rule doing
  the expiry so the host never needs `DeleteObject` at all.

  And the schedule is not a schedule. A second timer placed after the backup's
  jitter window encodes the backup's timing in a second place and copies
  yesterday's dump on a night the backup failed; `OnSuccess=` on the backup
  unit says the thing that is true. `Requisite=`, which is how one would first
  write "only when the backup ran", turns out never to fire: a oneshot without
  `RemainAfterExit` is inactive the moment it succeeds.

  Deliberately not closed by this: the copier has been exercised against MinIO
  and not against AWS proper, and its ssh tests ran against a second sshd on
  the same host rather than across a network. Both are listed under
  [Things that are true but unproven](#things-that-are-true-but-unproven).
- **`OnFailure=` alert unit.** Deliberately not invented in v1 — orbit-data's
  equivalent is a subcommand of its own application, and sre-tab had no CLI
  at the time. It has one now, and `sre-tab status` already exits non-zero
  when an enabled source is failing, so the alert path has something to call.
- **Off-host backups.** `/srv/sre-tab/backups` sits on the same host as the
  database. That is a backup, not disaster recovery. The integrity half is
  already built — `backup.sh` writes a `.sha256` sidecar beside every dump,
  under the same mask — so what is missing is a copy to another host and a
  verify at the far end, and not a backup format, a checksum scheme, or a
  restore procedure. All three of those exist and `smoke.sh` runs them on
  every push.
- **`OnFailure=` alert unit** — **landed, and it needs one file from the
  operator.** `sre-tab-status.timer` runs `sre-tab status --failures-over 3`
  hourly at :48; `sre-tab-status.service` carries
  `OnFailure=sre-tab-alert@%n.service`; that template gathers the failed
  unit's journal and hands it to `/etc/sre-tab/alert.sh`, which this
  repository deliberately does not ship. No new dependency: reaching a person
  is a property of the host, so `alert.sh.example` carries two worked
  transports — msmtp and a `curl` webhook — and the operator copies one.

  What it buys was invisible from either piece on its own. A failing source
  was visible only if somebody ran the CLI: the readiness probe knows and
  deliberately does not say, because `app/scheduler/service.py` returns
  `ok=True` with the failure count in the detail string so that one broken
  feed cannot take the instance out of rotation. Readiness and alerting want
  opposite answers to the same question, and only one of them was being
  asked.
- **Nothing here can be installed by version** — **the machinery has landed;
  nothing has been released with it.** The original entry is worth keeping in
  full, because half of it is still true.

  As written: `v1.0.0` is a git tag and nothing more — no Release object
  against it, so the tag carries no notes and none of the artefacts the build
  already produces, the SBOM among them. `CHANGELOG.md` has accumulated an
  `[Unreleased]` section substantially larger than the release it sits above.
  And the registry holds only `sha-<commit>` tags, because the publish job
  runs on pushes to `main` and on nothing else, so the only path to a
  known-good deployment is `promote.sh` run from a checkout of this
  repository. That is exactly right for the reference host and useless to
  anyone else: there is no version to ask for.

  What has changed is the last part. `ci.yml` now triggers on a `v*` tag
  through the identical `needs:` chain, and a tag build publishes `:1.1.0`
  and `:1.1` alongside `sha-<commit>`, creates the Release from that
  version's `CHANGELOG.md` section, and attaches the SBOM. A tag whose shape
  is wrong, or whose version the changelog does not describe, fails the job
  before anything is pushed — `.github/scripts/release-metadata.py`, exercised
  through its refusals by `tests/test_release_metadata.py`. A tag build does
  not move `:latest`, and a pre-release does not move the floating `:1.1`.

  **The tag is compared with the version in the manifests** — **landed.**
  Until 17 September, `release-metadata.py` refused a tag the changelog did
  not describe but not one `pyproject.toml` disagreed with, so `v1.2.0`
  pushed without a bump would have published an image whose API and page
  footer both said 1.1.0. It now refuses a tag unless `pyproject.toml` and
  `frontend/package.json` both carry its version, before anything is
  written or pushed. `tests/test_version_parity.py` keeps the lockfile and
  the installed distribution in line with those two on every push.

  Pre-releases were the design question, and settling it narrowed which
  tags can be released. The comparison is on PEP 440 versions, so
  `v1.2.0-rc.1`, `1.2.0rc1`, and `1.2.0-rc.1` are one version. But semver
  allows pre-releases PEP 440 has no spelling for, such as `-x.7` or `-0`,
  and `pyproject.toml` could never carry one, so no build of such a tag
  could report its own version. Those tags are now refused with that
  reason; the shape check still accepts them, and a test pins that
  distinction. The resolver runs on the runner image's own `python3` and
  now needs 3.11 for `tomllib`, which the `python` job checks on every push,
  before `setup-python` replaces that interpreter.

  **What has not changed is that none of it has run.** No `v1.1.0` tag has
  been pushed, so there is still no Release object anywhere in this
  repository, still no versioned image in the registry, and still nothing
  a self-hoster can pull by version. The path is built and untravelled: the
  first tag is the demonstration, and until it is pushed everything above is
  a claim about code that has only ever been run on synthetic inputs. Cutting
  1.1.0 is deliberately held until the rest of the production-readiness work
  has landed, so that the first release is worth being the first release.

  The digest-pinned promotion stays exactly as it is, for the reason
  [Supply-chain hygiene](#supply-chain-hygiene) gives: a moving tag decides
  the running version by whoever pushed last, which is the property that
  entry exists to have removed. A floating `:1.1` is a convenience for
  people not running these quadlets, and it is not what the units point at.
- **Frontend unit tests** — **landed, and they found things.** Vitest, 114
  tests in three files, no jsdom: the theme tests install by hand the two or
  three globals the theme layer touches, so a new global dependency shows up
  as a failure rather than being supplied silently. They cover theme
  resolution and its `localStorage` fallbacks; the anti-flash script
  `public/theme-init.js` executed in a `node:vm` context across every stored
  value × OS preference combination, which is the first thing to check that it
  agrees with the module it necessarily duplicates; and `tokens.css` parsed so
  WCAG contrast ratios are recomputed for every text and boundary pair in both
  themes. Dark mode had never been independently verified and was not clean:
  button, input, and inactive-chip borders sat at 1.80:1 against 1.4.11's 3:1,
  and read-card summary text at 3.22:1 in light against 1.4.3's 4.5:1. All
  fixed at the token layer.
- **Run the frontend tests in CI** — **landed.** The `frontend` job runs
  `npm test` between the typecheck and the build: the suite is pure logic with
  no build dependency and finishes in well under a second, so failing early
  costs nothing.
- **Widen frontend coverage beyond the theme layer** — **the cheap half has
  landed; the expensive half has not.** The suite was thorough about theme
  resolution, the anti-flash script, and contrast, and covered none of the
  client's actual logic.

  `src/feed/filters.ts` and `src/feed/volume.ts` now have 73 tests, and they
  needed no new tooling — both modules import types only, so they are the same
  shape as what Vitest already covered. They were mutation-tested rather than
  merely run: thirteen behavioural mutations, each the plausible version of
  the mistake, and all thirteen fail the suite. `filters.ts` was the higher
  value of the two because it encodes a distinction that breaks silently —
  `null` means "no override, use my saved selection" and `[]` means "the user
  deselected everything, so nothing can match and the request is skipped" —
  and the tests pin the URL round trip, which is where that distinction has to
  survive between renders.

  Two limitations were first written up as documented assumptions, on the
  premise that slugs are kebab-case and so could not contain the delimiters
  either function uses. **That premise was asserted rather than checked, and
  it is false** — see the slug-format item below. Both were therefore
  reachable defects, and review caught it. What changed as a result:
  `filterKey` now encodes as JSON instead of joining on `*` and `+`, so no
  slug can alias one selection onto another's cache entry; and the comma case
  is marked `it.fails` with the behaviour we want, so it records the gap
  without pinning the defect as correct and errors the day someone closes it.

  `usePagedResource` and `src/api/client.ts` — the expensive half — have
  since landed as well, at a cost of one devDependency rather than the two
  or three this entry budgeted for. 65 tests, taking the suite to 458, and
  mutation-tested on the same standard: 45 behavioural mutations, 39 caught.

  What made it cheap was declining two of the three obvious dependencies.
  `happy-dom` (seven packages, against jsdom's tree) is declared per-file
  with a `// @vitest-environment happy-dom` docblock, so the austerity that
  found the contrast and `filterKey` defects still holds everywhere else —
  the rest of the suite runs with no DOM and fails loudly when it touches a
  global it did not install. `msw` was not needed because `client.ts` goes
  through openapi-fetch, whose seam is one injectable function: a `vi.fn()`
  over `globalThis.fetch` reaches everything a service worker would.
  `@testing-library/react` was not needed because React 19 exports `act`
  itself, so mounting a hook on `createRoot` is thirty lines in the test
  file. Trying that before asking for the dependency was the whole of the
  saving.

  One thing the tests found rather than confirmed: `readCookie` ends in
  `decodeURIComponent`, which throws on a value containing a stray `%`, and
  the throw escapes the request middleware. `guard` in `endpoints.ts` then
  reports it as `ApiError(0, 'Could not reach the server.')` — so a
  malformed CSRF cookie makes every write in the app fail as an offline
  error, before any request is sent. The server never writes such a value,
  but the cookie is not `HttpOnly` by design and has no `__Host-` prefix, so
  the sibling-subdomain write recorded above for the OAuth state cookie
  reaches this too. Held with two `it.fails` markers rather than fixed in
  that pass, on the same reasoning as the comma-in-a-slug case: the fix is a
  change to `client.ts`, and that was a testing change. **Both markers have
  since gone**, and the `__Host-` half of the entry above was settled at the
  same time — the client now hands the raw value to the server, which is the
  only party able to judge it.

  A second thing worth knowing before someone reads the mutation score as a
  gap. Six mutations survived and none is a missing test. Two are equivalent
  mutants — merging rather than replacing on the initial page, and clearing
  `error` on a success that can only follow a fresh generation, both
  unobservable because the render-phase reset guarantees the state they act
  on. The other four are individual halves of three guard *pairs*: each of
  the hook's async continuations checks both `signal.aborted` and the cache
  key, and every transition that supersedes a request does both — so
  removing either alone changes nothing observable, while removing both is
  caught. The one exception, and the reason the abort check is not merely
  ornamental, is React StrictMode: it mounts every effect, tears it down,
  and mounts it again against an *unchanged* key, so the first request's
  answer arrives with the cache key matching perfectly and only the abort
  tells the two apart. `main.tsx` wraps the app in StrictMode, so that is
  the path every development page load takes, and there is a test for it.

  **Components and routes remain uncovered, and that is the open half now.**
  It was left out of this pass deliberately: `src/routes/` is where
  `@testing-library/react` stops being avoidable, and that is a separate
  dependency decision that should be argued on its own rather than carried
  in behind a DOM environment.

- **Nothing constrains a slug's format at any creation path** — **landed.**
  Resolved towards enforcement, on least-surprise grounds: the surprise here
  belongs to the operator at a terminal, and for a CLI that means failing at
  the point of the mistake rather than three components downstream.
  `add_source` and `add_topic` now refuse anything that is not lower-case
  alphanumerics joined by single hyphens, within the column's 64 characters,
  reusing the pattern that already guarded the Medium tag. `sre-tab status`
  reports rows that predate the check and exits non-zero, because
  enforcement at add time binds only what is added after it and a slug cannot
  be rewritten in place without breaking every saved selection naming it.

  One dialect divergence fell out of writing it down: `medium_source` capped
  the *tag* at 64 characters and then prefixed `medium-`, so a 60-character
  tag made a 67-character slug — accepted by SQLite in development and
  refused by PostgreSQL in production. The composed slug is now checked too.

  The client was deliberately left as it is. Its fragility is contained
  rather than fixed, which is why the `it.fails` marker stays: the constraint
  now lives somewhere else, and a reader should be able to find that out.

  The original entry follows, because the reasoning is what made the choice.

- **Nothing constrains a slug's format at any creation path.** The catalogue
  is operator-seeded and every slug in it is kebab-case, which is why this
  read as a rule and got asserted as one. It is not enforced anywhere:
  `add_source` checks uniqueness, the feed URL, and the refresh interval;
  `add_topic` checks uniqueness alone; and `sources.slug`/`topics.slug` are
  plain `String(64)` with no CHECK constraint. The one strict slug pattern in
  the tree guards the Medium *tag* expansion (`app/cli/catalogue.py`), because
  that value is interpolated into a feed URL — it says nothing about the
  general `add-source` and `add-topic` paths.

  A slug is not an inert label. It goes in the URL, in a cache key, and in the
  query the server builds, so its shape is load-bearing in three places that
  each assume something different. The comma case above is the live
  consequence: `sre-tab source add --slug 'a,b'` produces a source the feed
  cannot filter to.

  Two ways to close it, and they are not equivalent:

  Enforcing a slug pattern at every creation path is the smaller change and
  matches how `validate_feed_url` was handled — make the invalid state
  unrepresentable rather than teach each consumer to cope. It does not repair
  slugs already stored, so it wants a check over the existing catalogue too.

  Making the frontend preserve arbitrary slugs — repeated query parameters
  (`?sources=a&sources=b`) instead of a comma-joined value — is also small and
  is robust to whatever the database actually holds. Its cost is that the
  browser URL format changes, so any bookmarked filter URL in the old format
  reads back as one slug rather than several. On a three-operator deployment
  that is close to free, but it is a user-visible change and should be a
  decision rather than a side effect. The wire format is unaffected either
  way: `fetchFeed` sends arrays through openapi-fetch, so this is purely the
  browser URL.

- **"Save as my default" inverts an empty selection** — **landed.** Found by
  the tests above, then decided rather than merely patched. `saveAsDefault`
  wrote `effectiveSelection`'s result straight into preferences, moving `[]`
  from the override side of the distinction to the saved side, where it means
  the opposite: the user's "show me nothing" was stored as "show me
  everything", two clicks from the feed, with no error. Worse than it sounds
  — it landed the user in precisely the state
  [preferences.py](app/services/preferences.py)'s default-selection rationale
  exists to prevent, where general news drowns the low-volume sources the
  product is for.

  Resolved by treating an empty selection as what it is: **a step, not a
  destination.** It exists so you can clear the chips and pick two rather
  than deselecting sixteen. The store has no way to say "my default is
  nothing" — an empty saved selection is how the server spells "no
  preference" — so the control no longer offers to save it, and says why in
  the filter bar rather than presenting a dead button. Making the state
  representable was considered and rejected: it is a schema change and a
  server-logic ripple to persist a state whose only value is transient.

  A second fault fell out of the same root, and is fixed with it.
  `saveAsDefault` wrote *both* dimensions from `effective`, which resolves an
  un-overridden dimension into the whole catalogue for rendering. Writing
  that back converts "follow the instance" into a pinned snapshot of today's
  catalogue, after which a source added later never appears for that user and
  nothing indicates why. It only bites once saved preferences are empty —
  which is exactly what the inversion above caused, so the two compounded.
  The patch now carries only the dimensions the user actually overrode;
  `PreferencesPatch` already treats an absent field as "leave alone".

  The general lesson is worth more than the fix: `effectiveSelection` returns
  a **display** value, lossy by design because it resolves *unset* into a
  concrete list so chips can render. Persisting a display value into a store
  with a different vocabulary is what inverted the meaning. Persist intent,
  not appearance.

<a id="things-that-are-true-but-unproven"></a>
## Things that are true but unproven

Not deferred work so much as deferred *evidence*. Each is believed correct
and has not been demonstrated, and saying so is cheaper than discovering it
during an incident.

- **The off-host copier against AWS proper, and across a real network.**
  `deploy/scripts/backup-offsite.sh` signs its own SigV4 requests with `curl`
  and `openssl`, and every S3 run behind it was against MinIO — path-style
  addressing throughout, because that is what a self-hosted store serves. The
  virtual-hosted path AWS prefers is implemented and has never been executed,
  and neither has Object Lock on anything but MinIO. The failure mode is at
  least the safe one: a wrong signature is refused, so a signing bug fails the
  run rather than producing a copy that is believed verified. Separately, the
  ssh transport was exercised against a second sshd and a second account on
  the *same* host — a real ssh connection, a real forced command, a real
  restricted key, and not a real network, so nothing there has met a link that
  drops halfway through a 2.5MB transfer.
- **The backup timer's `Persistent=true` catch-up.** Demonstrating it needs
  the host down across 03:22 UTC and then brought back. The backup *script* is
  well covered without it: `deploy/scripts/smoke.sh` runs the real `backup.sh`
  and the real `restore.sh` on every push, and asserts the dump, its `.sha256`
  sidecar, and a restore that brings back both a marker row and the Alembic
  revision. What no automated run covers is the scheduling around it — the
  timer firing on its own, and the catch-up after downtime.
- **The fetcher's accept-a-redirect branch, against a live server.** An
  https → https hop is followed with the destination re-validated and
  re-pinned in its own right, and that has unit coverage against a mocked
  transport including a relative `Location`. It has no real-world provenance:
  none of the nineteen candidate feeds surveyed for the catalogue redirects at
  all. The refusal branches are the ones with a real example behind them —
  `https://www.theguardian.com/uk/rss/` answers `301` to `http://`, which is
  where that whole class of trap was found.
- **Quadlet runtime behaviour beyond one Linux pass** — **a second host has
  now run it, and `Notify=healthy` was doing something nobody had measured.**
  CI machine-checks unit *generation* with `podman-system-generator --dryrun`,
  which catches a malformed key and nothing else.

  A full pass on a second Debian 13 host with podman 5.4.2 confirmed the
  ordering (`db` → `migrate` → `app` → `web`, in that order, from a cold
  install), the Podman secret plumbing, and `systemctl --failed` staying empty
  across stops — which is the `NoNewPrivileges` reasoning holding up somewhere
  other than where it was written.

  What it also found is that `Notify=healthy` was setting the deploy window,
  not merely gating readiness. The application's healthcheck lived in the
  image at a 30-second interval while the database's lived in its unit at 10;
  the first check runs one whole interval after start, so systemd held Caddy —
  ordered after the application — down for the entire wait. A documented
  "sub-second blip" measured 43.7 seconds on an application that was answering
  2.8 seconds in. The image is 10s now, which takes the `systemctl` wait from
  35.6s to 15.4s. See the deploy-window table in
  [deploy/README.md](deploy/README.md).

  A third cold install went further, because the least-privilege cutover
  needed it to: a host with no `/etc/sre-tab`, no secrets, and no volumes,
  taken through `install.sh`, `create-secrets.sh`, `create-roles.sh`, and
  `install.sh --start` with every unit on its new credential, then a
  `downgrade base` and a re-migration through the real migration unit, a
  backup, a session sweep, a restore reading both credentials from podman
  secrets, and a `git revert` rollback and re-application. `systemctl
  --failed` stayed empty throughout. That is the Podman secret plumbing,
  `Notify=healthy`, and the `After=`/`Requires=` ordering exercised a second
  time on a third host, and it is the first time either oneshot timer unit has
  been run against a live systemd install at all — by hand, which tests the
  job and not the schedule.

  Still not a soak: this is three cold installs and a handful of restarts, not
  weeks of uptime, and the backup timer's catch-up is still unproven above.

- **~20s of the deploy outage happens after `systemctl` returns, and nothing
  explains it yet.** New, and separated from the healthcheck item above
  because fixing that one did not touch this and in fact made it the majority
  of the window: total unreachability moved only 43.7s → 36.1s.

  What is known. During the tail a TCP connect to the published port is
  **black-holed rather than refused**, so it is not "no listener yet". Caddy's
  own log has it serving 50ms after its container starts, so it is not Caddy
  booting. The application is answering 2.8s in, so it is not that either.
  Something between the published port and the container is not carrying
  traffic, and the shape — silent drops after a container is recreated — points
  at the NAT layer rather than at any of the three services.

  The obvious next measurement turned out to be malformed, which is worth
  recording so nobody spends the afternoon on it. The observations came from
  the host's own loopback through podman's DNAT, and the first write-up
  hedged that an off-host client might not see the tail at all. There are no
  off-host clients: `sre-tab-web.container` publishes `127.0.0.1:8080:8080`
  deliberately, because TLS is terminated by the host's existing proxy, and
  that proxy reaches Caddy over loopback exactly as the polling did. So the
  hedge was backwards — nothing insulates users from this, it reaches them as
  502s — and opening the port to test it would have measured a topology this
  deployment does not have.

  The mechanism is narrowed, and it is not conntrack, which was the first
  guess. Two things serve `127.0.0.1:8080`. netavark installs a hostport rule
  — `ip daddr 127.0.0.1 tcp dport 8080 dnat ip to 10.89.61.20:8080`, pointing
  at Caddy's pinned address — and podman separately holds a *reservation*
  listener on the same port, visible as `conmon` in `ss -lntp`, so nothing
  else can take it while the container is down.

  Probing across a restart walks through all three states in order: `refused`
  while both are gone, then **`accepted then hung`** — a connection the
  reservation listener takes and never forwards, because the DNAT rule is not
  back yet — then serving. The tail is that middle state. It looks like an
  outage with a listener present, which is why it reads as black-holing from
  the client side and why nothing in the three services' logs mentions it.

  Not yet established: whether the ordering is fixable from the unit files at
  all, or is podman's to fix. `PublishPort=127.0.0.1:8080:8080` is the same
  line orbit-data uses, so anything learned here applies there too — and it is
  now the default rather than the only possibility, since `SRE_TAB_WEB_PORT`
  can move the host side. Nothing about the mechanism is port-specific: the
  hostport rule and the reservation listener are per-port, and both exist for
  whichever port is published. The figures above are that host's, on 8080, and
  have not been re-measured on another.

- **`requires-python = ">=3.12"` is a floor CI stopped testing today.**
  The five setup-python steps now take `python-version-file:
  .python-version` — the fix for a 3.14 that was installed and then silently
  not used — and the consequence is that CI exercises one interpreter, 3.14,
  where it previously exercised one interpreter by accident. The floor is
  not a guess: the full suite was run by hand on 3.12.13 in a separate
  environment for that change. It is simply never run again, so the first
  3.13-or-later syntax or stdlib behaviour to reach `app/` will be published
  in metadata that still promises 3.12, and nothing will say so.

  This one has a decision attached rather than only a measurement: a matrix
  job on the floor, which costs a second run of the suite on every push and
  keeps the promise honest, or `requires-python = ">=3.14"`, which stops
  making it. Either is small. Drifting is the option that costs something,
  and it is the one that happens by default. The reasoning is in
  [WORKLOG.md](WORKLOG.md).
- **The Containerfile's setuid inventory was counted on a base image that is
  no longer the base image.** The comment above the strip names eleven
  setuid and setgid files — mount, umount, su, passwd, chsh, chfn, chage,
  expiry, gpasswd, newgrp, and unix_chkpwd — counted on
  `python:3.12-slim-trixie`. Both stages moved to `python:3.14-slim-trixie`
  and nobody has counted them there.

  Nothing load-bearing rests on the number. The `RUN` strips whatever it
  finds and then asserts the end state rather than the exit status of the
  traversal, and ci.yml re-asserts it against the built image, so the
  property survives a base image with a twelfth file or none at all. What
  drifts is the comment — and the comment is what a reader consults when
  deciding whether the strip is still doing anything, which is the question
  `sre-tab.container`'s missing `NoNewPrivileges=true` makes them ask. A
  one-line item, worth folding into the next base image move.

<a id="documentation"></a>
## Documentation

- **The README's quickstart is executed on every push** — **landed.**
  `.github/workflows/docs.yml` extracts the commands from `README.md` itself
  rather than copying them, so the workflow cannot pass while the document it
  protects has stopped being true. Two wrong procedures preceded it:
  `install.sh --start` never recreated a removed network, and the documented
  upgrade sequence was wrong as written.
- **`deploy/README.md` is executable now, and CI still cannot run it** —
  **half landed, and the original entry was right for the wrong reason.** It
  said the expensive part was a runner with systemd. `ubuntu-latest` has
  systemd, root, and podman a package away, so that looked wrong — and then
  the job failed anyway, on something narrower: Ubuntu's `conmon` is built
  without journald support, and the three long-running units set
  `LogDriver=journald` deliberately, so `sre-tab-web.service` dies with
  `conmon failed: exit status 1` before a single procedure is exercised.

  Making it pass would mean overriding `LogDriver` for CI, which tests a
  deployment other than the one that ships. A green gate over the wrong
  artefact is worse than no gate, so the job was removed and the reason left
  in `docs.yml` where the next person to try will find it. What would close
  this is a runner whose conmon has journald: a Debian-based self-hosted
  runner, or podman from a repository that ships one.

  The markers and the harness are real and stay. The procedures run end to end
  on Debian 13 with podman 5.4.2 — verified, exit 0 through all seven blocks —
  and [CONTRIBUTING.md](CONTRIBUTING.md) carries the command.

  The other half of the original cost was two documented commands that could
  not run as written — `sudoedit /etc/sre-tab/app.env`, and a client-secret
  path written as `/path/to/…`.

  Resolved by naming them rather than by scaffolding around them. The secret's
  path is `${GITHUB_CLIENT_SECRET_FILE:?}`, which is a variable holding a
  *path* and so keeps the document's own rule that argv never carries the
  secret; and the configuration section now documents the non-interactive edit
  alongside `sudoedit`, which is what a configuration-management run does
  anyway. Both are improvements to the document in their own right, which is
  the test of whether bending it toward execution was legitimate.

  Eight blocks run: preparation, configuration, secrets, first start,
  verification, network replacement, an assertion that the recreated range
  starts above Caddy's pinned `.20`, and — since the published port became a
  setting — a staged proof that moving it moves the port and closes the old
  one. That last block is deliberately the only place the drop-in path is
  exercised outside a hand-run: CI's `podman-system-generator --dryrun` is
  pointed at `deploy/quadlet`, which never contains a drop-in, so it validates
  the shipped default and says nothing about a host that has moved its port.
  A journald-capable runner would close that gap along with the rest of this
  item.

  The verification block changed as a consequence of the deploy-window
  measurement above: it polls for `healthz` instead of requesting it once,
  because `systemctl` returning is not the all-clear. A document that told an
  operator to run a single request was telling them to run a flaky check.

  What is still not executed: the upgrade sequence, which needs a second
  published build to promote to, and the backup and restore procedures, which
  `smoke.sh` already covers through the same scripts.

  The procedure is once-only per host by design and the harness inherits that:
  `create-secrets.sh` refuses to run against an existing database password, so
  a re-run on a host that has already been installed fails at that step. CI
  gets a clean runner for free. Anyone reproducing this on a real host has to
  remove the secrets, the volumes, and the containers first — removing only
  the secrets leaves a database whose password nobody holds, which is exactly
  what that guard exists to prevent.
- **Make `Docs` a required check** — **landed, as a side effect of fixing the
  branch-protection rule.** Both of its check-runs — `README quickstart runs
  on a clean checkout` and `Relative links resolve` — are in the required set
  of eight, listed in
  [CONTRIBUTING.md](CONTRIBUTING.md#branch-protection). The rewrite that
  corrected the job-key/display-name mistake replaced the context list
  wholesale, so this was picked up in the same write rather than as its own
  task.

<a id="repository"></a>
## Repository

Consequences of the repository being public that are decisions rather than
tasks.

- **No licence file** — **landed.** `pyproject.toml` declared
  `license = "MIT"` while the repository granted nothing, so the only
  statement of terms lived in packaging metadata a reader never sees — on a
  public repository that is an inconsistency rather than an omission, since
  the metadata claimed terms the repository did not offer. `LICENSE` (MIT,
  © 2026 Mike Preston) now makes the existing claim true.
- **Read the branch-protection rule, and correct it if it needs correcting** —
  **landed, and it had never enforced anything.** GitHub keys a required
  status check on the check-run **context**, which for Actions is the job's
  `name:` whenever one is set. The rule had been created with the job *keys*
  — `python`, `postgres`, `audit`, `frontend`, `container` — which no
  check-run here has ever reported. The read finally succeeded once GitHub's
  incident of 17 August 2026 eased and confirmed exactly that, matching what
  the creating `PUT` response had recorded.

  It failed safe: a pull request waits on a status that never arrives rather
  than merging unchecked. But the real checks were not required either, and
  nothing would ever have surfaced it — every commit on `main` is a direct
  push, there has never been a pull request here, and required checks are not
  consulted on that path. The required set is now the eight reported
  check-run names, verified by set-differencing them against the check-runs
  the repository actually reports rather than by reading the rule back.

  `Publish, sign, and attest image` is deliberately excluded: it never runs
  on a pull request, and whether requiring a job skipped that way blocks the
  request or quietly passes was untested here, so it was excluded on the
  asymmetry rather than on a known deadlock.

  The repository's first pull request (#4) then exercised the corrected rule
  on a real merge path rather than by set-difference. All eight required
  contexts reported and passed, and the request came back `MERGEABLE` — which
  is the property the set-difference could only infer. It also measured half
  the asymmetry away: the excluded job *does* report on a pull request, as
  `SKIPPED`, so it is not the never-reports case that leaves a request pending
  forever. Whether protection would accept that `skipped` as satisfying a
  required context is still unmeasured, and stays that way — it can only be
  tested by requiring the job, which is the risk the exclusion exists to
  avoid.

  Worth knowing for the next reader of a rollup: `mergeStateStatus` came back
  `UNSTABLE` rather than `CLEAN`, because a third-party reviewer (CodeRabbit)
  posts a check that is not in the required set. `UNSTABLE` means mergeable
  with a non-required check outstanding; it is not a protection failure.

  The lesson generalises past this instance. **A job rename is a
  branch-protection change**, and nothing in the repository can detect it,
  because protection lives in GitHub's settings rather than in a file anyone
  reviews. [CONTRIBUTING.md](CONTRIBUTING.md#branch-protection) carries the
  read and fix commands for the next time a job is renamed.

- **Issue and pull-request templates, and nothing that makes the repository
  findable** — **landed, all four.** The templates exist
  (`.github/ISSUE_TEMPLATE/`, `.github/PULL_REQUEST_TEMPLATE.md`), and the
  repository carries sixteen topics, a homepage pointing at the live
  instance, and a social preview image.

  The preview was the last one and the only one with no API, so it is also
  the only one whose presence had to be established rather than read back
  from a script: `og:image` on the repository page resolves to
  `repository-images.githubusercontent.com`, which is where GitHub serves an
  uploaded preview — the default is `opengraph.githubassets.com`. The source
  is committed at `docs/images/github-social-preview.png`, which is worth
  knowing because **committing that file is not what sets the preview**.
  Uploading it under Settings → General is, the two can drift, and nothing
  here can detect it. If the rendered card ever stops matching the file,
  that is the reason.

  The original entry follows, because its reasoning is what made these one
  item rather than four.

- **Issue and pull-request templates, and nothing that makes the repository
  findable.** Neither template exists, which was the whole of this entry and
  is now the smaller half of it. The repository also carries no topics, no
  homepage URL, and no social preview image — read from its own metadata on
  1 September 2026, not inferred from the tree. So it is discoverable by
  name, by someone who already knows the name.

  One item rather than four because they share a cost and a condition. Each
  is minutes of work; the templates matter only once contributions arrive,
  and the other three are most of what decides whether any do.

<a id="product"></a>
## Product

The first three are v1 scope deferrals and are specified in
[prd-v1.md](prd-v1.md). The rest came from the production-readiness review
of 1 September 2026, and they are open for one shared reason rather than
seven: v1 was built for three operators who each hold a shell on the
reference host, so nothing a shell could already do was built a second time.
That is the right v1 and a narrow product. Most of what follows is the
difference between the two.

- **Per-device preferences (v2).** Already specified in the PRD: rows keyed
  `(user_id, device_id)` holding only explicit overrides, merged over the
  account profile on read. The v1 schema keeps account preferences separate
  from sessions precisely so this stays cheap.
- **Non-RSS sources** — **one has landed and is in production.** Hashnode
  needs sitemap parsing or GraphQL; anything else requiring a bespoke
  adapter follows the same rule. The fetcher rejects these at configuration
  time today rather than growing special cases.

  The CISA Known Exploited Vulnerabilities catalogue is the exception, and
  the shape it took is the part worth keeping. It is one JSON document of
  every entry CISA has added, and [app/ingest/kev.py](app/ingest/kev.py)
  turns each entry into an item linked to CISA's own record of that CVE;
  retention keeps the last ninety days, which on 17 September 2026 was
  ninety items. The parser is looked up by the source's configured
  `feed_url`, an exact match in `ADAPTERS` in
  [app/ingest/service.py](app/ingest/service.py), rather than inferred from
  the response. That needed no migration, and it keeps the property the
  RSS-only rule was protecting: what a body looks like never decides how it
  is parsed.

  **Deployed on 17 September 2026.** The merge (#39, `b734388`) was
  promoted to the reference host as `sha-b734388` by `7ef7b95`, the commit a
  rollback would revert. `sre-tab seed` then added `cisa-kev`, since a
  seeded source reaches an existing instance only when the seed is run
  again. Its first scheduled refresh, at 14:05 UTC, reported `ok`. That
  promotion was the first since 3 September, so it also shipped search,
  muted terms, and channel artwork, with their three migrations.

  **A URL key is right for one adapter and wrong for several.** It works
  here because the adapter reads exactly one document at exactly one
  address, so the URL *is* the format. Hashnode would be a format served
  from many addresses, one per blog. The second adapter is the point to add
  a `sources.format` column, constrained the way `api_tokens.scope` is,
  with `sources add --format` to set it, and to move the KEV source onto it
  in the same revision.
- **Richer authorisation.** v1 is a static allow-list of GitHub numeric IDs
  behind a single seam, so org or team resolution can replace it without
  disturbing the OAuth flow around it.

  The seam now has two callers rather than one, and that is a change in what
  the work costs rather than in what it is. `allowlist.is_authorised` used to
  run once per sign-in; API tokens re-check it on every request, because a
  long-lived credential that outlived its owner's removal from
  `ALLOWED_GITHUB_IDS` would be a way back in for exactly the person an
  operator had just removed. Replacing the static list with org or team
  resolution therefore puts a network call on the request path unless the
  answer is cached — which is the real design question this defers, and it
  did not exist while the only caller was the callback.
- **There is no five-minute path to a running instance.** The README's
  quickstart is development mode — SQLite, two processes, `npm run dev`, no
  container — and [deploy/README.md](deploy/README.md) is a Debian 13 host
  with rootful podman, quadlets, and systemd secrets. Between the two sits
  the arrangement most people who self-host anything actually run, and this
  repository has nothing to say to it: a `compose.yaml` over the published
  image and the same [deploy/Caddyfile](deploy/Caddyfile).

  The composition is not new work so much as new packaging. `smoke.sh`
  already stands the full stack up — PostgreSQL, migrations, the
  application, Caddy — on every push, and it is engine-agnostic on purpose:
  CI runs it under podman and `CONTAINER_ENGINE=docker` is a documented,
  supported path for a developer machine. Judged on reach per hour spent,
  this is worth more than any feature under it.
- **A denied sign-in ends in a JSON 403 that the README has to apologise
  for.** An account not on the allow-list reaches
  [app/api/v1/auth.py](app/api/v1/auth.py), which raises `HTTPException` —
  so a browser that has just completed a GitHub authorisation is shown a
  bare `403` body, which reads as a broken OAuth application, which is why
  [README.md](README.md) spends a front-page section explaining that it is
  not one. Documentation is standing in for an error message.

  The mechanism to fix it is already there and already used by the
  neighbouring branch: a cancelled flow calls `_landing_redirect`, which
  returns the browser to the landing page carrying a fixed `?signin=`
  outcome the frontend maps to a message. The denied flow should do the
  same, with an outcome whose message names the user's own numeric GitHub ID
  — the exact value `ALLOWED_GITHUB_IDS` wants, public information either
  way, and known at the point of refusal because authorisation happens after
  the profile fetch and before any row is written. Two things stay as they
  are: the failure limiter is still hit, because a grinder reaches this
  branch as easily as a first-time operator does; and how the ID travels to
  the page is the one open design question, since everything in that
  redirect is a fixed token today and this would be the first value in it.
- **`is_admin` exists, and nothing sets it or reads it** — **landed for
  sources**, as `/api/v1/admin` and Settings → Manage feeds, with
  `sre-tab users grant-admin` to set the flag. Still open: topics on the web,
  and adding an operator without editing `app.env`. The original entry
  follows.

- **`is_admin` exists, and nothing sets it or reads it.** The column is on
  `users` with a `false` server default and `MeResponse` carries it to the
  client. That is the entire implementation. Adding an operator means
  editing `app.env` and restarting the unit; adding a source means a shell
  in the container. A small admin API behind that flag — sources add,
  enable, disable, and set-topics, plus topics and refresh status — with a
  page under Settings closes both, and the two expensive prerequisites are
  built: CSRF is structural on mutating routes, and the add-time URL check
  is `validate_feed_url`, which the CLI path already goes through.

  **Re-read
  [Security findings this deployment absorbs](#security-findings-this-deployment-absorbs)
  before writing any of it, as a checklist rather than as background.**
  Several entries there are held open on the stated condition that no route
  adds a feed. This is that route. Each of those findings changes severity
  the day it merges, and the route being admin-only is not a detail of the
  design but the thing that decides how far each one moves.
- **Ninety days of retained items and no way to search them** — **landed,
  as specified.** `feed_retention_days` defaults to 90, so there was a real
  corpus behind the feed and the only way to reach anything in it was to
  scroll. `GET /feed?q=` is a `tsvector` over title and summary with a GIN
  index on PostgreSQL and a case-folded `LIKE` per term on SQLite, applied
  as one more predicate inside the existing keyset query rather than as a
  second endpoint beside it — the read-state filter's shape and, for the
  same reason: a predicate in the `WHERE` of the statement that already
  runs keeps pages full and cursors honest, where filtering the page after
  it comes back does neither.

  Two things settled while building it that the entry above did not
  anticipate. `plainto_tsquery` rather than `websearch_to_tsquery`, because
  the latter's quoted phrases and `-` exclusions have no honest counterpart
  in the SQLite branch, and an engine divergence in *semantics* is worse
  than the one in recall that stemming already costs. And the ordering
  stays `published_at` descending rather than becoming relevance: the cursor
  *is* `(published_at, id)`, so ranking needs a different key and
  invalidates every cursor already issued.

  The index is the part that needed a guard rather than a test.
  PostgreSQL uses an expression index only when the indexed expression
  matches the query's character for character, and a divergence between the
  two produces no error anywhere — the index builds, `CREATE INDEX` reports
  success, and every query is a sequential scan. `tests/postgres/test_search.py`
  therefore asserts the *plan*, with `enable_seqscan` off so the question is
  "can this index serve this query" rather than "does the planner prefer it
  on a small table". Confirmed by diverging the expression on purpose and
  watching it go red.
- **The pitch is that the data lives on your own server, and there is no way
  to get it out.** `DELETE /api/v1/me` exists, so an account can be
  destroyed, and nothing exports it first. `GET /api/v1/me/export` returning
  preferences, bookmarks, and read state as JSON is the user's half. The
  operator's half is OPML, both directions, in the CLI: the catalogue is
  seeded by `sre-tab seed` or assembled one `source add` at a time, and an
  import would turn standing an instance up around somebody's existing
  reading into a single command. **The operator's half has landed**, on the
  web as well as in the CLI; the user's half is still open.
- **Four things missing from the first screen, none of them deep** — **one
  of the four has landed.** Sources rendered an icon and no source had one:
  [ItemCard.tsx](frontend/src/components/ItemCard.tsx) returned early
  without an `icon_url`, and the seed catalogue set it on nothing, so the
  affordance was built and never fired. Ingest now discovers the channel's
  own artwork and the API coalesces it behind the operator's value, so the
  affordance fires without the catalogue having to carry a URL per source —
  see the entry under [Reading experience](#reading-experience) for why the
  discovered value is held apart from the configured one. There is no
  mark-all-read for the
  current filter, which is the first control a reader with an unread filter
  reaches for. Per-source freshness is operator-only — `sre-tab status`
  knows when each source last fetched and no API field carries it, so a user
  cannot tell a quiet source from a broken one. And
  [app.css](frontend/src/styles/app.css) holds exactly one media query, at
  42rem, which makes the chip bar on a phone unverified rather than
  known-bad.

  **The filter bar now collapses, and that closes none of the four.** It is
  a disclosure over the chips whose state is kept per device, so a reader can
  make the first screen small; the icons, mark-all-read, and per-source
  freshness are untouched, and the second breakpoint is still one media query
  away — collapsing is a control the reader operates, not a layout that
  responds. What it does settle is the smaller claim in the sentence above:
  the expanded chip bar has now been looked at at 375px, at 42rem, and above,
  so it is neither unverified nor known-bad. It is legible and it is large,
  which is why the collapse is worth having and why the breakpoint still is.
- **A `/metrics` endpoint.** Prometheus exposition is among the commoner
  self-hosting asks, and it costs this project nothing it has promised:
  a scrape is a local pull, so "nothing phones home" survives it intact.
  It ranked below the `OnFailure=` alert unit in
  [Operations](#operations), which has since landed and closes the same loop
  for the reference deployment without a new dependency, a new route, or a
  scraper to run. What a `/metrics` endpoint would add over it is history and
  a graph rather than a page at the moment of failure — worth having, and
  worth less than it was a change ago.

<a id="reading-experience"></a>
## Reading experience

Seven asks from 3 September 2026, recorded with the order they should land
in rather than as seven independent entries, because the order is the part
that took thinking and most of the items are obvious once placed.

One structural fact decides it. Six of the seven are the same shape:
[`_apply_filters`](app/services/feed.py) is the only place the feed narrows,
it is private with exactly one caller, and search, muted words, muted tags,
and a language filter all belong inside it — predicates in the `WHERE` of the
statement that already runs, which is how the read-state filter went in and
for the reason given there. So the question is not which of these is most
wanted. It is which predicate to build first, and what the next one then
gets for nothing.

- **Wide screens waste space, and it is not a layout problem** — **landed.**
  [app.css](frontend/src/styles/app.css) capped `.shell__main` at 1180px and
  lays the grid out as `repeat(auto-fill, minmax(20rem, 1fr))`. Eleven
  hundred and eighty over three hundred and twenty is three. The columns are
  not the constraint and the empty margin is not a gap in the design — both
  are that one cap, so the change is one declaration plus a decision about
  whether the ceiling is a constant, a second breakpoint, or a preference
  beside `layout`.

  The cap is now `--shell-max`, at 106rem — five columns and the shell's own
  padding — so the bar and the grid still share an edge and a 2560px display
  gets five columns rather than seven. Measured against the real stylesheet
  at 1920×1080: 1180px was three columns, 106rem is five, and the shell goes
  from 61% of the viewport to 88%.

  **What it collides with is real, smaller than it first looked, and left as
  it is.** `max_visible_cards` doubles as the page size
  ([FeedPage.tsx](frontend/src/routes/FeedPage.tsx)), and the sentinel that
  triggers `loadMore` carries a 400px root margin — so shortening a page by
  widening it moves the sentinel up. Measured rather than reasoned about,
  because the first estimate here was wrong in both directions: at 1920×1080
  a 25-item page is five rows and 1361px, which leaves the sentinel 54px
  *inside* the trigger zone, so the second page is fetched on arrival with no
  scrolling at all. It is not the runaway that suggests. Fifty items is
  2739px and puts the next trigger 1324px below the fold, so it fires exactly
  once and settles.

  One extra request on arrival, for a viewport that genuinely holds more than
  five rows, is close enough to correct that changing it needs its own
  argument. What it does mean is that the preference and the column count are
  coupled and only one of them is visible to the reader — which is the
  argument, when someone wants to make it.

- **Search is the keystone, not the first feature** — **landed.** The
  design was already specified under [Product](#product), and that entry now
  carries what building it settled. What this one claimed was its
  *position*: built as a reusable text predicate rather than as a search
  feature that happens to contain one, it is most of the muted-words work as
  well, and the two differ by a negation. Built the other way round — muting
  first, search second — the same expression gets written twice, and the
  second copy has to agree with the first about stemming, case folding, and
  what a word boundary is on two engines.

  `search_predicate` is that shared piece, and muting is now the smaller
  half of the entry below rather than the whole of it.

- **Muted words, which is that predicate negated** — **landed, both
  kinds.** `user_muted_terms(user_id, kind, term)` follows the shape
  `user_preference_topics` already sets, and `PreferencesPatch` carries
  `muted_words` and `muted_tags` as replace-the-whole-list fields beside
  `topics` and `sources` — the contract those two already have.

  What building it added to the entry above is mostly about the direction
  a mistake runs. A search that matches too little shows a reader an empty
  page they asked for; a mute that matches too much removes items
  *silently*, with nothing on screen to say which or why. Three things
  follow. Terms that normalise to nothing are dropped rather than stored,
  because an empty term is a substring of every item and the API's length
  bound cannot catch it — validation runs before normalisation, so `"   "`
  arrives valid and leaves empty. A muted tag naming no topic is a 422,
  unlike a muted word, because a preference that reports success and mutes
  nothing is worse than a refusal. And bookmarks are never muted, which is
  the argument `prune_feed_items` already makes for exempting them from
  retention.

  It also forced the shared predicate to be built properly rather than
  claimed. `search_predicate` had been raw `text()`, which cannot be
  negated — `~` on a `TextClause` trips an assertion inside SQLAlchemy —
  so the PostgreSQL branch was rebuilt from expressions with
  `literal_column`, which renders identically and therefore still matches
  the index. The plan assertion is what confirmed that, rather than the
  resemblance.

  The remaining half is that muting is the one narrowing with no evidence
  of itself on the feed. The filter bar now says how much is muted
  whenever anything is, and says something stronger when every word of the
  current search is also a muted word — provable rather than heuristic, so
  the reader is told the page is necessarily empty rather than left to
  wonder.

  **Muting by tag shipped with it and is nearly useless until the tag entry
  below lands.** Topic links come from the *source*, asserted onto every
  item of every batch by
  [`upsert_items`](app/ingest/store.py), so `uk-news` is on everything the
  Guardian publishes including the ones about Nvidia. The first tag anybody
  mutes is therefore a tag that mutes an entire publication — which the
  source filter has always done — and the honest conclusion a reader draws
  from that is that muting does not work. Words first, and the Settings
  screen leads with them and says so where the topics are: "topics come
  from the source rather than from the article". Tags become the durable
  answer to "no football, ever" only after topics describe the item rather
  than its publisher.

- **Feeds carry a channel image and nothing reads it** — **landed.**
  `ParsedFeed` now carries the channel's artwork alongside its version and
  title ([parse.py](app/ingest/parse.py)): RSS `<image><url>`, Atom `<logo>`
  then `<icon>`, made safe by the same guard every other feed-supplied URL
  goes through. Cards fall back to it, and the source-icon quarter of the
  first-screen entry under [Product](#product) closes with it.

  **It went to `source_status`, not to `sources`, and that was the whole
  decision.** `sources.icon_url` existed and was the obvious target, and
  writing it from the refresh loop would have broken the two properties
  `source_status` was split out to protect: that the operator and the
  refresh loop never contend for a row, and that `sources.updated_at` keeps
  meaning "the operator changed the configuration" rather than "a feed was
  polled". So `source_status.discovered_icon_url` holds what a fetch found,
  `sources.icon_url` holds what an operator set, and the API coalesces in
  that order — which also gives the operator an override for free, and
  lets them clear one without losing what the feed says about itself.

  The cost is one more column on a join the feed already makes: outer,
  because `source_status` only exists once a source has been polled, and an
  inner join there would drop every item from a source whose first refresh
  had not finished — a feed silently losing a publication rather than an
  icon.

  **Caching those images on this server is still a separate item and a
  larger one, and is not part of what landed.** It would be the first write
  path that stores third-party bytes:
  a volume, hash-addressed retrieval, magic-byte validation, a size cap, and
  an explicit declaration that the store is disposable — which it is, being
  re-fetchable, and which is what keeps it out of backup scope. It should
  not be bundled with the fallback, which needs none of that.

  The payoff, when it does come, is not the missing thumbnails. `img-src`
  is `'self' https:` in both [middleware.py](app/middleware.py) and
  [deploy/Caddyfile](deploy/Caddyfile), so every card on the page currently
  fires a request at the publisher's CDN and every reader's address reaches
  a third party as the price of a picture. Serving the images from here is
  what allows `https:` to come *out* of that directive. For a project whose
  pitch is that the data lives on your own server, that is the argument.

- **Non-English items, where the ask is translation and the answer is
  probably detection** — **detection has landed; translation has not.** An
  occasional Portuguese post in a developer feed is unwanted rather than
  untranslated: a `feed_items.language` column set at ingest, plus one more
  predicate, removes it, and costs a fraction of what the alternative costs.

  Built as this said, with three things settled on the way.
  [app/ingest/language.py](app/ingest/language.py) runs fastText's
  `lid.176` over title and the first 300 characters of summary, and stores
  a code only above 0.8 confidence — both numbers measured on 342 live
  items rather than chosen. **The filter fails open:** `NULL` is "not
  sure", and the feed never hides it, so "English only" cannot hide a
  two-word English headline. **It is an allow-list, not a fourth mute
  kind**, because the reader's question is "only these", not "never this,
  then this, then this". And **fasttext-predict has no Python 3.14 wheel**,
  so the image's builder compiles it; pure-Python py3langid and the
  Rust-backed lingua were measured as the alternatives and were weaker on
  developer headlines.

  **Next, if detection proves too coarse: learn each author's languages.**
  On dev.to the first path segment is the author
  (`dev.to/josimarzin/epilogo-…`), and most authors write in at most two
  languages. A per-author tally of confident detections would let a short,
  undetermined title inherit its author's usual language — which is exactly
  the case the confidence floor currently lets through. It needs a table
  keyed by host and first segment (the reduction `url_mute_term` already
  performs) and a rule for how many confident items make a tally
  trustworthy. Not built, because nothing yet says the floor lets through
  enough to matter.

  Translation proper is a positioning decision and should be taken as one
  rather than discovered halfway through building it. An external
  translation API is the first thing in this system that would send a
  reader's content off the host, which contradicts the pitch unless it is
  operator-keyed, documented, and off by default. A local model — Argos,
  CTranslate2 — keeps the promise and is a large dependency to weigh against
  a unit capped at `MemoryMax=768M`. Neither is ruled out. Both are more
  than "occasionally there is a German headline" is asking for.

- **Topics describe the publisher, not the article** — **the URL half has
  landed; the categories half has not.** What building it settled is
  recorded after the three paragraphs that left it open. Rewritten 17
  September 2026, after four links from one morning made the case better
  than the original entry did: a BBC cricket video and two BBC articles all
  carrying `uk-news world-news`, and a Guardian story carrying `uk-news`
  because everything the Guardian publishes carries it.
  [`upsert_items`](app/ingest/store.py) re-asserts the source's topics onto
  every item in every batch, so `uk-news` is a fact about the feed rather
  than about the story.

  **The signal is the URL, not the headline, and that is the change.** This
  entry used to call for a keyword ruleset over title and summary. That is
  the weaker of the two and should not be built first. A path segment is
  the publisher's own classification — already fetched, already stored,
  already normalised — where a keyword is an inference, and "cricket" in a
  headline matches a mobile network and a bat manufacturer as readily as a
  match report.

  Measured against the two general-news sources in the catalogue on 17
  September. The BBC's feed held thirty-two items and not one `<category>`
  element anywhere in the document; twenty-four of them were
  `/news/articles/<opaque>` and two were `/news/videos/<opaque>`, which
  give a rule nothing to read. That looks like a failure and is not, because
  those twenty-six genuinely are UK and world news and are already tagged
  correctly. The four the path does name were `sport/cricket`,
  `sport/cricket`, `sport/football`, and `sport/athletics` — precisely the
  leakage, and precisely the complaint. The rule to write is not "classify
  every item", it is "reclassify the ones the publisher has already
  classified", and read that way the coverage is four out of the four that
  are wrong.

  The Guardian is the larger correction and the easier one. Nine of its 137
  items sat under `/uk-news/`. The other 128 were football, music, film,
  lifeandstyle, commentisfree, games, and food, and every one of them
  carries `uk-news` today and nothing else. Its items also carry 854
  `<category>` elements between them, a little over six apiece.

  **The first path segment is a per-host property, not a universal one.**
  Dev.to is the counterexample and it is unanimous: all twelve items in one
  fetch were `dev.to/<author>/<slug>`, two segments, the first never a
  topic. A generic read-the-section-from-the-path rule would mint twelve
  tags for twelve items and go on minting one per author for ever. So the
  ruleset is keyed by the link's host, and a host whose paths carry no
  section simply has no rules rather than bad ones.

  Host rather than source, which is what this entry first proposed, and
  the change costs nothing. An aggregator links to the article, so a
  Lobsters or Hacker News item pointing at `arstechnica.com/security/...`
  is classified by Ars's rules — which keying by source could never
  express, because the source is Lobsters and Lobsters has no sections. It
  also takes a join out of the re-tag pass, which then needs
  `feed_items.canonical_url` and nothing else.

  **Muting by URL prefix, which is a different predicate from muting by
  tag** — **landed**, as `MuteKind.URL` and `muted_urls`, with what
  building it settled recorded after the three paragraphs that specified
  it. "No more `dev.to/jrandom`" is a real ask and the topic catalogue is
  the wrong home for it — an author is unbounded vocabulary, and a settings
  screen listing every author anyone has ever muted is not a list a reader
  can browse. A third `MuteKind`, matched as a prefix against
  `feed_items.canonical_url`, needs no catalogue entry, no `topics` row, and
  no ingest work whatever, because the column is already there and already
  canonical. It sits in `_apply_filters` beside the other two, which is what
  the six-of-seven argument at the top of this section predicts.

  It also reaches somewhere nothing else does. On an aggregator the link
  host is not the source, so a bare-host term mutes `medium.com` *inside*
  Lobsters and Hacker News — which neither the source filter nor a tag can
  express. That is the argument for allowing a bare host rather than
  insisting on a path segment, notwithstanding that on the BBC or the
  Guardian a bare host only duplicates the source filter.

  **"Prefix" means component boundaries, not a string prefix.** Compared
  as raw text against `canonical_url`, a mute for `medium.com` would also
  match `medium.com.evil.example`, and `dev.to/jrandom` would also match an
  author called `jrandom2` — both promised as exact and both quietly wider.
  So the host is compared as a host, by the same normalisation the topic
  ruleset's `_host` applies (case-folded, a leading `www.` removed, nothing
  else), and the path matches only on a segment boundary: `dev.to/jrandom`
  is the URL `/jrandom` itself or anything under `/jrandom/`. In SQL that is
  an equality plus a `LIKE` on the term with its trailing `/` appended —
  and the `/` is also what closes the host case, since
  `https://medium.com/` is not a prefix of `https://medium.com.evil.example/`.
  Autoescaped as the word mutes are, and asked of both schemes, since
  `normalise_url` keeps `http` and `https` distinct on purpose. One
  consequence to state rather than discover: a term names one host
  exactly, so `alice.medium.com` is a second term, not something
  `medium.com` covers.

  **The pasted URL has to reach the reduction before it meets a bound.**
  A reader will paste a whole article URL, and `MutedTerms` in
  [me.py](app/api/v1/schemas/me.py) validates `max_length=64` before any
  service code runs — so an ordinary URL would be a 422 rather than a mute.
  The fix is not a wider column. A path mute gets its own field with its
  own input bound, `MAX_URL_LENGTH`, and the service reduces what arrives
  to host plus the first path segment before anything is stored; that is
  both what the reader meant by pasting an author's post and what fits the
  existing column. A reduced term that still exceeds 64 is a 422 that says
  so, rather than a truncation that mutes something else.

  **What building it settled.** All three paragraphs above held, and the
  reduction is where the rest turned up. It runs the pasted text through
  `normalise_url` and then `link_host` (the topic ruleset's `_host`, made
  public for it), because the term is matched against a column that
  function wrote, and reading the URL by any other rules would give a term
  in a different dialect from the thing it is compared with. That also
  refuses IP literals, credentials, and non-`http(s)` schemes for free.

  The reduction has to be **idempotent**, and that was not in the spec.
  The field is replace-the-whole-list, so every save sends every stored
  term back and the server reduces each one again. Two inputs failed
  that. A port did: `http://example.com:443/x` stored as
  `example.com:443/x` is re-read as `https`, where 443 is the default, and
  loses its port on the next save. And `www.www.example.com` did, because
  `link_host` strips exactly one `www.`. Both are refused rather than
  special-cased; neither shape turns up in a real feed, and refusing is
  what keeps a stored term meaning one thing. An empty first segment
  (`example.com//x`) is refused too, since it would otherwise reduce to
  the bare host and mute the whole site.

  **Matching ignores case, path included.** It is wider than RFC 3986,
  but the segment being muted is an author or a section, and a mute of
  `dev.to/jrandom` missing `/JRandom/` would be the quiet failure this
  whole feature is written against. `normalise_url` guarantees ASCII, so
  Python's `lower` and SQL's agree.

  **The predicate is not the one specified, and review is why.** As
  written above — an equality or an autoescaped `LIKE` per term, for both
  schemes, with and without `www.` — it came to twelve clauses a term in
  one flat `OR`. SQLite parses that as a tree as deep as it is long and
  refuses one deeper than a thousand, so from about 84 URL mutes every
  feed request failed, for a list the API had accepted. Codex found it
  on PR #47; the test for a hundred and one being refused could not,
  because it never ran a feed at a hundred. What shipped asks
  `user_muted_terms` itself, in a correlated `NOT EXISTS`, so the
  statement is the same size at one mute as at a hundred. The URL is
  keyed by one `CASE` that strips the scheme and one `www.` —
  `link_host`'s rule, in SQL — and the term must equal the start of that
  key with `''`, `/`, or `?` after it. That is `substr` equality rather
  than `LIKE`, so there is nothing to escape; the `%` and `_` tests stay,
  so going back to a `LIKE` cannot quietly reintroduce wildcards. The
  `?` boundary was needed either way: `dev.to/jrandom?page=2` is neither
  the term nor under `/jrandom/`.

  One consequence to state rather than discover: "host plus first
  segment" is literal, so pasting a Hacker News discussion link mutes
  `news.ycombinator.com/item`, which is every Hacker News discussion.
  Settings previews the reduction before saving for that reason, and sends
  what was pasted rather than its own reading of it — the server's
  reduction is the one that is stored, so a difference between two URL
  parsers costs a preview that was slightly off, never a mute of
  something nobody pasted.

  **What still needed deciding, and one answer had moved.** Nothing in the
  store ever *removes* a topic link, so a corrected rule has no path. That
  is sharper than when it was first written, because a path ruleset is a
  thing one iterates on. The cheapest fix is a provenance discriminator on
  `feed_item_topics` — the source asserted this link, or a rule did — so a
  re-tag can delete and reinsert its own links without touching the
  operator's. One column and one revision, and it is what makes the ruleset
  safe to correct rather than a one-way door.

  The ninety days of retained items are still a backfill rather than a
  migration, and it is now a cheap one — which is the strongest argument for
  taking the path before the categories. `canonical_url` is stored, so
  re-tagging the whole retention window is a local pass over the database
  with no network at all. Item categories are not stored: `ParsedEntry`
  ([parse.py](app/ingest/parse.py)) has no field for them, so that half
  needs a parse change *and* a re-fetch of a window the publishers no longer
  serve. The same feature, two orders of work, and only one of them can be
  applied to what is already held.

  And `_effective_topics` skips narrowing whenever a selection covers every
  enabled topic, on the stated grounds that an unclassified item vanishing
  from a source the reader explicitly enabled "would read as data loss
  rather than as a filter" ([feed.py](app/services/feed.py)). Keeping the
  rules **additive** is what holds that comment defensive rather than
  load-bearing: every item keeps its source topics, so none can end up
  carrying only rule-derived ones, and adding `sport` to the catalogue
  cannot make anything disappear for a reader who had selected everything.
  Additive is also already enough for the ask, because the tag mute is a
  negated `IN` — an item carrying `sport` is excluded even though it still
  carries `uk-news`. Subtraction is a per-rule opt-in to weigh later rather
  than a policy to adopt now: a Guardian `/politics/` piece genuinely is UK
  news, and a rule that took `uk-news` off it would be wrong in the same way
  the current behaviour is.

  **What building it settled.** Both answers above were taken as written.
  `feed_item_topics.origin` is `source` or `rule`, added by revision
  `f41d7b6a0c92` as `NOT NULL` with a server default of `source` — not a
  guess about history, since every existing row was written from a source's
  topic list — and `sre-tab retag` is the backfill: it re-derives the rule
  links for the whole retained window from `canonical_url` alone, deletes
  and reinserts only `origin='rule'` rows, and takes `--dry-run`. The
  ruleset in [topicrules.py](app/ingest/topicrules.py) is literal first
  segments in a dict keyed by host, never patterns, and covers the BBC, the
  Guardian, and Ars Technica; the catalogue gained eight slugs, `sport`
  among them, because a section it cannot name is one the rules must
  discard. Two things the entry did not foresee. Precedence could not be
  left to insertion order: when an operator adds to a source a topic that a
  rule had already derived for one of its items, the source's write
  promotes that row to `source`, one way, or the next re-tag would delete
  the operator's link along with the rule's. And `retag` holds none of the
  scheduler's advisory locks, so a refresh can write the same pair between
  its read and its insert; the insert is conflict-ignore, rather than a
  primary-key failure that aborts the whole pass over a row that is already
  correct.

  **What remains open.** The categories half, unchanged: `ParsedEntry`
  still has no field for an item's `<category>` elements, so it needs a
  parse change first and can only ever describe items fetched after one.
  And subtraction is still a per-rule opt-in to weigh rather than something
  the ruleset can express — every rule adds and none removes, so every item
  keeps its source's topics and `_effective_topics`' short-circuit stays
  defensive.

  **The motivation is volume, not artwork, and the difference was worth
  checking.** The ask arrived with the observation that sport items always
  carry an image and so crowd out everything else. The artwork half does not
  survive measurement: four of four BBC sport items carried a thumbnail and
  so did twenty-seven of twenty-seven of its news items, all 137 Guardian
  items carried `media:content`, and
  [ItemCard.tsx](frontend/src/components/ItemCard.tsx) falls back to the
  channel image anyway, so a card without a picture is rare whatever the
  section. What holds is the volume — about an eighth of the BBC feed and a
  tenth of the Guardian's, in a uniform grid where a card the reader does
  not want costs exactly the room of one they do. That is sufficient on its
  own, and which half of the argument survived is worth recording.

- **The page never says that anything new has arrived.** It should, and it
  is last of the seven for a structural reason rather than a priority one: a
  count that does not apply the reader's filters will announce forty new
  items when thirty-eight of them are muted football, and every predicate
  above changes the answer.

  That is a sequencing hazard rather than a hard dependency, and naming the
  mitigation is the point of writing it down: built as a count that calls
  `_apply_filters` rather than growing a second copy of the narrowing, it
  inherits each predicate above as that predicate lands, and can be built at
  any point after the first of them. The query itself is cheap — items newer
  than the newest one held is the same `(published_at, id)` seek the feed
  already makes, in the other direction. The banner has a precedent in the
  volume notice, and `reload` and the `r` shortcut already exist to act on
  it. Nothing should poll faster than a few minutes:
  `source_default_refresh_minutes` is thirty, so a tighter interval asks a
  question whose answer cannot have changed.
