# Address Lookup Web App — Product Requirements

Status: local MVP implemented and validated; invited-user pilot awaits external
Cloudflare configuration. This document is the implementation contract.
Deployment target: the owner's Mac, explicitly started and stopped on demand.

## 1. Outcome and users

The owner and invited testers can select a county, upload a CSV containing an
`owner_name` column, run property lookups, and download the existing results CSV.
Users require only a browser. The owner operates the application with one start
command and one stop command. No login-time service or automatic exposure after
a reboot is installed.

## 2. Scope

- Reuse the current county registry, lookup engine, extraction validation and cache.
- Serve a responsive, accessible interface from the existing FastAPI application.
- Accept real CSV uploads with UTF-8/BOM, quoted commas, CRLF and blank rows.
- Require `owner_name`; preserve optional `case_id` with the input.
- Preview accepted entries, duplicates/blank rows removed, county and limits.
- Default limits: 1 MiB upload, 200 unique names and 50 records per name.
- Persist a FIFO queue and job ownership in SQLite; run one browser job at a time.
- Provide current progress, history, results, errors and explicit Resume actions.
- Preserve validated records on partial failure and interruption.
- Keep existing CLI lookups working.

Initial scope excludes billing, unrestricted anonymous access, automatic schedules,
additional county platforms, and a promise that every source layout is supported.

## 3. User journey

1. The owner starts the stack. The public hostname becomes usable after readiness.
2. An invited user signs in through Cloudflare Access, or the owner uses local mode.
3. The user searches/selects a county and uploads a CSV or downloads the template.
4. The server validates the CSV and returns a preview; no lookup runs yet.
5. The user submits the preview and receives a durable job identifier.
6. Queued/running progress remains available if the browser closes or refreshes.
7. The result page shows names processed, matched/exported counts, failed parcels,
   cache use and limits. Complete and partial results can be downloaded.
8. Paused/interrupted/partial/failed jobs can be explicitly resumed/retried.

## 4. Job states and result contract

| State | Meaning | Actions |
| --- | --- | --- |
| queued | Persisted and waiting for the worker | View |
| running | Worker holds the job lease and reports activity | View |
| paused | Normal stop committed work before completion | Download available rows, Resume |
| interrupted | Worker disappeared without finishing | Download committed rows, Resume |
| completed | Every selected name/parcel processed successfully | Download |
| partial | Some searches/parcels failed; valid rows retained | Download, Retry unfinished work |
| failed | Processing could not produce validated rows | View errors, Retry |

Limits are reported independently of failures. A completed capped query must
show its cap and matched/exported counts. Zero matches must mean a successful,
explicit no-results response, never a parser/network failure.

Results retain the existing nine columns: Queried Name(s), Owner(s) as recorded,
Property Address, City, State, Zip Code, Subdivision, Notes, Source URL. CSV export
uses correct quoting, UTF-8 with BOM and attachment filenames. Spreadsheet formula
prefixes are escaped in downloads; original values remain in the records store.

## 5. Architecture and persistence

Three Compose services: `lookup` (web/API), `worker` (browser execution), and an
optional `tunnel` profile (`cloudflared`). All durable application data is mounted
under `./data/app`; existing CLI outputs remain under `./out`.

SQLite stores users' job ownership, normalized inputs, settings snapshot, worker
heartbeat/lease, per-name progress, per-parcel records, processing version and
output metadata. Use transactions, WAL, and a unique `(job_id, parcel_id)` key.
Keep the full SQLite directory, including its journal files, on persistent storage.
One worker holds an exclusive process lock; claiming jobs is transactional.

Persist each validated parcel before moving to the next. SQLite is authoritative
for web-job recovery; JSON/CSV exports are derived files written with atomic rename.
On processor/source/settings changes, invalidate incompatible checkpoints and
cache entries and report reprocessing instead of silently reusing them.

Completed results remain until explicit deletion. Never automatically delete
paused/interrupted jobs. Disposable cache cleanup runs while the app is active.

## 6. Shutdown and resume

- Stop accepting submissions and stop claiming queued jobs during draining.
- SIGTERM requests a safe stop; do not write SQLite directly in a signal handler.
- Finish the current bounded operation, commit the current parcel, mark unfinished
  work paused, close the browser, and exit.
- Give containers an initial 180-second shutdown grace period and bound network
  and browser operations. A forced kill preserves the last committed checkpoint.
- On startup, while holding the worker lock, mark abandoned running jobs interrupted.
- Resume requires the user's action. Reuse validated progress only when compatible;
  uniqueness rules prevent duplicate rows after retrying an uncommitted parcel.
- Queued jobs persist across shutdown and run after the owner next starts the app.

