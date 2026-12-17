# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- **Compose**: `dev_reparto_m8` pins `tepochtli/fa-auth-m8:2.5.2`,
  published and read back 2026-12-17. It carries `D-X13-3`
  ([fa-auth-m8#161](https://github.com/mano8/fa-auth-m8/issues/161)): a
  cancelled or failed provider sign-in, such as a cancelled Google consent,
  returns to the client's `#auth_error` instead of stopping on a `422`. No
  migration and no settings key.

## [2.2.7] - 2026-12-16

Dependency patch release: the `fa-auth-m8` 2.5.1 repin (red-team `R20`) and
the `auth-sdk-m8` 3.4.1 cascade, with the unreleased `R6` compose fixes. No
code, route, schema or contract change: `SERVICE_VERSION` moves to `2.2.7`,
the contract stays `reparto-docente-m8@2.0.0`, range `>=2.0.0 <3.0.0`.

### Changed

- **Dependencies**: `fastapi-m8` floor `>=4.8.1`; the lock, `constraints.txt` and
  `constraints-all.txt` move narrowly to `fastapi-m8` 4.8.1 and `auth-sdk-m8`
  3.4.1 (both published and read back 2026-12-15), with hashes equal to
  PyPI's. No code change.
- **Compose**: `dev_reparto_m8` pins `tepochtli/fa-auth-m8:2.5.1` (the 72-byte
  password limit, red-team `R20`; published and read back 2026-12-15).

### Security

- **Settings errors**: through `auth-sdk-m8` 3.4.1, the service settings
  inherit `hide_input_in_errors=True`, so a settings validation error never
  prints a configured value.
- **Compose**: the `dev_reparto_m8` public Traefik router no longer forwards
  `/reparto/metrics` (red-team `R6`). Its rule now ends with
  `&& !PathPrefix(`/reparto/metrics`)`, as `fa-ui-m8`'s
  `dev_local_full_ui_m8` does. The internal router on the `api` entryPoint
  still serves it. No code, route or contract change.
- **Compose**: `dev_reparto_m8`'s Prometheus scrapes `reparto_service` at
  `/reparto/metrics` on the Docker network (it had no reparto job). The
  target is up when `METRICS_ENABLED=true` in `reparto.env`.

## [2.2.6] - 2026-12-08

Dependency patch release: the `fa-auth-m8` 2.5.0 cascade (OAuth). No code,
route, schema or contract change: `SERVICE_VERSION` moves to `2.2.6`, the
contract stays `reparto-docente-m8@2.0.0`, range `>=2.0.0 <3.0.0`.

### Changed

- **Dependencies**: `fastapi-m8` floor `>=4.8.0`; the lock, `constraints.txt` and
  `constraints-all.txt` move narrowly to `fastapi-m8` 4.8.0 and `auth-sdk-m8`
  3.4.0 (both published and read back 2026-12-08). Through them the token's
  `full_name` and `avatar` are normalized (an `avatar: ""` becomes `None`)
  and provider ids are an open set. No code change.
- **Compose**: `dev_reparto_m8` pins `tepochtli/fa-auth-m8:2.5.0` (the OAuth
  release, published and read back 2026-12-08).

## [2.2.5] - 2026-12-07

Compose-only patch release: the `fa-auth-m8` 2.4.0 cascade. No code, route,
schema, dependency or contract change: `SERVICE_VERSION` moves to `2.2.5`, the
contract stays `reparto-docente-m8@2.0.0`, range `>=2.0.0 <3.0.0`.

### Changed

- **Compose**: `dev_reparto_m8` pins `tepochtli/fa-auth-m8:2.4.0` (the
  account-security release, published and read back 2026-12-07).

### Security

- **The stack trusts only its own proxy.** Traefik now has the fixed address
  `172.16.0.2` on `m8_reparto_network`, every other container gets one from
  `172.16.1.0/24` (`ip_range`), and `auth.env.example` sets
  `TRUSTED_PROXY_IPS=172.16.0.2/32`. The auth service's default,
  `172.16.0.0/12`, trusts every Docker bridge, so a sibling container could
  forge `X-Forwarded-For` for a fresh per-IP login budget. An operator's real
  `auth.env` needs the line too; the stack README explains it.

### Fixed

- **Env templates** (key names only): `auth.env.example` now carries every
  setting the `fa-auth-m8` templates document, the added ones commented at
  their documented value, including `LOGIN_IP_RATE_LIMIT_REQUESTS` and
  `API_KEY_INTROSPECTION_ANTIABUSE_PER_MINUTE`. The local Google callback
  example uses the auth service's `/user` prefix, which `fa-auth-m8` 2.4.0
  requires (`GOOGLE_OAUTH_REDIRECT_URI` is mandatory with Google, https
  outside `ENVIRONMENT=local`).

## [2.2.4] - 2026-12-06

Dependency patch release: the `auth-sdk-m8` 3.3.0 / `fastapi-m8` 4.7.0
cascade. No route, schema or contract change: `SERVICE_VERSION` moves to
`2.2.4`, the contract stays `reparto-docente-m8@2.0.0`, range
`>=2.0.0 <3.0.0`.

### Changed

- **`fastapi-m8` floor `>=4.6.2` → `>=4.7.0`** in
  `reparto_service/requirements_base.txt`; the lock, `constraints.txt` and
  `constraints-all.txt` move narrowly with `pip-compile --upgrade-package`
  (Python 3.14) to `fastapi-m8` 4.7.0 and `auth-sdk-m8` 3.3.0.
- **Compose**: `dev_reparto_m8` pins `tepochtli/fa-auth-m8:2.3.0` (published
  and read back 2026-12-06).
- **Compose env templates**: every stack's `auth*.env*` template documents
  the two-secret `PRIVATE_API_CONSUMERS` form beside the key (fa-auth-m8
  2.3.0): an entry's `secret` may list the current and the next secret, so a
  consumer's secret rotates with no `401`/`503` window.

## [2.2.3] - 2026-12-06

Dependency patch release: the `fastapi-m8` 4.6.2 / `auth-sdk-m8` 3.2.3
cascade. No route, schema or contract change: `SERVICE_VERSION` moves to
`2.2.3`, the contract stays `reparto-docente-m8@2.0.0`, range
`>=2.0.0 <3.0.0`.

### Security

`pip-audit -r reparto_service/requirements_prod.lock` reported known
vulnerabilities in four shipped packages. Moved narrowly with
`pip-compile --upgrade-package` (Python 3.14), and the same pins in
`constraints.txt` / `constraints-all.txt`:

- **PyJWT `2.14.0` → `2.15.1`**: PYSEC-2026-4141, PYSEC-2026-4183.
- **certifi `2026.7.22` → `2026.10.18`**: GHSA-6q48-6c7w-9gw2 (critical).
- **dnspython `2.8.0` → `2.9.2`**: CVE-2026-114605, CVE-2026-128089.
- **pyasn1 `0.6.4` → `0.6.5`**: CVE-2026-119194 … CVE-2026-119197.

### Changed

- **`fastapi-m8` floor `>=4.5.1` → `>=4.6.2`** in
  `reparto_service/requirements_base.txt`. The lock moves with
  `pip-compile --upgrade-package` to `fastapi-m8` 4.6.2 and `auth-sdk-m8`
  3.2.3 (plus the security moves above); `constraints.txt` and
  `constraints-all.txt` move the same two pins. The lock header no longer
  records `--no-index`: it was resolved against PyPI.
- **`dev_reparto_m8` pins `tepochtli/fa-auth-m8:2.2.5`** (was `2.2.3`;
  published and read back 2026-12-06).
- **Dependabot updates folded in** (each checked against the fleet):
  - `python-slugify` floor `>=8.0.4` → `>=9.1.2` (#40). The lock moves
    `9.1.1` → `9.1.2` with `pip-compile --upgrade-package`. The constraints
    files had stayed at `8.0.4` behind the lock; they now pin `9.1.2` too.
    `slugify()` is unchanged.
  - `pydantic_settings` floor `>=2.15.0` (#41) and `Babel` build floor
    `>=2.18.0` (#42); the lock and constraints already carry both.
  - Dev floors: `coverage>=7.16.2` (#44) and `debugpy>=1.8.22` (#45), with
    `constraints-all.txt` moved to match.
  - CI actions, all SHA-pinned at the versions the fleet already uses:
    `codecov/codecov-action` 7.1.1 (#39), `docker/build-push-action` 7.4.0
    (#43), `docker/setup-qemu-action` 4.4.0 (#46),
    `docker/setup-buildx-action` 4.4.1 (#47), `actions/upload-artifact`
    7.0.2 (#49).
  - Not taken: `python:3.15-slim` (#48). The five service images share one
    `python:3.14-slim` digest, which moves for all of them together.

## [2.2.2] - 2026-09-22

Dev-set drift repair — `B27-dev-set-drift-repair` of the workspace's
consumer-alignment closure plan, finding `G20`. CI installs
`reparto_service/requirements_dev.txt`, whose entries are `>=` floors, so
`test` and `typecheck` resolve a fresh dependency graph on every run; the
generation that resolved on 2026-09-22 — sqlmodel `0.0.46` / SQLAlchemy
`2.0.54` / pydantic `2.13.5` — stopped hiding defects that were already on
`main`. No route, schema or contract change: `SERVICE_VERSION` moves to
`2.2.2`, the contract stays `reparto-docente-m8@2.0.0`, range
`>=2.0.0 <3.0.0`, inside `@mano8/astro-reparto-m8` `2.3.0`'s service-version
gate.

Unlike its three sibling services this repository has **no** naive
`datetime.now()` in source — every call already passes `tz=timezone.utc` —
so its share of `G20` is entirely the typing half plus one serialization
assertion.

`2.2.2` also carries `B28-reparto-hash-locked-release-set` (`G21`): this was
the one service image in the fleet built from unpinned floors, so what it
shipped was a property of the day it was built rather than of this
repository. It now installs from a `pip-compile --generate-hashes` lock under
`--require-hashes`, and two CI gates stand over that lock.

### Changed

- **The release image installs a hash-locked, fully pinned dependency set.**
  `reparto_service/requirements_prod.lock` is new — 50 pins, every one with
  its hashes, generated inside the Dockerfile's own pinned `python:3.14-slim`
  base so the resolution is the linux one the image uses. The Dockerfile's
  `ENVIRONMENT != development` branch installs it with `--require-hashes`
  instead of resolving `requirements_prod.txt`'s `>=` floors. The
  `development` branch is unchanged and still resolves floors on purpose.
- **Measured before/after of what the image contains, because a lock that
  silently moves the shipped generation is the same defect wearing a
  different hat.** Read from the published `2.2.1` image and from this
  release's build, all 50 distributions compared:

  | Package | `2.2.1` | `2.2.2` |
  | --- | --- | --- |
  | SQLAlchemy | `2.0.54` | `2.0.54` |
  | sqlmodel | `0.0.46` | `0.0.46` |
  | pydantic | `2.13.5` | `2.13.5` |
  | gunicorn | `26.2.0` | `26.2.0` |
  | Mako | `1.4.1` | **`1.4.3`** |
  | python-slugify | `9.1.0` | **`9.1.1`** |

  48 of 50 are identical and nothing is added or removed. The library
  generation `B27` made this repository correct against — SQLAlchemy
  `2.0.54` / sqlmodel `0.0.46` / pydantic `2.13.5` — is the generation the
  lock pins, so there is no upgrade and no downgrade in this release. The two
  that moved are transitive patch bumps published since `2.2.1` was built
  (`Mako` via `alembic`; `python-slugify` a declared floor in
  `requirements_base.txt`) — which is exactly the unannounced drift the lock
  now prevents.
- **`pip-audit` runs a second time, over the shipped lock.** The existing run
  audits `requirements_dev.txt`, whose floors resolve a graph the image does
  not install — and `gunicorn`, the production server, is declared in no dev
  file and so was never audited at all. Clean on its first run.
- **`test-shipped-lock` executes the shipped set.** `pip-audit` and Trivy
  *scan* a lock; neither *runs* it, so a lock that installs and then breaks
  at import or at runtime would ship green. The new job installs the lock
  exactly as the Dockerfile does, adds test tooling under constraints derived
  from the lock (`scripts/shipped_lock_env.py --emit-constraints`),
  re-verifies that nothing moved a runtime package (`--verify`), and runs the
  full suite at the 100 % floor. `Babel` is installed as test tooling there:
  it is build-only, never shipped, and the i18n tests read `.po`/`.mo` with
  it.
- **The dev stack pins the issuer release the fleet publishes with this one**
  (`B32-pre-publish-pin-alignment`).
  `dev_reparto_m8/docker-compose.yml` moves `tepochtli/fa-auth-m8:2.2.1` →
  `2.2.3`, which is pending publish, so the
  `v2.2.2` tree names the issuer it ships beside. The stack pulls it once the
  fleet's publish sweep reads `2.2.3` back.

### Fixed

- **Timestamps are stored exactly on a PostgreSQL server that does not run
  in UTC** (`B30-pre-publish-hardening` leg 1, finding `G23`). The sqlmodel
  `0.0.46` this release ships maps a `datetime` field to `UTCDateTime`,
  which binds an *aware* UTC value, while every existing deployment holds
  `timestamp without time zone` columns generated under the old mapping.
  PostgreSQL casts that value into the column **in the session
  `TimeZone`**, so under `Europe/Madrid` a row written at `12:00Z` was
  stored as `13:00` and read back as `13:00Z`, beside older rows that were
  correct. `core/utc_session.py` now runs `SET TIME ZONE 'UTC'` on every
  connection the service engine (`core/deps.py`) and Alembic's engine
  (`alembic/env.py`) open, which makes that cast a no-op on every server.
  Other dialects are left alone. Read on the built image with its own
  libraries, a naive column and one row written each way:

  | Server `TimeZone` | unpinned: old / new row | this release: old / new |
  | --- | --- | --- |
  | `UTC` | `12:00Z` / `12:00Z` | `12:00Z` / `12:00Z` |
  | `Europe/Madrid` | `12:00Z` / **`13:00Z`** | `12:00Z` / `12:00Z` |

  **Upgrade note (`timestamptz`).** New deployments already generate
  `timestamp with time zone` columns at first boot. An existing deployment
  keeps its naive columns and stays correct with the pin. To move it to
  `timestamptz`, generate and apply a revision
  (`alembic revision --autogenerate`, then `alembic upgrade head`). Alembic
  now reports the type change, and because its session is pinned too, the
  ALTER reads every existing row as the UTC it is. Measured on `Europe/Madrid`:
  `12:00Z` stays `12:00Z`, where an unpinned ALTER moves it to `11:00Z`.
  Here that revision is automatic: `scripts/docker_start.sh` generates
  and applies it on the first boot that sees the drift, now under the pin.

  **Already-published `2.2.1`, measured and not corrected here.** `2.2.1`
  ran the same sqlmodel `0.0.46` (read out of `tepochtli/reparto-docente-m8:2.2.1`)
  with this repository's start script, which autogenerates and applies a
  revision on any `alembic check` drift, **unpinned**. On a PostgreSQL server
  outside UTC, a `2.2.0` → `2.2.1` upgrade therefore ALTERed every
  timestamp column in the server's zone, and every row written before that
  boot now reads early by the offset. Rows written by `2.2.1` itself are
  exact, because its columns were already `timestamptz`. Nothing can tell
  the two sets apart after the fact, so this release does not rewrite them.
  An operator who ran `2.2.1` on such a server can correct the earlier rows
  from the date of the upgrade boot. The fleet's own stacks run UTC and are
  unaffected.
- **`required_teacher_count` can no longer reach the insert as `NULL`.**
  `GroupSubjectBulkRequest.required_teacher_count` is `Optional[int]`, so a
  caller could send it explicitly as `null`; the bulk create path read it
  with `dict.get("required_teacher_count", 1)`, whose default applies only
  to a *missing* key, and passed the `None` through to a column that is
  `int` and `NOT NULL`. It now falls back to `1` — the default this
  operation already documents — for both the unset and the explicit-`null`
  case. An unset field still inherits; hour fields sent as `null` still
  clear an override, unchanged.
- **Seed and process-copy hours are `Decimal`, never binary floats.**
  `initial_data.py` passed `float` literals and
  `controllers/assignment_processes.py` an `int` `0` into `HoursNumeric`
  (`NUMERIC(8, 2)`) columns. This repository's own rule is that a binary
  float must never drive a domain decision — `core.decimals.normalize_hours`
  rejects `float` outright — and these were the paths that bypassed it. They
  convert at the call site via `Decimal(str(...))`, the idiom
  `core.decimals` already uses, so no binary-float error is carried into the
  stored value. The columns are unchanged.
- **The bulk create values carry their declared types.** `_create_values`
  returned `dict[str, object]` and was unpacked straight into `GroupSubject`
  and `GroupSubjectBulkChange`, so neither constructor could be checked and
  a wrong type or missing key reached the database. It now returns a
  `_BulkCreateValues` `TypedDict` read from the request itself.
- **`checked_at`'s served spelling is the contract.** With the stored value
  coming back timezone-aware, pydantic serializes it as `...Z` while
  `datetime.isoformat()` spells the same instant `...+00:00`. The
  feasibility-witness fallback test compared those two strings, so it was
  asserting the serializer's punctuation rather than the fallback it exists
  for. It now asserts the *instant*, and pins the served `Z` spelling
  separately. **No service behaviour changed here** — the response is the
  same bytes `2.2.1` already serves. See `G21`: because this is the one
  service image in the fleet with no hash-locked dependency set, that
  spelling change reached the published `2.2.1` image rather than staying in
  CI, and `G21` — not this release — owns the lock that prevents a repeat.

### Security

- **A lock that only resolves where it was made is now refused**
  (`B30-pre-publish-hardening` leg 2, finding `G24`).
  `scripts/shipped_lock_env.py --check-portable` runs first in
  `test-shipped-lock`. It fails on a `--find-links`/`-f`/`--index-url`/
  `--extra-index-url`/`-e` option, on any filesystem path, and on a short,
  commented deny-list of platform-only distributions (`colorama`, `pywin32`,
  `pywin32-ctypes`, `pywinpty`), so a Windows regeneration can no longer put
  `colorama` back into the Linux image silently. This repository's lock
  already passes. The same check is in all five service repositories.
- **The arm64 image is scanned before it is pushed** (leg 8, finding
  `G31`(a)). The publish workflow scanned an amd64 build and then pushed
  amd64 and arm64, so arm64 reached the registry unscanned. A second
  single-platform build is now Trivy-gated at the same settings before the
  push, and `tests/test_publish_scans_every_platform.py` fails if any pushed
  platform lacks its own blocking scan. Both architectures of this release
  read **0** CRITICAL/HIGH locally.

## [2.2.1] - 2026-09-20

Debian patch-layer convergence — `B23-converge-patch-layer` (Wave 6) of the
workspace's consumer-alignment closure plan, finding `G18`; the form is
recorded once, in the workspace's `.workspace/context/debian-patch-layer.md`,
and the five service images now carry it byte-for-byte. Image-only patch
release: no route, schema, contract or dependency change. `SERVICE_VERSION`
moves to `2.2.1`; the contract stays `reparto-docente-m8@2.0.0`, range
`>=2.0.0 <3.0.0`, inside `@mano8/astro-reparto-m8` `2.3.0`'s service-version
gate.

### Security

- **The runtime image's Debian layer is now the fleet's one form:**
  `apt-get update && apt-get upgrade -y`, nothing exact-pinned, nothing
  installed that the base does not already ship. `curl` is no longer
  installed: its exact `=8.14.1-2+deb13u5` pin was the one package
  `apt-get upgrade -y` could not raise, it had already been hand-raised once
  (`deb13u4` → `deb13u5`, `90136c5`) for an advisory on a package nothing in
  this image uses — no `HEALTHCHECK`, the Compose healthchecks probe with
  `python -c "import urllib.request…"`, and the only `curl` calls in this
  repository run outside the image.
- **Base image raised to the current `python:3.14-slim` digest
  `caaf356f40667c496d405780745b9ac25771c189a51dfcc42430d531ea09f8a2`**
  (Debian 13.7, Python 3.14.7, created 2026-09-19), from `cea0e6…` (Debian 13.6).
  All five service images now pin this same digest, and from here on base
  digests move together — on advisory or on cadence, never one repository
  alone. Measured inside the new base: every package this fleet had ever
  pinned ships at or above its pinned version (`openssl` `3.5.7-1~deb13u2`,
  `gzip` `1.13-1+deb13u1`, `libpcre2-8-0` `10.46-1~deb13u2`, `libsqlite3-0`
  `3.46.1-7+deb13u2`, `perl-base` `5.40.1-6+deb13u1`), so `upgrade -y` is a
  no-op today and self-heals from the next advisory on.
- Verified before the change was proposed: `docker build --no-cache` green
  on the new Dockerfile; Trivy at the `trivy-image` gate's own settings
  (`severity: CRITICAL,HIGH`, `ignore-unfixed: true`) reports **0**
  findings; inside the built container `openssl version` reads
  `OpenSSL 3.5.7` and `dpkg-query -W curl` reports it not installed.

## [2.2.0] - 2026-09-19

Folds the never-published `2.1.1` (2026-09-06) into this release: `v2.1.0`
remained the newest tag on `origin` while the export-renderer fix and the
service-authored-text plan (`C4`–`C14`) landed on top of it, so the work takes
the minor it earns rather than riding a patch number npm and Docker Hub never
saw. The contract stays `reparto-docente-m8@2.0.0`, range `>=2.0.0 <3.0.0`;
every new field below is additive and optional on the published client.

**Deploy order:** `astro-reparto-m8@2.2.0` must be published and installed by
the host **before** this service is deployed — the published `2.1.0` client's
`ExportArtifactPublic` schema is strict and does not yet declare the `locale`
field this release emits on every export row.

### Added

- **Rendered reparto documents use an explicit three-locale catalog (C14).**
  Internal-draft, school-leadership, teacher-summary, and final documents now
  translate service-owned vocabulary and document-only enum labels in English,
  Spanish, or French from the locale persisted by C13. The pure renderer takes
  an injected, revision-labelled catalog rather than reading request state;
  plural sentences use the locale's gettext plural rule. Twelve reviewed golden
  artifacts (four document types by three locales) pin deterministic bytes.
  Generated plan-staleness reasons now persist an internal stable code and
  language-neutral parameters alongside their English compatibility fallback,
  while historical and user-authored reasons remain verbatim. The new metadata
  is deliberately excluded from public and backup schemas; JSON/CSV exports,
  restore payloads, wire enum values, historical artifact bytes, and the
  content-only checksum contract remain unchanged.
  _Review pass:_ the Spanish and French header fields now pad their labels to
  one value column per locale, as the English messages already did, and the
  generated stale reasons describe a `MAIN_GENERATED` activity in prose
  ("actividad principal generada automáticamente" / "activité principale
  générée automatiquement") instead of a transliterated pseudo-token. Two
  catalog gates pin both: every header field of a locale shares one value
  column, and no document translation carries an upper-case `_` wire token.
  The eight Spanish and French golden artifacts were regenerated; the English
  four are byte-identical.

- **A stored export records the language it was requested under (C13).**
  `POST /exports` accepts an optional closed `locale` (`en` / `es` / `fr`),
  falling back to the locale negotiated from `Accept-Language` and then to
  English, and `ExportArtifactPublic` always answers with it. The value is a
  new `NOT NULL DEFAULT 'EN'` column on `reparto_export_artifact`, so the
  Compose bootstrap's autogenerated revision backfills every existing row to
  English — the language it was rendered in — and a second boot detects no
  drift. `DocumentRenderingService.render` takes its locale-dependent catalog
  as an explicit argument (never the request `ContextVar`); C14 supplies the
  translated document catalog, while JSON/CSV bytes remain language-neutral
  and byte-identical across locales. `checksum` remains
  `sha256(content)`, never salted with the locale. The response declares
  `Content-Language` (the persisted locale) and `Vary: Accept-Language`;
  `GET /exports` returns stored bytes and declares neither. Additive within
  contract `2.0`: the published client already accepts the optional field.

- **The service speaks the caller's language at the HTTP boundary (C10).**
  A pure-ASGI middleware negotiates `Accept-Language` (quality weights,
  regional tags such as `es-ES` → `es`, wildcards, bounded input, `en`
  fallback) into a per-request `ContextVar` that is set before any dependency
  can raise and reset in `finally`. Domain errors are translated at the
  boundary only, from committed Spanish and French gettext catalogs under
  `reparto_service/locales/<locale>/LC_MESSAGES/reparto.{po,mo}`; a missing
  catalog, message id or parameter falls back to the English message rather
  than a `500`. Translated responses declare `Content-Language` and
  `Vary: Accept-Language`. Babel is a build/dev dependency only
  (`requirements_build.txt`); production loads the compiled catalogs with the
  standard-library `gettext`, and the Docker build fails if a shipped catalog
  is missing or unreadable.

- **Every Reparto-owned HTTP error carries a stable machine code (C7).** All
  164 service-raised `HTTPException` sites now answer the exact envelope
  `{"detail": {"code", "message", "params"}}` from a 157-code, additive-only
  catalog (`docs/error-taxonomy.md` / `.json`); every value the English message used to
  interpolate is repeated in `params`, and messages that interpolate nothing
  carry `{}`. Validation (`422`), framework/auth (`401`/`403`/`429`/`503`
  from `fastapi-m8`) and unexpected errors keep their existing owners and
  status-based classification. A source-derived gate rejects a raw
  service-owned `HTTPException`, wire drift, code drift and parameter drift.
  Follows the three sites that already used this shape; the tolerant client
  that reads it (`astro-reparto-m8@2.1.0`) was published first.

- **Bulk-preview prose is coded, not sniffed (C11).**
  `GroupSubjectBulkConflict` gains optional `code` / `params` beside its
  `reason`, and `GroupSubjectBulkPreview.validation_errors` entries may be
  `{code, message, params}` records as well as strings — both arms already
  staged in the published client. The compatibility prose is translated at the
  boundary through the same catalog as C10.

- **Documents name people and places, not identifiers (C5).** The renderer
  receives an explicit `DocumentIdentityContext` — school, department,
  academic-year and teacher display names resolved from service-owned rows at
  the call site — instead of falling back to `teacher-profile <uuid>`.
  Missing joins use non-identifying placeholders. `Confirmed by:` is omitted
  from the final document: `closed_by_user_id` is an auth-service identity
  this service must not resolve. The labelled `Process reference` line is the
  only document line allowed to carry a UUID, and a test asserts it. The
  backup JSON snapshot (`_snapshot()`) is untouched and byte-stable.

- **Validation findings expose a language-neutral parameter contract (C4).**
  Every one of the 17 planning and assignment codes now emits exact `params`
  beside its compatibility `message`: counts are JSON integers, decimal hours
  are canonical signed strings, and people or teaching entities are named
  through display labels while `entity_id` remains machine data. The public
  model keeps `params` optional so the tolerant client could be released
  before this service shape is deployed, but validates exact keys and scalar
  kinds whenever a known code supplies them.

- **A gate inventories every service-authored prose field (C6).**
  `docs/service-authored-prose-inventory.json` classifies every free-string
  public response field as service prose, user content, identity or machine
  contract and names the code/catalog owner of each; an OpenAPI-graph test
  fails closed on a new unclassified string field.

### Changed

- `fastapi-m8` floor raised to `>=4.5.1,<5.0.0` and the pip constraints
  regenerated, which moves the transitive `auth-sdk-m8` pin to `3.2.0`. The
  `dev_reparto_m8` Compose stack pins `fa-auth-m8` `2.2.1` (JWKS `kid`/key
  binding, dual-key overlap window, JWKS cache headers) and vendors the
  matching `init-keys.sh`, whose keys-exist path now verifies the
  `ACCESS_KEY_ID` binding instead of skipping it.
- Dependency floors raised by Dependabot: `uvicorn>=0.53.0`,
  `python-multipart>=0.0.32`, `gunicorn>=26.2.0` (HTTP/2 header-policy fix),
  `debugpy>=1.8.21`, `wheel>=0.48.0`; `trivy-action`, `setup-buildx-action`
  (4.3.0) and `sbom-action` (0.24.2) pins bumped in CI. `constraints.txt` /
  `constraints-all.txt` regenerated so the recorded `uvicorn` (`0.53.0`) and
  `wheel` (`0.48.0`) pins satisfy the new floors again; no other pin moved.

### Fixed

- **`POST .../exports` renders the plan §15 documents instead of refusing
  them.** Every `pdf` request answered `501`, so three of the four document
  buttons — internal draft, school leadership, teacher summary — and the
  final export could never succeed; only the JSON backup ever worked.
  `DocumentRenderingService` is a pure function of the snapshot (no clock, no
  session, no query), so two exports of an unchanged process are
  byte-identical, and it never refuses: a missing plan, an unbalanced plan or
  an incomplete reparto travel *inside* the document — in the balances, the
  uncovered-slot list and a warnings section — rather than failing the
  request. The strict `final` gate is unchanged and still runs ahead of
  rendering. `pdf` + `backup` is now refused with `400` rather than rendered:
  a backup is a restorable payload, and prose is not something
  `restore-draft` can read back. No schema change and no contract move — the
  `format`/`export_type` fields were already declared and accepted; this
  closes the gap between what the request schema promised and what the
  handler actually served.

- **The runtime image builds again.** Debian trixie superseded
  `curl 8.14.1-2+deb13u4` and dropped it from the archive, so the exact apt
  pin failed at `apt-get install`; the pin moves to `8.14.1-2+deb13u5`.

- **The documented `mypy . --ignore-missing-imports` gate is clean again.**
  The README's full-tree command reported fifteen long-standing errors in five
  test modules — hour fixtures assigned binary floats to `Decimal` columns,
  and two tests read `impl`/`endpoint` off unnarrowed SQLAlchemy and Starlette
  base types — while CI ran only the narrower `mypy reparto_service` and
  stayed green. The tests now bind `Decimal` hours and narrow before they
  read, three `subscribe` fixtures are annotated, and
  `HoursNumeric.process_bind_param` declares the `float` its docstring and its
  own test already promised to normalize. No runtime behaviour changes; the
  README's command and CI's command now agree.

## [2.1.0] - 2026-08-30

### Fixed

- **The SSE endpoint no longer holds a DB connection for the life of the
  stream.** `GET /assignment-processes/{process_id}/events` scoped its session
  to the three reads it needs before streaming starts, instead of pinning one
  for the length of the meeting via a `yield` dependency. Concurrent viewers
  were previously bounded by the connection pool (15 slots), so the service
  stopped answering at roughly 15 concurrent viewers against an operating
  target of ~30 participants. No API change: the contract stays
  `reparto-docente-m8@2.0.0`, so no client upgrade is required.

## [2.0.0] - 2026-08-29

`2.0.0` was prepared on 2026-08-25 and never published — `1.1.0` is still the
newest release on `origin`. The remediation batch below therefore rides this
same unreleased number rather than taking one of its own, so its breaking role
changes reach consumers inside the `1.1.0` → `2.0.0` step they already have to
take. It releases together with `@mano8/astro-reparto-m8@2.0.0`: a `1.x` client
cannot drive this contract, and a client below `2.0.0` does not gate the
administrator read floors this version introduces.

### Added

- **A teacher binds their own profile with a claim code** (remediation `W1.4`).
  Linking a profile to an account needed the head to know that account's user
  id, and the accounts directory belongs to `fa-auth-m8`, which restricts it to
  superusers by its own design — so naming a colleague was a superuser act and
  nothing here may widen it. The direction is reversed instead:
  `POST /teacher-profiles/{id}/claim-code` (`CurrentAdmin`, `201`) mints a
  single-use code and returns it **once**, and `POST /teacher-profiles/claim`
  takes that code and links the profile to the *caller's own* account, read
  from the token. The claim schema carries no `user_id`, so no payload can name
  another account; the code is ~98 bits from `secrets`, stored only as a
  SHA-256 digest, expiring (`CLAIM_CODE_TTL_HOURS`, default 72) and consumed by
  the redemption that succeeds; minting again replaces the outstanding code.
  The linkage reuses `link_user`, so the "one profile per account" `409` is the
  existing rule rather than a second copy of it, and a caller refused by it
  leaves the code redeemable for the teacher it was meant for. Both halves
  audit `teacher_profile.claim_code_issued` / `teacher_profile.claimed`, once
  per process the profile participates in.

  `POST /teacher-profiles/claim` is the service's only reader-floor mutation:
  its authorization is the credential, not the role, and requiring `WRITER`
  would leave a read-only participant permanently unable to reach their own
  view. `tests/test_authorization_boundaries.py` classifies it explicitly
  rather than by default, and asserts the absent `user_id`.

  **This changes the schema** — `teacher_profile` gains `claim_code_hash` and
  `claim_code_expires_at`, both nullable and on neither the public nor the
  request schemas. Per the Compose bootstrap policy the revision is produced
  from these models on a deployment's first start-up against a clean database.

- **`GET /assignment-processes/{id}/summary` reports balanced, pending and
  overloaded participant counts** (remediation `W1.6`).
  `balanced_participant_count`, `pending_participant_count` and
  `overloaded_participant_count` are read off the same per-participant `state`
  the department-head dashboard's assignment summary already computes
  (plan §6.2), never re-derived from raw hours, so the two views can never
  disagree. All three are nameless aggregate counts, keeping `/summary` safe
  for a projected shared screen (plan §8.7, `RBAC-07`). No contract-version
  bump: the fields are purely additive.
- Add the three-stage planning, requirements, assignment, feasibility, audit,
  versioning, import/export, and role-safe event-stream workflows.
- Publish the served API surface and the `reparto-docente-m8@2.0.0` contract
  metadata for client compatibility checks.

### Changed

- **The teacher read scope is reconciled with the SSE confidentiality tier**
  (remediation `W5.3`). Two rules governed one question and disagreed.
  `services/read_scope.py` grants a participant a department-wide read, while
  `services/sse.py` projects the same process down to a teacher tier that
  withholds every other participant's figures and withholds
  `extra_hours_reason` even on an event about the viewer themselves. The
  dashboard and the participant list sat at the reader floor and carried the
  *department-head* tier through the gap: per-participant target, assigned and
  remaining hours, the validation findings that now name the participant they
  are about (`W5.1`), and the head's written extra-hours justification.

  **Breaking for a `READER`/`WRITER` caller.** `GET
  /assignment-processes/{id}/dashboard`, `GET
  /assignment-processes/{id}/teachers/` and `GET
  /assignment-processes/{id}/teachers/{teacher_id}` now declare `CurrentAdmin`
  and answer `403` below that floor, joining the feasibility witness and
  diagnostics in `ADMIN_ONLY_READS`. No path was added, removed or re-verbed,
  so `docs/served-api-surface.json` is unchanged and the declared
  `reparto-docente-m8@2.0.0` compatibility range still holds.

  Nothing lost a source: the teacher tier already had `GET …/lan/me` (the
  caller's own participation row plus identifier-free aggregate balances) and
  the projected screen already had `GET …/summary` (nameless aggregate counts,
  `RBAC-07`). Both stay at the reader floor. Scope still resolves *before* the
  role, so an out-of-scope or non-existent process is still a `404` and the new
  `403` cannot confirm that a process exists (§21.4).

- **The department-head read tier holds after the fact as well** (remediation
  `W7.1`). `W5.3` narrowed the two *live* reads and said in the same breath
  that this did not make the reader surface teacher-tier-clean. It did not:
  seven reads still served the same tier to any participant of the department,
  and they are settled here as **one decision rather than seven**.

  **Breaking for a `READER`/`WRITER` caller.** These now declare `CurrentAdmin`
  and answer `403` below that floor, joining `ADMIN_ONLY_READS`:

  | Read | Why it is the head's tier |
  | --- | --- |
  | `GET …/assignments/validations` | Since `W5.1` every §6.3/§6.4 finding names the participant it is about and quotes their hours |
  | `GET …/teaching-plan/validations` | Its twin, and the same messages |
  | `GET …/audit-events/` | The extra-hours event is stored with `reason` — the one key the SSE teacher tier withholds even about the viewer themselves — beside that participant's base, extra and target weekly hours |
  | `GET …/versions` | A snapshot is a whole-process dump; `extra_hours_reason` is restored out of one |
  | `GET …/versions/{left}/compare/{right}` | Reads two snapshots |
  | `GET …/compare-previous-year` | The same `VersionComparison`, one side implied |
  | `GET …/exports` | The inventory of the artefacts built from all of it |

  The comparison-by-id route was not on the remediation's own list of six; it
  returns the identical payload as `compare-previous-year` from the same
  router, so leaving it behind would have been a hole rather than a decision.

  The alternative — projecting each payload down to the teacher tier the way
  `services/sse.py` does — was considered and rejected.
  `DEPARTMENT_HEAD_ONLY_PAYLOAD_KEYS` is a key filter over a flat event
  payload and none of these seven has that shape; a validation report projected
  to the teacher tier is its two counts, which `GET …/teaching-plan/summary`
  already serves at the reader floor and which stays there. Every one of the
  seven already hangs off a router declaring `require_visible_process`, which
  FastAPI resolves before the handler, so an out-of-scope or non-existent
  process is still `404` and the new `403` cannot confirm that a process exists
  (§21.4). `tests/test_read_scope.py` pins all seven for a `READER` *and* a
  `WRITER` — the floor is confidentiality, not the verb.

  No path was added, removed or re-verbed, so `docs/served-api-surface.json` is
  unchanged; the role change itself is what makes the pending release breaking.

- **A participant edit invalidates feasibility only when it moves a solver
  input** (remediation `W1.5`). `PATCH
  /assignment-processes/{id}/teachers/{teacher_id}` carries the selection order
  and the display metadata as well as the hour columns, and it dropped the
  stored evaluation for all of them — so recording an agreed selection order
  reset the plan to `NOT_EVALUATED` and pushed
  `teaching_plan.feasibility_invalidated` to every subscriber, an alarm in the
  middle of a meeting that nothing in the live assignment path was reacting to.
  It now compares the three fields a snapshot actually reads off a participant
  row — `status` and the `base_weekly_hours`/`extra_weekly_hours` pair behind
  the target — and by value, so re-sending a participant's current hours is a
  no-op too. The list is `PARTICIPANT_FEASIBILITY_INPUT_FIELDS`, read off
  `_snapshot_from_slots` rather than guessed, and
  `tests/test_feasibility_participant_fields.py` proves it by mutating every
  column of the row against the real fingerprint, so a column that starts
  feeding the solver fails the suite until it is named there. Adding a
  participant, removing one and the audited `/extra-hours` action move an input
  by construction and stay unconditional, as does undoing an assignment.

  No contract change: no endpoint, schema or status code moves, a client simply
  stops receiving invalidation frames it should never have been sent, and
  `reparto-docente-m8@2.0.0` is unchanged.
- **Every stored hour value is now a `NUMERIC(8, 2)` column** (plan §3.9,
  remediation `W6.2`). `HoursNumeric` was defined but unused; the eleven hour
  columns across `assignment_process`, `department_hour_allocation_revision`,
  `group_subject`, `hour_requirement`, `process_teacher`, `subject` and
  `teaching_activity` are on it, and their Python type is `Decimal` rather than
  `float`. `tests/test_hours_columns.py` enumerates them from the metadata, so a
  new hour column declared as anything else fails the suite.
- **Hour fields cross the API as canonical decimal strings in both directions.**
  Responses already promised `"2.50"`; requests now require it, because the
  entity schemas share `HoursDecimal` with the planning-import boundary, which
  has refused binary floats since it was written. A client sending a JSON number
  for an hour field receives `422` — `@mano8/astro-reparto-m8` has always sent
  the canonical string, so this is a tightening of the contract rather than a
  change to what the supported client does.

  **This changes the schema.** Per the Compose bootstrap policy the revision is
  produced from these models on a deployment's first start-up against a clean
  database, so it must land before that start-up.

- Adopt the `USER < READER < WRITER < ADMIN < SUPERADMIN` role tiers from
  `fa-auth-m8`, including a mounted `READER` floor and explicit route-level
  mutation roles.
- Route authentication exclusively through `fastapi-m8 >=4.4.0,<5.0.0` and
  align the development stack with `fa-auth-m8:2.0.3`.
- Upgrade the runtime to the current pinned Python 3.14 slim image and remove
  unused package-installation tooling from the final container image.

### Fixed

- Remove the last bare authenticated-user route boundary so newly added routes
  inherit the service-wide authorization floor by construction.
- Enforce deterministic feasibility, lifecycle, synchronization, migration,
  and assignment invariants with complete regression coverage.

### Breaking

- Replace the 1.x teaching-assignment payload and lifecycle with the three-stage
  2.0 domain contract. Consumers must use a compatible
  `astro-reparto-m8` 2.x client and service range `>=2.0.0 <3.0.0`.

[2.0.0]: https://github.com/DocentesTools/reparto-docente-m8/compare/v1.1.0...v2.0.0
