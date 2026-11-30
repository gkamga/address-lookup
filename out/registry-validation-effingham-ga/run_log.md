# Run log — registry-validation-effingham-ga

Finished 2026-11-30 04:26 UTC. Duration: 12s. Resumed state: no.

## Configuration

- County: **Effingham County, GA** (`effingham-ga`)
- Search URL: `https://qpublic.schneidercorp.com/Application.aspx?App=EffinghamCountyGA&Layer=Parcels&PageType=Search`
- Delays (s): name 3.5 · page 1.2 · detail 0.8
- Discovered controls: name input `ctlBodyPane_ctl03_ctl01_txtName` · search via postback target `ctlBodyPane$ctl03$ctl01$btnSearch` · grid `(default)`

- Limits: max names 200 · max address records/name 1 · max pages/search 1
- Typeahead variants: off (max 8)
- Cache TTL: 72h · retries per request: 2

## Per-name results

### Smith

- **Status: ok** in 8.4s
- Candidates searched: Smith
- Address records per candidate: `Smith` → 500
- Address records matched: 1
- **Error:** capped at 1 parcels (500 matched; raise LOOKUP_MAX_PARCELS_PER_NAME)
