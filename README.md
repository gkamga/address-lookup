# address-lookup

A self-hosted, **multi-county** batch lookup for property records on the
qPublic platform (Schneider Geospatial) — default county: **Paulding, GA**,
with a built-in Georgia county registry and a statewide county source list.
Other qPublic counties can be added after their search URL passes the probe. Give it
a list of owner names; it returns an address record for each matching property:

| Field | Source on the site |
|---|---|
| Owner(s) as recorded | Owner card name lines, verbatim, in order |
| Property Address | Summary / Composite Summary / Summary - Personal Property → *Location Address* or *PropertyAddress* |
| City / State | Owner card mailing line `CITY, ST ZIP` (the site has no separate property city/state field) |
| Zip Code | Summary → *Zip Code* (cross-checked against the mailing line) |
| Subdivision | Summary → *Subdivision* or *SubdivisionName* |

Parcel identifiers are kept internally for lookup and deduplication, but are
omitted from result exports. Nothing is invented: a field the site doesn't
show is recorded as `Not shown on site`, discrepancies become notes.

The built-in registry contains **153 public qPublic/Beacon county sources**.
Of these, **136 passed** a sample address-field check; **17 are marked for
field review** because the current extractor missed or mixed sample fields.
The [Georgia county source list](lookup/georgia_sources.json) accounts for all
**159 counties**, recording assessor and vendor pages, exact search URLs,
owner-search access, verification evidence, and sample address fields. It also
identifies **5 counties requiring an account for owner search** and **DeKalb's
separate property-search platform**. Verification covers one sampled parcel
per county; layouts can vary between parcels. `lookup/counties.json` controls
the qPublic/Beacon counties available through `--county`.

The engine method: a headful Chromium under Xvfb clears the Cloudflare
Turnstile challenge once, then every search and detail fetch happens through
**same-origin `fetch()` inside the verified page** — challenges fire on
navigations only, so the session survives the whole batch.

---

## Quickstart (Docker)

Prereq: Docker (Docker Desktop on Mac/PC, or Docker Engine on a Linux box/NAS).

```bash
# 1. build once (~5 min; downloads Chromium)
docker compose build

# 2. put your names in names.csv (see Input format below)

# 3a. one-off CLI run — results land in ./out/<label>/
docker compose run --rm lookup python -m lookup run --input names.csv --label myrun

# 3b. another county (see Multi-county below)
docker compose run --rm lookup python -m lookup run --input names.csv --county jackson-ga

# 3c. or start the API service on port 8000
docker compose up -d
curl -X POST http://localhost:8000/jobs \
     -H 'Content-Type: application/json' \
     -d '{"names":["Koffi, Joseph","Trammell, Dwayne Jr"], "county":"paulding-ga"}'
# -> {"id":"20261129-143000-ab12cd", "county":"paulding-ga", "status":"running", ...}
curl http://localhost:8000/counties             # registered counties
curl http://localhost:8000/jobs/<id>            # status, parcels_found
curl -o results.csv http://localhost:8000/jobs/<id>/results.csv
```

Compose mounts `./lookup` into the container read-only, so each CLI run uses
the current Python source. After updating code, restart the API with
`docker compose up -d --force-recreate`. Rebuild the image when dependencies
or the Dockerfile change. The engine version is recorded in each run log.

## Local (no Docker)

