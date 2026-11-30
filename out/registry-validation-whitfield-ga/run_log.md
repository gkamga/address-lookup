# Run log — registry-validation-whitfield-ga

Finished 2026-11-30 04:27 UTC. Duration: 11s. Resumed state: no.

## Configuration

- County: **Whitfield County, GA** (`whitfield-ga`)
- Search URL: `https://beacon.schneidercorp.com/Application.aspx?AppID=1049&LayerID=23759&PageTypeID=2&PageID=9914`
- Delays (s): name 3.5 · page 1.2 · detail 0.8
- Discovered controls: name input `ctlBodyPane_ctl02_ctl01_txtName` · search via postback target `ctlBodyPane$ctl02$ctl01$btnSearch` · grid `(default)`

- Limits: max names 200 · max address records/name 1 · max pages/search 1
- Typeahead variants: off (max 8)
- Cache TTL: 72h · retries per request: 2

## Per-name results

### Smith

- **Status: ok** in 7.3s
- Candidates searched: Smith
- Address records per candidate: `Smith` → 500
- Address records matched: 1
- **Error:** capped at 1 parcels (500 matched; raise LOOKUP_MAX_PARCELS_PER_NAME)
