# Run log — registry-validation-gilmer-ga

Finished 2026-11-30 04:27 UTC. Duration: 10s. Resumed state: no.

## Configuration

- County: **Gilmer County, GA** (`gilmer-ga`)
- Search URL: `https://qpublic.schneidercorp.com/Application.aspx?App=GilmerCountyGA&Layer=Parcels&PageType=Search`
- Delays (s): name 3.5 · page 1.2 · detail 0.8
- Discovered controls: name input `ctlBodyPane_ctl01_ctl01_txtName` · search via postback target `ctlBodyPane$ctl01$ctl01$btnSearch` · grid `(default)`

- Limits: max names 200 · max address records/name 1 · max pages/search 1
- Typeahead variants: off (max 8)
- Cache TTL: 72h · retries per request: 2

## Per-name results

### Smith

- **Status: ok** in 6.8s
- Candidates searched: Smith
- Address records per candidate: `Smith` → 332
- Address records matched: 1
- **Error:** capped at 1 parcels (332 matched; raise LOOKUP_MAX_PARCELS_PER_NAME)