Python 3.11+ is required. On macOS, use the normal desktop display:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m lookup run --input names.csv              # CLI
python -m lookup serve                              # API
```

On a headless Linux machine, install browser system dependencies and run
under Xvfb:

```bash
python -m playwright install --with-deps chromium
xvfb-run -a python -m lookup run --input names.csv  # CLI
xvfb-run -a python -m lookup serve                  # API
```

For direct local commands, set `LOOKUP_*` values in the shell environment;
Docker Compose loads the workspace `.env` automatically. For example:
`LOOKUP_COUNTY=jackson-ga python -m lookup run --input names.csv`.

## Multi-county

The engine is qPublic-generic; a county is just data: display name + search
URL. Control IDs (owner-name input, search trigger, results grid) are
**auto-discovered on the live page** at run start, so most counties need
nothing but their URL.

```bash
python -m lookup counties                       # list registered counties
```

Three ways to use another county:

1. **Built-in registry** — `lookup/counties.json` ships with all 153 public
   Georgia qPublic and compatible Schneider Beacon owner-search URLs. Run
   `python -m lookup counties` to see the available keys. It marks the 17
   counties whose sampled owner or address fields still need review. The
   [source list](lookup/georgia_sources.json) covers all 159 Georgia counties
   and records official sources, endpoints, access limits, results, and evidence.
2. **Probe + save any qPublic county** — open the county's qPublic search
   page, copy the URL from the address bar, then:

   ```bash
   python -m lookup probe --url "https://qpublic.schneidercorp.com/Application.aspx?App=...&Layer=Parcels&PageType=Search" --save --save-name "Floyd County, GA"
   ```

   The probe runs one polite test search (1 search POST + 1 detail GET),
   prints what it discovered (form controls, parcel count, extracted fields),
   and on PASS writes the county with its discovered control IDs to
   `data/counties.json` — a volume, so it survives image rebuilds. Tip: many
   GA county sites live under `qpublic.net/ga/<county>`; the parcel-search
   link in their menu is the Application.aspx URL you need.
3. **Ad-hoc, no save** — pass `--url URL` (CLI) or `"county": "..."` omitted;
   run any qPublic site immediately. A stable key is derived from the URL.

Notes:
- `probe --save` updates the local `data/counties.json`. To ship a validated
  county for everyone, add its entry to `lookup/counties.json` and record its
  assessor source and verification evidence in `lookup/georgia_sources.json`.
- County/vendor links can become stale. An unlisted county is not assumed to
  use qPublic; confirm its search URL and run the live probe before adding it.
- The built-in list excludes five counties whose owner searches require an
  account and DeKalb, whose official search uses a different platform. The 17
  `[needs review]` entries have public qPublic/Beacon sources, but their sample
  outputs did not pass all owner/address extraction checks.
- Result **cache keys are per-county** — the same name in two counties never
  collides.
- Run labels and `results.md` titles carry the county name; `run_log.md`
  records the county, its URL, and the discovered controls for auditability.
- Default county is settable via `LOOKUP_COUNTY=jackson-ga` in `.env`.

## Input format

One name per row. You do **not** need to normalize names — candidate queries
are generated for you (`"Last, First"` → `Last First`, `Last`; plus the page's
own autocomplete variants when available).

- **CSV** — a single `owner_name` column is enough. Existing files with an
  optional `case_id` column are still accepted:

  ```csv
  owner_name
  "Koffi, Joseph"
  Trammell, Dwayne Jr
  ```

- **TXT** — one name per line, `#` comments allowed.
- **XLSX** — first sheet, `owner_name` column or column A.

Limits: 2–200 names per run (`LOOKUP_MAX_NAMES`), max 50 address records per name.
Bigger lists: split into batches — the result cache makes repeats cheap.

## Output contract

```
out/<label or job id>/
├─ results.csv    # Queried Name(s), Owner(s) as recorded, Property Address,
│                 # City, State, Zip Code, Subdivision, Notes, Source URL
├─ results.md     # same data as a readable table
├─ run_log.md     # candidates tried per name, address-record counts, errors, timing, config
├─ raw/           # every fetched page saved as .html + .txt (audit trail)
├─ state.json     # checkpoint: per-name status
├─ checkpoint.json # code/source version and checksums for safe resume
└─ records.json   # checkpoint: extracted records
```

- A name with no matches gets a `zero` row in the run log and produces no
  address records.
- Zip codes are plain text (Excel may right-align them; the digits are intact).
- `python -m lookup run --input names.csv` (resume enabled by default) continues an interrupted run:
  completed names are skipped, checkpoints reloaded.

Cache cleanup is automatic at the start of every run, across all counties.
Expired, corrupt, and older-code cache entries are deleted. Changes to the
county URL, search controls, variants or limits invalidate the affected cache.
Legacy checkpoints and checkpoints from different code or query settings are
also discarded, so a resumed run cannot restore old extraction failures.

Each fetched parcel must pass validation before its row is
published: recognized summary/address labels, matching parcel ID,
readable owner card, and no address/subdivision lost compared with the grid.
An unknown search response is an error unless it contains an explicit
no-results message. HTTP failures and unsupported detail layouts are reported
per parcel with raw detail pages kept for diagnosis. Successfully validated
rows are retained if another parcel fails; the name is marked `partial`,
each failed parcel is listed in `run_log.md`, and the partial query is never
cached as complete. Resuming retries failed parcels while reusing validated
checkpoint rows. A CLI run exits with code 2 if any name fails or is partial;
API jobs report `failed` and include the errors. The terminal prints matched
and exported counts, errors, and the default 50-record limit when it applies.
To raise that limit in Docker, use
`docker compose run --rm -e LOOKUP_MAX_PARCELS_PER_NAME=2000 lookup python -m lookup run --input names.csv --county cobb-ga`.
An optional field can still be `Not shown on site` when a recognized page
omits it. Validation detects these failure modes; it cannot guarantee the
correctness of county data or anticipate every future layout change.

