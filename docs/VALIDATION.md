# Local release validation

The local MVP is implemented. Public hosting is prepared but has not been
activated; no domain, Access application or connector token was supplied.

## Automated checks

- 78 pytest cases cover the existing lookup engine and the web/worker workflow.
- 16 CLI self-checks pass.
- CSV validation covers headers, empty/malformed/non-UTF-8 input, quoted commas,
  BOM/CRLF, duplicate names, blank rows, optional case IDs and upload/name limits.
- API checks cover preview/submit, idempotent submission, FIFO claiming, per-owner
  isolation, cross-origin rejection, draining, download and deletion.
- Worker checks cover exclusive locking, per-parcel checkpointing, pause/resume,
  incompatible checkpoint invalidation and duplicate prevention.
- A real subprocess is killed with SIGKILL immediately after its SQLite transaction
  commits. A new worker lock/reconciliation restores the committed fixture record
  and its downloadable export. This is a crash-recovery test, not a live county run.
- Generated RSA keys exercise signature, audience, expiry and email authorization.
  Local mode rejects public hosts and spoofed Cloudflare identity headers.
- Public API errors conceal private paths/diagnostics; raw diagnostics stay local.
- Browser shutdown prevents starting another browser operation after a stop request.
- Gwinnett regressions cover Primary Owner cards, explicit co-owner tables, empty
  ZIP extensions, grids without a subdivision column and single-match report
  redirects. Mismatched parcel IDs and incomplete/disagreeing ownership tables
  remain validation failures.
- Shell syntax and whitespace checks pass.

## Live browser and county checks

These lookups used the live Cobb County source through the running Docker worker,
not fixture data. Test artifacts are in ignored `output/playwright/`.

1. A wrong-header CSV was rejected by the browser workflow before processing.
2. Uploaded Koffi/Kamga through the county selector and CSV preview. The job
   `ce440d0b60754708ba991f5cfbd81460` returned nine validated Koffi records and
   a successful zero result for Kamga, with no failures or cached names.
3. Downloaded the CSV through the browser and verified its nine rows and a known
   property address. It remained downloadable after full container recreation.
4. Started Smith using the same upload/preview flow, then invoked `./stop.sh`
   during processing. Job `657431f2946f4c6581d81ddbff1cc1d8` paused with 11
   committed parcels and a downloadable partial CSV.
5. Restarted with `./start.sh` and used the browser's Resume action. The job
   completed with 50 distinct parcel IDs, no parcel errors, and an explicit
   50-record cap against the 2,000 matches returned by the source search.
   File timestamps confirmed the original 11 parcels were reused without refetch.
6. Checked the 390×844 mobile layout, labelled horizontal table scrolling, and
   desktop layout. The mobile document has no horizontal overflow.
7. Repeated start safely reused the running services and image; repeated stop is
   safe. The local API/worker readiness checks passed on host port 8080.

The development Mac's port 8000 is used by an unrelated application. The app
therefore defaults to 8080 and leaves that application untouched.

## Gwinnett repair verification — December 1, 2026

The existing failed job `bc82d2d4c2e344149ea9c9d75385b3b9` exposed three source
assumptions: Primary Owner headings were not recognized, a missing subdivision
grid column borrowed the raw parcel-ID value, and a single match redirected to
a report rather than displaying a search grid. The Oumar report also contained
an empty ZIP+4 extension and a separate co-owner table.

After the fixes, the original job was retried against the live county source.
It completed with Amadou 6 parcels, Oumar 1, Kamga 2 and a confirmed zero for
Koudjo. All nine records were downloaded and their parcel IDs were unique;
there were no failed names or parcels. Parcel `R5117 419` now has BAH AMADOU,
165 CLAIRIDGE LN LAWRENCEVILLE, GA 30046, and mailing ZIP 30046-7730.
Subdivision is correctly absent on that page. Both recorded owners were verified
for `R7024 368`, with its incomplete ZIP extension explicitly noted.

The local app was restored on its existing host port, 8001. Captured response
debugging artifacts and the repaired CSV are in ignored
`out/gwinnett-response-debug/`; focused parser fixtures are in `lookup/fixtures/`.

## Remaining pilot gates

- Configure the real domain, named tunnel, Access OTP policy, audience/team and
  backend invited-email allowlist using [OPERATIONS.md](OPERATIONS.md).
- Test an invited account and a rejected account against the real hostname.
- Verify two real Access identities cannot retrieve each other's jobs/downloads.
- Verify tunnel readiness, shared-mode start/stop and the offline hostname response.
- Run representative live searches in the counties the pilot users need. A single
  successful county does not establish coverage of every county or parcel layout.

An actual Mac reboot, lid closure and power loss were not performed. Restart is
disabled in Compose and no launchd/login service was installed; normal shutdown,
container recreation and forced-process recovery were tested as described above.
County layouts and access challenges can change. The application reports extraction
failures and keeps validated partial rows; it cannot guarantee perpetual success.