## 7. On-demand operation

`./start.sh` checks Docker, starts/reconciles the stack, manages a host-side
`caffeinate -i` assertion for the application session, waits for readiness, and
prints URLs. `./stop.sh` drains, stops the stack, and releases the sleep assertion.
Both commands are idempotent and verify managed process identity before signalling.
There is no launchd installation or automatic restart after Docker/Mac restarts.
The sleep guard cannot protect against lid closure, power loss or forced shutdown;
checkpoint recovery must handle those cases.

Default startup is local-only with the published port bound to 127.0.0.1. Public
startup is an explicit option requiring Cloudflare authentication configuration.
The default host port is 8080, configurable with `LOOKUP_WEB_PORT`; port 8000 is
already used by another application on the development Mac. Internal API port: 8000.

## 8. Identity and hosting

Local mode represents one local owner and must never be enabled with the public
tunnel. Public mode verifies Cloudflare Access JWT signatures, issuer, audience,
expiry and an email allowlist. Every job/preview/status/download/resume route checks
ownership. Knowing a job ID grants no access. Never trust an unverified email header.

Use same-origin mutation requests and private/no-store responses for user data.
Limit queued jobs per user. Keep credentials in ignored environment files and
mount them read-only. Job errors shown to users must not expose server paths/secrets.

One-time hosting setup:
1. Configure a domain's DNS through Cloudflare, preserving existing records.
2. Create a persistent named tunnel and fixed hostname such as lookup.example.com.
3. Configure an Access application with approved emails and explicitly enable OTP.
4. Configure the expected Access issuer/team domain and application audience locally.
5. Supply the connector token through an ignored secret file/environment.
6. Start the public profile and verify invited/denied access and private downloads.

The Mac must remain on and online while the app is available. Offline visitors see
Cloudflare's unavailability response. A custom offline page is outside this release.
The existing Mac adds no server subscription; Tunnel can use Cloudflare's free plan.
Verify Access account allowances; domain registration and electricity are separate.

## 9. Interface

Use a clean, task-focused desktop/mobile layout with 16px body text, keyboard
navigation, visible focus, labelled inputs, live progress announcements and useful
empty/error/loading states. Views: New lookup, My jobs, and Job detail/results.
Show the on-demand availability notice and explain city/state provenance from the
mailing card. Avoid displaying infrastructure internals in the ordinary user flow.

## 10. Build steps

1. Establish durable job storage and compatibility with the current engine.
2. Add CSV validation/preview, submission, ownership and download APIs.
3. Add the separate FIFO worker, parcel checkpoints and progress reporting.
4. Implement pause, interruption reconciliation and duplicate-free resume.
5. Build and check the browser workflow and responsive layout.
6. Package Compose, macOS start/stop and named-tunnel configuration.
7. Run acceptance checks locally; then perform live county checks on the target host.
8. Configure the owner's domain/invitations and run a small invited pilot.

## 11. Acceptance and release gates

- [x] Valid CSV produces a downloadable CSV through the UI.
- [x] Wrong headers, malformed CSV, oversized uploads and empty files are rejected.
- [x] Quoted names, BOM/CRLF, blank rows, duplicates and optional case IDs work.
- [x] Two owners queue jobs in order and cannot read each other's data (automated).
- [x] One worker is enforced across processes; heartbeat distinguishes offline workers.
- [x] Real zero results, partial failures and capped results have distinct messages.
- [x] Completed parcels survive SIGTERM and forced termination (see validation evidence).
- [x] Resume reuses compatible rows and produces no duplicates.
- [x] Old code/source/settings cannot silently restore invalid cache/checkpoints.
- [x] Downloads remain available after full stack recreation.
- [x] Repeated start/stop is safe; restart disabled and no login/reboot service installed.
- [x] Local health/readiness and cryptographic Access/JWT checks pass (automated).
- [x] Existing CLI and extraction regression suite still pass.
- [x] Browser workflow and mobile layout inspected against the running application.
- [x] Live county smoke checks performed separately from offline fixture tests.
- [ ] Real domain/Access/tunnel verified with owner-supplied credentials before public pilot.

External configuration and live hosting checks must be reported separately from
implemented/tested functionality. Test fixtures are never presented as live lookups.
Detailed evidence and remaining pilot gates: [docs/VALIDATION.md](docs/VALIDATION.md).

## 12. Reference documentation

- https://developers.cloudflare.com/tunnel/get-started/
- https://developers.cloudflare.com/cloudflare-one/integrations/identity-providers/one-time-pin/
- https://docs.docker.com/reference/compose-file/container-spec/#stop_grace_period
- https://docs.docker.com/reference/cli/docker/compose/down/