## Configuration

All `LOOKUP_*` env vars, see [.env.example](.env.example). Highlights:

| Var | Default | Meaning |
|---|---|---|
| `LOOKUP_COUNTY` | `paulding-ga` | default county (registry key) |
| `LOOKUP_NAME_DELAY` | 3.5s | sleep between input names |
| `LOOKUP_DETAIL_DELAY` | 0.8s | sleep between parcel fetches |
| `LOOKUP_CACHE_TTL_HOURS` | 72 | repeat runs of the same name are served from cache |
| `LOOKUP_VARIANTS` | 1 | discover name variants via the site's autocomplete |
| `LOOKUP_MAX_NAMES` | 200 | batch cap |

## Scheduled runs (optional)

Nightly scan of `names.csv` with cron on the host:

```cron
0 2 * * * cd /path/to/address-lookup && docker compose run --rm lookup python -m lookup run --input names.csv --label nightly-$(date +\%Y\%m\%d) >> out/cron.log 2>&1
```

Repeated names within the cache TTL cost zero site requests.

## Hosting reality check (read once)

1. **It drives a real browser.** The image is ~1 GB (Python + Xvfb + Chromium).
   Plain HTTP clients cannot pass the Cloudflare challenge — that's the point.
2. **IP reputation matters.** From a home/office IP it runs cleanly. From a
   datacenter VPS, Cloudflare challenges more aggressively; the session manager
   retries with screenshots (`out/debug/`) when clearance fails, but the most
   reliable host is a normal residential/office connection.
3. **The site can drift.** Parsing is defensive (label-based, tolerant of
   missing fields) and everything fetched is saved under `raw/`. Breakage shows
   up as `failed` names in the run log when validation detects it. Fixes are
   usually a few lines in `lookup/search.py` / `lookup/extract.py`.
4. **Be a polite client.** This is a county public-records service: delays are
   built in, batch sizes are modest, results are cached, and one browser
   session is reused per run. Don't remove the delays.

## Verify your install

```bash
python -m lookup selftest    # offline: Paulding fixture, 6 fields, exports, registry and cache isolation
python -m lookup counties    # lists registered counties
python -m lookup dry-run --input names.csv --county jackson-ga   # the plan, no network
python -m lookup probe --county jackson-ga   # live end-to-end check (1 search + 1 detail)
pytest -q tests              # unit tests (32), including the Walker fixture and source-list integrity
```

The offline checks use two live-captured fixtures: Paulding parcel
`147.3.2.059.0000` → owners `KOUMEDI ABLA DELALI` / `AMEDAYENOU GALLEY KOFFI`,
197 HIGH POINT WAY, HIRAM, GA 30141, HIGHLAND FALLS PHS 5; and Walker parcel
`0006 017A` → `SMITH CARLOS C`, 1025 MOUNT OLIVE RD (owner card *after* the
Summary, mailing ≠ location flagged). The sample `names.csv` uses names from
the Paulding pilot — your first live run should reproduce them.

## How it works (one paragraph)

At session start the runner **discovers the county page's controls** (owner
name input, search trigger, results grid) with qPublic-standard fallbacks and
config overrides for odd counties → per input name, candidate queries (input
variants + typeahead) → each candidate is an ASP.NET postback replayed as a
same-origin `fetch()` POST with a fresh serialized form (`__VIEWSTATE`) → the
results grid is parsed in-page (header-mapped columns, pagination followed
when the county paginates) → each parcel detail page is fetched in-page,
stripped to text, and reduced to the six fields by `extract.py` (which handles
both qPublic layouts: Owner card before *or* after the Summary) → records are
cached per-county, checkpointed, and written to CSV/MD with a full run log.
See `lookup/search.py` for the exact mechanics.

## Limitations

- qPublic-only. Non-qPublic county platforms (Beam, Tyler, iasWorld, …) are a
  different engine; the probe will tell you it's not a standard qPublic app.
- Some counties cap the results grid (~500 rows, single page — observed on
  Walker/Jackson). A very common surname may hit the cap: search the surname
  alone or add given-name candidates; the per-candidate counts in
  `run_log.md` reveal truncation.
- Owner search is the site's own non-exact matching; a very short surname may
  match many unrelated owners — every result IS an owner-of-record match by
  the county's index, with the matched query recorded per row.
- The site exposes no property city/state field; those values come from the
  owner mailing line (flagged in Notes when mailing ≠ location).
- No sales/valuation data is extracted (by design — that scope was excluded).
