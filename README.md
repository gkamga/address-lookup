# Address Lookup

Address Lookup is a self-hosted batch tool that searches county property records
by owner name and exports the matching parcels' owners, addresses and subdivisions.
It provides a **command-line interface**, a **browser application**, and an
**HTTP API**, backed by the same lookup and extraction engine.

The engine works with compatible Schneider Geospatial qPublic/Beacon search pages.
The bundled registry contains 153 Georgia county sources; each batch targets one
county. The default CLI county is **Paulding County, GA**. Web users select a county
before uploading names.

The recommended on-demand setup uses Docker on the owner's Mac, with optional
invited-user access through a named Cloudflare Tunnel and Cloudflare Access.
No model API key, AI service, Redis or external database is required.

## Capabilities

| Area | Available functionality |
| --- | --- |
| Batch CLI | CSV/text input, county selection, custom compatible search URLs, run labels, output directories, offline input previews, cache controls and checkpoint resume |
| Web application | County search, CSV upload, validation preview, durable submission, job history, progress, record previews, source links, CSV download, resume/retry and job deletion |
| HTTP API | File previews or JSON name-list submission, owner-specific job/status/record/download routes, retry and health information |
| Search engine | Name candidates, optional county autocomplete variants, search-control discovery, WebForms postbacks, pagination and parcel deduplication |
| Extraction | Multiple summary/owner-card layouts, address-label aliases, multi-owner records, mailing locality parsing, ZIP handling and discrepancy notes |
| Reliability | Response validation, bounded source requests, retries, per-parcel failure isolation, versioned caching and progress checkpoints |
| County tools | Built-in registry, statewide source audit, live county probe and persistent local additions/overrides |
| Operation | Separate web/worker services, SQLite queue, graceful shutdown, crash reconciliation, macOS sleep guard and optional authenticated sharing |
| Audit/export | CSV and Markdown results, per-name run logs, raw detail HTML/text and internal parcel identifiers |

