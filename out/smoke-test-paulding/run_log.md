# Run log — smoke-test-paulding

Finished 2026-11-30 00:26 UTC. Duration: 32s. Resumed state: no.

## Configuration

- County: **Paulding County, GA** (`paulding-ga`)
- Search URL: `https://qpublic.schneidercorp.com/Application.aspx?App=PauldingCountyGA&Layer=Parcels&PageType=Search`
- Delays (s): name 3.5 · page 1.2 · detail 0.8
- Discovered controls: name input `ctlBodyPane_ctl00_ctl01_txtName` · search via postback target `ctlBodyPane$ctl00$ctl01$btnSearch` · grid `(default)`

- Limits: max names 200 · max parcels/name 50 · max pages/search 25
- Typeahead variants: on (max 8)
- Cache TTL: 72h · retries per request: 2

## Per-name results

### Koffi  (case_id: sample-001)

- **Status: ok** in 14.4s
- Candidates searched: Koffi
- Parcels per candidate: `Koffi` → 5
- Parcels matched: 031.3.4.055.0000, 035.1.3.002.0000, 083.4.2.062.0000, 138.2.4.082.0000, 147.3.2.059.0000

### Koffi, AMEDAYENOU GALLEY  (case_id: sample-002)

- **Status: ok** in 10.5s
- Candidates searched: Koffi AMEDAYENOU GALLEY, Koffi, AMEDAYENOU GALLEY Koffi
- Parcels per candidate: `Koffi AMEDAYENOU GALLEY` → 0, `Koffi` → 5, `AMEDAYENOU GALLEY Koffi` → 0
- Parcels matched: 031.3.4.055.0000, 035.1.3.002.0000, 083.4.2.062.0000, 138.2.4.082.0000, 147.3.2.059.0000
