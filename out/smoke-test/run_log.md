# Run log — smoke-test

Finished 2026-11-30 00:24 UTC. Duration: 0s. Resumed state: yes.

## Configuration

- County: **Jackson County, GA** (`jackson-ga`)
- Search URL: `https://qpublic.schneidercorp.com/Application.aspx?App=JacksonCountyGA&Layer=Parcels&PageType=Search`
- Delays (s): name 3.5 · page 1.2 · detail 0.8
- Limits: max names 200 · max parcels/name 50 · max pages/search 25
- Typeahead variants: on (max 8)
- Cache TTL: 72h · retries per request: 2

## Per-name results

### Koffi  (case_id: sample-001)

- **Status: zero** in 10.1s
- Candidates searched: Koffi
- Parcels per candidate: `Koffi` → 0
- Parcels matched: (none)

### Koffi, AMEDAYENOU GALLEY  (case_id: sample-002)

- **Status: zero** in 4.0s
- Candidates searched: Koffi AMEDAYENOU GALLEY, Koffi, AMEDAYENOU GALLEY Koffi
- Parcels per candidate: `Koffi AMEDAYENOU GALLEY` → 0, `Koffi` → 0, `AMEDAYENOU GALLEY Koffi` → 0
- Parcels matched: (none)