Excel extensions are recognized by the CLI, but its Excel loader has a known issue;
use CSV or text input. See [Input files](#input-files).

## Exported information

`results.csv` and `results.md` contain nine columns:

| Column | Meaning and source |
| --- | --- |
| Queried Name(s) | Input names associated with the parcel; multiple matching names are combined |
| Owner(s) as recorded | Owner-card name lines, retaining source spelling/order while removing recognized labels and repeated name lines |
| Property Address | Location Address or Property Address in a recognized summary section |
| City | City from the owner's **mailing** locality line |
| State | State from the owner's **mailing** locality line |
| Zip Code | Summary ZIP when supplied; otherwise mailing ZIP, with a note identifying the fallback |
| Subdivision | Subdivision or Subdivision Name from the summary |
| Notes | Mailing/location differences, ZIP discrepancies, fallbacks and extraction observations |
| Source URL | Link to the county's parcel detail page |

**City and State are mailing values, not independently verified property locality
fields.** They can refer to another city or state. Summary ZIP remains primary
when it differs from mailing ZIP; read Notes alongside these fields. There is no
geocoding or address enrichment.

Missing fields on otherwise recognized records use `Not shown on site`.
Unrecognized layouts and extraction failures are reported as errors rather than
published as rows containing only owner names. Recognized layouts include
Summary, Composite Summary and Summary - Personal Property, with Owner or Primary
Owner cards before or after the summary. Explicit Ownership Information tables
include co-owners and are checked against the owner card. Postal parsing handles
ZIP+4 and flags empty/nonstandard extensions without inventing an extension.

Parcel IDs are retained internally for validation/deduplication. They are not
separate result columns, although Source URLs can contain them. Optional input
case IDs appear in run logs/internal state, not in the nine-column result export.

## County coverage

[lookup/counties.json](lookup/counties.json) is the runnable registry.
[lookup/georgia_sources.json](lookup/georgia_sources.json) records all 159 Georgia
counties, official assessor/vendor links, search endpoints, access requirements,
sample records and verification evidence.

The source audit is dated **November 29, 2026**. Its recorded breakdown is:

| Recorded status | Counties | Meaning |
| --- | ---: | --- |
| `passed` | 136 | A sampled owner search/detail record passed the recorded field checks |
| `needs_review` | 17 | Public source included in the registry; sampled extraction needs review |
| `subscription_required` | 5 | Owner search requires an account/subscription; excluded from the registry |
| `other_platform` | 1 | DeKalb uses a different platform; excluded from this engine's registry |

The first two groups make up the 153 selectable sources. This is historical sample
evidence, not continuous monitoring or proof that every parcel layout works. Cobb
still carries its recorded `needs_review` flag despite subsequent successful live
checks described in [docs/VALIDATION.md](docs/VALIDATION.md).

List the merged built-in and local registry:

```bash
python -m lookup counties
```

Local entries in `data/counties.json` override built-in entries by key and also
appear in the web county selector. Other compatible qPublic counties can be probed
and added. A URL alone does not add support for a different vendor's platform.

## Quick start with Docker

Run commands from the repository root. Use Docker with a recent Docker Compose v2
supporting `--wait` and optional `env_file` entries. On macOS, open Docker Desktop
and wait for its engine to be ready.

### Command-line lookup

Create or edit `names.csv`:

```csv
owner_name
Koffi
Smith
```

Build the image, inspect planned queries without network access, then run:

```bash
docker compose build lookup
docker compose run --rm lookup python -m lookup dry-run --input names.csv --county cobb-ga
docker compose run --rm lookup python -m lookup run --input names.csv --county cobb-ga --label cobb-example
```

Results appear in `out/cobb-example/` on the host. One-off CLI runs do not require
the web application or queue worker. The first build downloads Chromium and its
system dependencies.

Compose mounts `names.csv`, `lookup/`, `out/` and `data/`. Mount another input file
explicitly when needed:

```bash
docker compose run --rm -v "$PWD/batch.csv:/app/batch.csv:ro" lookup python -m lookup run --input /app/batch.csv --county cobb-ga
```

### Browser workflow

```bash
./start.sh
```

Open the printed URL, normally **http://localhost:8080**, then:

1. Select a county and upload a CSV with an `owner_name` column.
2. Review accepted names, duplicates removed, blank rows skipped and record limits.
3. Select **Start lookup** to add the job to the persistent queue.
4. Follow progress or return later through **My jobs**.
5. Review the first ten records and download the CSV.

Closing the browser does not cancel a job while the stack remains running. History
shows the latest 100 submitted jobs for the current identity. Completed, paused,
interrupted, partial and failed jobs can be deleted from their job page. Deletion
removes the job's upload, database records and output folder; the shared result
cache is managed separately.

Stop with:

```bash
./stop.sh
```

This drains submissions, requests worker shutdown and preserves committed progress
while removing the containers. Local data remains. Allow up to three minutes for
graceful container shutdown. After restarting, use **Resume lookup** or **Retry
unfinished work** for jobs that need it.

`./start.sh` builds when required and reuses the image on later starts.
`./start.sh --build` forces a rebuild. To change the local port, stop the current
session and run `LOOKUP_WEB_PORT=8001 ./start.sh`. The internal port remains 8000.
Repeated start/stop commands are supported; stop before changing sharing mode.

## Input files

Use one owner name per row. Quote CSV names containing commas. Optional case
references can accompany the names:

```csv
owner_name,case_id
"Smith, Jane",case-001
Koffi,case-002
```

| Interface | Accepted input and behavior |
| --- | --- |
| Web / `/api/uploads` | UTF-8 `.csv`, optional BOM; exactly one `owner_name` header, optional `case_id`, quoted fields and consistent column counts |
| JSON API | `names` array and optional registered `county` key; uses the upload name-validation rules |
| CLI CSV | UTF-8/BOM CSV; accepts `owner_name`, `owner` or `name` headers when the first column identifies the header row, or column A for headerless input |
| CLI text | `.txt`, `.list` or extensionless files; one name per line with `#` comments |
| CLI Excel | `.xlsx`/`.xlsm` are routed to an Excel loader, but it currently reads cell-object representations instead of values; export to CSV before use |

Both working file-input paths normalize whitespace, skip blank entries and remove
repeated names without regard to case, keeping the first case reference. CLI
case-header aliases include `case_id`, `caseid`, `id` and `ref`. Web names must be
2–250 printable characters; CLI names must be at least two characters. Defaults:
200 unique names per batch and a 1 MiB web upload limit.

Case IDs are tracking metadata and do not change searches. Matching uses the
county's search plus generated candidates; it does not establish that every result
refers to the same individual as the submitted name.

## CLI reference

Use `python -m lookup COMMAND --help` for command-specific arguments.

| Command | Purpose |
| --- | --- |
| `run --input FILE` | Live batch lookup with results, logs and checkpoints |
| `dry-run --input FILE` | Validate input and show basic candidates without a browser/network; live autocomplete variants are not included |
| `counties` | List registry keys, source URLs and review flags |
| `probe --county KEY` | Live sample search and detail-extraction check |
| `probe --url URL` | Probe a new compatible owner-search endpoint |
| `serve` | Start FastAPI/web; processing requires the separate queue worker |
| `selftest` | Offline fixture, export, registry and cache-isolation checks |

`run` options:

| Option | Behavior |
| --- | --- |
| `--county KEY` | Use a registered county |
| `--url URL` | Use an ad-hoc compatible search URL; mutually exclusive with `--county` |
| `--label LABEL` | Set the run-folder name and identify a checkpoint to resume |
| `--out DIRECTORY` | Set the output root; choose a mounted path in Docker to retain files |
| `--limit N` | Process the first N entries after the full input passes validation/name limits |
| `--no-cache` | Bypass result-cache reads/writes; checkpoint resume remains enabled |
| `--no-resume` | Ignore checkpoints; valid result-cache entries can still be used |

Without `--label`, each invocation creates a new county/timestamp folder. Resume by
repeating the **same label, input, county and processing settings**:

```bash
docker compose run --rm lookup python -m lookup run --input names.csv --county cobb-ga --label cobb-example
```

Compatible completed names are skipped. Partial/unfinished names are searched
again, with validated parcel details reused and missing/failed parcels retried.
File checkpoints are written after parcel progress and per-name outcomes;
checksum/version checks reject incomplete or incompatible checkpoint sets. The CLI
does not have the web worker's graceful SIGTERM pause handler.

For a fresh source lookup, bypass both stores and use a new label:

```bash
docker compose run --rm lookup python -m lookup run --input names.csv --county cobb-ga --label cobb-fresh --no-cache --no-resume
```

The batch returns exit code **2** if any name is `failed` or `partial`. Successful
batches, including successful zero results or a reported record cap, return **0**.
Input/configuration errors also fail the command. Review matched/exported counts
and cap notices alongside the exit code.

## County probing and extension

Probe a representative known name before relying on a county:

```bash
python -m lookup probe --county cobb-ga --name Koffi
python -m lookup probe --county cobb-ga --name Koffi --save
```

The probe starts a browser, discovers the owner-name control/search action,
performs a search, checks returned owners for the test-name tokens, and extracts
one chosen detail record. Pagination can require additional requests. PASS/FAIL
returns exit code 0/1. A passing probe checks that sample; normal batches apply
additional parcel/grid validation.

With `--save`, a passing probe writes discovered controls to `data/counties.json`;
failed probes are not saved. `--save-name "County display name"` sets the saved
name. For a new endpoint, pass its actual owner-search URL through `--url`; the
county key is derived from the URL. Use the saved registry key in later CLI/web
jobs. Registry override fields are `name_input_id`, `search_target` and `grid_id`.

Under Docker, prepend `docker compose run --rm lookup` to these Python commands.
The mounted registry survives image rebuilds. Probes contact the live source;
`dry-run` and `selftest` are offline.

## Search, validation and limits

The engine:

1. Generates candidates: `Koffi, Joseph` becomes `Koffi Joseph`, `Koffi` and
   `Joseph Koffi`; `Joseph Koffi Jr` also produces the surname candidate `Koffi`.
2. Optionally asks the source autocomplete endpoint for additional recorded names.
3. Starts/reuses headed Chromium, handles available terms/challenge screens,
   discovers controls and submits searches inside the browser session.
4. Parses grid headers/detail links, follows forward pagination and deduplicates
   parcels across candidate searches. A unique-match redirect to a detail report
   is validated and processed as a single parcel.
5. Fetches selected details, extracts recognized fields, validates against the
   requested parcel/grid and checkpoints valid records.
6. Writes exports/outcomes and caches eligible complete query results.

ASP.NET WebForms state is replayed through same-origin browser fetches. Docker
supplies an Xvfb virtual display for headed Chromium. Source access can still fail
or require a challenge the automated session cannot complete.

Validation requires a recognized summary/address label, the requested parcel
number, extracted owner names, and no unexplained loss/disagreement of grid
address or subdivision fields. Unknown/empty search responses are errors unless
a recognized explicit no-results message is present. Pagination that repeats
records or exceeds the page limit fails rather than being cached as complete.

Defaults are **200 unique names per batch**, **50 selected parcels per name** and
**25 pages per candidate search**. A cap is reported separately from failures and
can coexist with a completed job. Raise a CLI record limit with:

```bash
docker compose run --rm -e LOOKUP_MAX_PARCELS_PER_NAME=200 lookup python -m lookup run --input names.csv --county cobb-ga --label cobb-200
```

Matched counts describe parcels returned by candidate searches. County-imposed
search caps can hide records. Surname/autocomplete expansion can include unrelated
owners. Deduplication combines parcel matches within a batch, not across counties
or separate jobs. Per-name counts can overlap; the export contains each parcel
once within the batch.

## Exports and persistent storage

Default host layout:

```text
out/<cli-label>/
  results.csv          UTF-8/BOM, nine-column export
  results.md           Readable result table
  run_log.md           Candidates, counts, errors, timing, settings and engine version
  raw/<parcel>.html    Detail HTML returned to the extraction stage
  raw/<parcel>.txt     Corresponding page text
  records.json         CLI record checkpoint
  state.json           CLI per-name checkpoint
  checkpoint.json      CLI compatibility metadata and checksums

data/
  counties.json        Optional local county additions/overrides
  cache/*.json         Shared versioned county/name result cache
  app/jobs.sqlite3     Web/API queue, ownership, progress and parcel checkpoints
  app/jobs/<job-id>/
    input.csv          Upload or serialized JSON name-list input
    results.csv        Web download, also generated for safe pause/partial results
    results.md         Local result table
    run_log.md         Local diagnostic log
    raw/               Returned detail HTML/text
  app/session/         Launcher/session metadata

out/debug/             Browser diagnostic screenshots when captured
```

Web checkpoints use SQLite rather than the CLI's three JSON files. CSV, Markdown
and run-log exports use atomic replacement. A successful zero-match query produces
no parcel rows; its outcome appears in job details/run logs. A CSV can legitimately
contain only its header.

Web downloads escape leading spreadsheet-formula prefixes with an apostrophe.
CLI exports use the standard writer without that optional escaping. Original
record values remain in internal storage. CSV preserves ZIP characters, but
spreadsheet auto-conversion can change display; import ZIP columns as text.

## Cache and recovery

Cache keys combine county and case-insensitive queried name. Hits also require the
correct source/query context, current processing-code fingerprint, valid record
shape and an unexpired timestamp. The default TTL is **72 hours**. The fingerprint
hashes the package's Python source; restart after source changes to load new code.

Every live run prunes expired, corrupt and old-code cache entries across counties.
A cache read rejects/removes entries with mismatched URLs, control overrides,
variant settings or query limits. Partial, failed and capped queries are not cached
as complete. Successful explicit zero results can be cached. Cleanup does not
delete historical result folders or web jobs.

Checkpoint reuse also requires compatible code/context and age within the TTL.
Expired/incompatible progress is reprocessed. Stop before updating source files:
Compose mounts source read-only inside containers, while running Python processes
retain loaded code and their processing fingerprint until restarted.

The web worker commits progress transactionally to SQLite with WAL/full synchronous
writes. An exclusive worker lock and transactional claims enforce execution of one
web job at a time. Independent CLI processes run outside that queue.

| Web/API state | Meaning and next step |
| --- | --- |
| `draft` | Validated preview; submit within 24 hours |
| `queued` | Persisted and waiting for the worker; survives app stop/start |
| `running` | Worker processing; current name/stage is reported |
| `completed` | Selected work finished, possibly with zero results or a reported cap |
| `partial` | Some work failed; download valid rows or retry |
| `failed` | Work failed without usable output; review diagnostics and retry |
| `paused` | Normal shutdown saved unfinished progress; explicitly resume |
| `interrupted` | Worker disappeared; explicitly resume compatible committed progress |

Shutdown stops new submissions/claims and requests a safe worker stop. Startup
marks abandoned running jobs interrupted and attempts to rebuild exports from
compatible committed records. Unique `(job_id, parcel_id)` keys prevent duplicate
stored rows. A forced exit can require retrying uncommitted work. The macOS idle
sleep guard cannot prevent lid closure, forced sleep or power loss.

There is no per-job pause/cancel HTTP endpoint; the owner pauses active processing
by stopping/draining the app. Interrupted/paused jobs need an explicit resume;
queued jobs persist and run when the app starts again.

## HTTP API

With Compose, the local base URL is `http://localhost:8080`. Private routes require
the local-owner identity or verified Cloudflare Access identity.

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/health` | API health, engine version, auth mode, worker heartbeat and draining state |
| GET | `/api/me` | Current identity, configured limits and worker status |
| GET | `/api/counties` | Registered county keys, names and review flags |
| GET | `/api/template.csv` | Example CSV download |
| POST | `/api/uploads` | Multipart `county`/`file`; return a draft preview (201) |
| POST | `/api/jobs` | Submit `{"preview_id":"..."}` or `{"names":["..."],"county":"..."}` (202) |
| GET | `/api/jobs` | Current owner's latest 100 submitted jobs |
| GET | `/api/jobs/{id}` | Status, progress, outcomes, issues and download readiness |
| GET | `/api/jobs/{id}/records?limit=10` | Structured preview; limit 1–50 |
| POST | `/api/jobs/{id}/resume` | Requeue resumable work (202) |
| GET | `/api/jobs/{id}/results.csv` | Download published CSV |
| DELETE | `/api/jobs/{id}` | Delete a draft/terminal job and files (204) |
| GET | `/openapi.json` | Generated API schema |

Private API routes have legacy aliases without `/api`, such as `/jobs`; use `/api`
for integrations. `/health` distinguishes API availability from `worker.online`;
an offline worker can leave jobs durably queued. There is no public administrative
stop endpoint.

Submit a name list locally:

```bash
curl --fail-with-body http://localhost:8080/api/jobs \
  -H 'Content-Type: application/json' \
  -d '{"names":["Koffi","Smith"],"county":"cobb-ga"}'
```

The response contains the real 32-character job ID. Replace `JOB_ID` below and
wait for `download_ready` before downloading:

```bash
curl --fail-with-body http://localhost:8080/api/jobs/JOB_ID
curl --fail-with-body -o results.csv http://localhost:8080/api/jobs/JOB_ID/results.csv
```

For a file preview, send multipart fields `county=cobb-ga` and `file=@names.csv` to
`/api/uploads`, then submit the returned ID as `preview_id` to `/api/jobs`.
Re-submitting a preview does not create another job. Defaults allow three
queued/running jobs per owner and ten outstanding recent drafts per owner.
Downloads are published after processing/a safe pause or export recovery, not
streamed as parcels arrive.

Errors include 401/403 for authentication/access, 404 for unknown/other-owner jobs,
409 for unavailable downloads/invalid deletion state, 413 for oversized requests,
422 for invalid input, 429 for queue/preview limits and 503 during draining.
Account-facing errors are filtered; raw diagnostics remain local. Accepted jobs
can later fail or finish partial, so integrations must inspect final status.

## On-demand hosting and access

Compose services are `lookup` (FastAPI/web), `worker` (browser jobs), and optional
`tunnel` (sharing profile). No launchd/login service or scheduler is installed;
automatic container restart is disabled. The Mac and Docker must remain online
while users run lookups. On macOS, the launcher manages a process-bound `caffeinate`
idle-sleep guard for the active session.

Local mode binds the host port to `127.0.0.1` and represents one local owner.
Invited-user mode needs a named Cloudflare Tunnel, fixed hostname, Access application
and backend email allowlist. The backend verifies JWT signature, issuer, audience
and expiry, then checks job ownership. Plain email headers are not authentication.
Same-origin mutation checks and private/no-store headers add request/data controls.

After the setup in [docs/OPERATIONS.md](docs/OPERATIONS.md):

```bash
./start.sh --share
```

Sharing requires `LOOKUP_CF_TEAM_DOMAIN`, `LOOKUP_CF_AUDIENCE`,
`LOOKUP_ALLOWED_EMAILS`, `LOOKUP_PUBLIC_HOSTNAME`, and a connector token in ignored
`secrets/cloudflare-tunnel-token`. Route the tunnel to `http://lookup:8000`. Use the
public Access URL in shared mode; local-owner and Access identities have separate
histories. Real domain/Access configuration and invited-user testing are external
setup steps. When the stack is off, the hostname is unavailable.

The existing Mac supplies compute/storage; the launcher does not provision a paid
server. Domain/service-plan costs depend on the owner's accounts. Data and logs
are accessible to the host operator; job ownership controls do not encrypt files.

For backup, stop the app and copy the entire `data/app/`, including any SQLite
journal files. Back up local registry/CLI outputs if needed and credentials
separately. Restore while stopped. The operations guide covers sharing, backup,
updates and recovery in detail.

## Configuration

[lookup/config.py](lookup/config.py) reads environment variables. Compose loads
`.env` when present; native Python commands do **not** automatically load it.
Start from the commented [.env.example](.env.example).

| Lookup setting | Default | Purpose |
| --- | --- | --- |
| `LOOKUP_COUNTY` | `paulding-ga` | Default registry county for CLI/JSON submission |
| `LOOKUP_SEARCH_URL` | Paulding search URL | Explicit URL; overrides an environment-selected county's URL |
| `LOOKUP_MAX_NAMES` | `200` | Maximum unique input names |
| `LOOKUP_MAX_PARCELS_PER_NAME` | `50` | Maximum selected details per queried name |
| `LOOKUP_MAX_PAGES_PER_SEARCH` | `25` | Pages per candidate search |
| `LOOKUP_VARIANTS` | `1` | Enable best-effort autocomplete variants |
| `LOOKUP_TYPEAHEAD_MAX` | `8` | Maximum variants per autocomplete lookup |
| `LOOKUP_NAME_DELAY` | `3.5` | Seconds between input names |
| `LOOKUP_PAGE_DELAY` | `1.2` | Seconds between searches/pages |
| `LOOKUP_DETAIL_DELAY` | `0.8` | Seconds between parcel fetches |
| `LOOKUP_CACHE_TTL_HOURS` | `72` | Cache/checkpoint reuse age |
| `LOOKUP_REQUEST_RETRIES` | `2` | Retry allowance for source operations |
| `LOOKUP_REQUEST_TIMEOUT_S` | `45` | Navigation/search/detail timeout |
| `LOOKUP_CHALLENGE_TIMEOUT_S` | `120` | Challenge wait allowance |
| `LOOKUP_HEADLESS` | `0` | Headed browser; headless mode can fail source challenges |
| `LOOKUP_VIEWPORT_W` / `LOOKUP_VIEWPORT_H` | `1280` / `800` | Browser viewport |
| `LOOKUP_DATA_DIR` | `data` | Registry/cache/web-storage root; `/app/data` in Docker |
| `LOOKUP_OUT_DIR` | `out` | CLI export/debug root; `/app/out` in Docker |

Explicit CLI `--county`/`--url` applies to that invocation. Web jobs resolve their
selected registered county. Processing settings are snapshotted when the preview
is created, so resumed jobs retain them; create a new job to apply changed limits.

| Web/hosting setting | Default | Purpose |
| --- | --- | --- |
| `LOOKUP_HOST` | `127.0.0.1` | Native bind address; Compose overrides internally |
| `LOOKUP_PORT` | `8000` | Native/internal API port; keep 8000 for supplied Compose routing/health checks |
| `LOOKUP_WEB_PORT` | `8080` | Published Compose host port |
| `LOOKUP_AUTH_MODE` | `local` | `local`/`cloudflare`; launcher selects mode |
| `LOOKUP_UPLOAD_MAX_BYTES` | `1048576` | Web CSV size limit |
| `LOOKUP_QUEUED_JOBS_PER_USER` | `3` | Queued/running jobs per owner |
| `LOOKUP_CF_TEAM_DOMAIN` | Empty | Access team hostname |
| `LOOKUP_CF_AUDIENCE` | Empty | Access application audience |
| `LOOKUP_ALLOWED_EMAILS` | Empty | Comma-separated invited email allowlist |
| `LOOKUP_PUBLIC_HOSTNAME` | Empty | Fixed shared hostname |

Compose also accepts `CLOUDFLARED_IMAGE` to override its tunnel image. Stop/restart
for source updates; dependency, Dockerfile or entrypoint changes trigger a launcher
image rebuild. Keep delays appropriate for the source and review caps before
raising limits.

## Native Python setup

Docker includes Python 3.12, Chromium and Xvfb. For direct macOS/POSIX development,
use Python 3.11+ and run from the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m lookup dry-run --input names.csv --county cobb-ga
```

Live batches use `python -m lookup run ...`. On headless Linux, install browser
system dependencies and provide a display for live commands:

```bash
python -m playwright install --with-deps chromium
xvfb-run -a python -m lookup run --input names.csv --county cobb-ga
```

Native web development needs two activated terminals with the same data/config
environment. In the first:

```bash
python -m lookup serve --host 127.0.0.1 --port 8001
```

In the second, reopen a previously drained queue and run its worker:

```bash
python -m lookup.control open
python -m lookup.worker
```

Open `http://localhost:8001` for this native example. On headless Linux, run the
worker under `xvfb-run -a`. Native worker locking requires POSIX; Docker is the
runtime option for other hosts. Native sessions need manual process management;
the Docker launchers provide the supported one-command operator workflow.

## Architecture and code map

```mermaid
flowchart LR
    Browser[Browser] --> API[FastAPI]
    Client[HTTP client] --> API
    API <--> DB[(SQLite jobs and checkpoints)]
    Worker[Queue worker] <--> DB
    Worker --> Runner[Lookup runner]
    CLI[Batch CLI] --> Runner
    Runner --> Source[qPublic / Beacon browser session]
    Runner <--> Cache[Versioned result cache]
    Runner --> Output[Validated records and exports]
```

The UI is plain HTML/CSS/JavaScript without a frontend build step. FastAPI serves
assets/API; browser jobs execute in the separate worker. CLI batches call the same
runner directly and use file checkpoints.

| Files | Responsibility |
| --- | --- |
| `lookup/cli.py`, `__main__.py` | Commands, arguments and exit behavior |
| `lookup/config.py`, `models.py`, `io_input.py` | Settings, models and CLI input readers |
| `lookup/counties.py`, `counties.json`, `georgia_sources.json`, `probe.py` | Registry/extension, source audit and live sample probe |
| `lookup/session.py`, `search.py` | Browser lifecycle, search controls, form requests, grids and detail fetches |
| `lookup/extract.py`, `validation.py` | Field parsing, grid checks, code fingerprints and query-context validation |
| `lookup/runner.py`, `store.py`, `files.py` | Batch orchestration, file checkpoints, cache, exports and atomic publication |
| `lookup/server.py`, `auth.py`, `uploads.py` | Routes, identities, request controls and upload validation |
| `lookup/jobs.py`, `worker.py`, `cancellation.py`, `control.py` | Queue, SQL checkpoints, locking/heartbeat, shutdown and operator controls |
| `lookup/web/` | Responsive upload, history and result views |
| `Dockerfile`, `entrypoint.sh`, `docker-compose.yml` | Python/browser/display image and web/worker/tunnel services |
| `start.sh`, `stop.sh`, `scripts/` | Readiness, build reuse, drain/stop, launcher locking and macOS sleep guard |
| `lookup/fixtures/`, `selftest.py`, `tests/`, `conftest.py` | Captured layouts, offline checks and regression tests |
| `PRD.md`, `docs/OPERATIONS.md`, `docs/VALIDATION.md` | Requirements, operations and release evidence |

Local operator actions are `python -m lookup.control open`, `drain`, `status`,
`url` and `validate-share`. In a running Docker session:

```bash
docker compose exec -T lookup python -m lookup.control status
docker compose logs -f lookup worker
```

## Verification and known limits

Run offline checks in the activated Python environment:

```bash
python -m lookup selftest
python -m pytest -q tests
```

The current suite has **78 passing pytest cases** and **16 self-test checks**.
Coverage includes captured Paulding/Walker/Cobb/Gwinnett layouts, owner-card/ZIP edge cases,
grid/link matching, registry integrity, cache invalidation, partial results, retry,
CLI exit behavior, CSV/API validation, ownership, queue locking, signed JWT checks,
pause/resume and forced-process-exit SQLite recovery. It does not establish that
every input path or live county works; the Excel issue above was found separately.

Recorded live browser checks include nine Cobb Koffi records and a Smith job paused
at 11 records, then resumed to 50 unique records without refetching saved parcels.
[docs/VALIDATION.md](docs/VALIDATION.md) separates these from offline fixtures and
lists remaining invited-user pilot checks. Offline tests do not contact county
sites or verify current availability.

Current boundaries:

- Layouts, access challenges and county data can change. Validation detects
  specified failure modes; it cannot guarantee all future queries or source data.
- Account-required sources and unrelated platforms need additional integrations;
  the shipped registry is Georgia-focused.
- Broad surname/autocomplete searches can include unrelated owners, and source
  caps can hide matches. Review results when exact-person matching matters.
- Excel `.xlsx`/`.xlsm` input needs a loader fix; CSV/text are the working paths.
- There is no sales/valuation extraction, map interface, geocoding, exact-person
  verification, built-in scheduling, email notification or multi-worker scaling.
- Public sharing needs real Cloudflare configuration and invited-account tests;
  local/cryptographic tests do not complete that external setup.

For empty/unexpected output, inspect final job/name status, cap notices and
`run_log.md`. For queued work, check `worker.online`, draining status and logs.
For changed layouts, probe a representative name and inspect available raw pages
or screenshots. Automatic cache validation handles old processing results;
`--no-cache --no-resume` with a new CLI label gives an explicit fresh lookup.
