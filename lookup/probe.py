"""County probe: verify a qPublic county works with this engine, and save it.

`python -m lookup probe --county jackson-ga` (registry entry) or
`python -m lookup probe --url "https://qpublic.schneidercorp.com/..." --save`

Steps: browser bootstrap -> Cloudflare/terms -> control discovery -> one
polite test search -> one detail fetch + extraction. Prints a verdict and,
with --save, writes/updates <data_dir>/counties.json with the discovered
control IDs as explicit overrides.
Politeness footprint: 1 search POST + 1 detail GET.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .config import Config
from .counties import County, derive_key_from_url
from .extract import build_record, parse_detail
from .search import discover_controls, fetch_detail, search_candidates


def _name_tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", value.casefold()))


def _owner_matches(name: str, owner: str) -> bool:
    wanted = _name_tokens(name)
    return bool(wanted) and wanted <= _name_tokens(owner)


def run_probe(cfg: Config, county: County, probe_name: str | None = None,
              save: bool = False, save_name: str | None = None) -> int:
    cfg = cfg  # caller already applied the county via apply_county
    name = probe_name or cfg.sample_name or "Smith"
    print(f"[probe] county: {cfg.county_name} ({cfg.county_key})")
    print(f"[probe] search URL: {cfg.search_url}")
    print(f"[probe] test name: {name!r}\n")

    from .session import BrowserSession  # lazy: needs playwright

    session = BrowserSession(cfg)
    steps_ok = True
    try:
        session.start()
        print("[probe] browser session ready (Cloudflare cleared, terms accepted)")

        controls = discover_controls(session, cfg)
        raw = controls.get("raw") or {}
        search = controls.get("search") or {}
        trigger = (f"submit button `{search.get('name')}`"
                   if search.get("kind") == "submit"
                   else f"postback target `{search.get('target')}`")
        print(f"[probe] name input : {controls['name_input_id'] or '(NOT FOUND)'}")
        print(f"[probe] search     : {trigger}")
        print(f"[probe] results grid: {raw.get('grid') or '(standard selector)'}")
        if not raw.get("form_found") or not controls["name_input_id"]:
            steps_ok = False
            print("[probe] !! search form or owner-name input not found — this "
                  "site may not be a standard qPublic application")

        parcels, pages = search_candidates(session, name, cfg, controls)
        print(f"[probe] search '{name}' -> {len(parcels)} parcel(s) "
              f"({pages} page(s))")
        for p in parcels[:3]:
            print(f"   {p.parcel_id}  |  {p.owner}  |  {p.address}")
        if not parcels:
            steps_ok = False
            print("[probe] !! no parcels returned — check the search URL "
                  "(must be the Owner/Name search page) or try another test name")
        matching = [p for p in parcels if _owner_matches(name, p.owner)]
        if parcels and not matching:
            steps_ok = False
            print("[probe] !! returned parcels do not show the test name in the "
                  "owner column — verify the owner-name control and search action")

        if parcels:
            candidates = matching or parcels
            p0 = next((p for p in candidates if p.address), candidates[0])
            data = fetch_detail(session, p0.detail_href or cfg.search_url, cfg)
            parsed = parse_detail(data.get("text", ""), html=data.get("html", ""))
            rec = build_record(parsed, grid_owner=p0.owner,
                               parcel_id=p0.parcel_id)
            print(f"[probe] detail '{p0.parcel_id}' -> "
                  f"{len(data.get('text', ''))}B text, extracted:")
            print(f"   owners       : {'; '.join(rec.owners) or '(none)'}")
            print(f"   address      : {rec.property_address}")
            print(f"   city/state   : {rec.city}, {rec.state}")
            print(f"   zip          : {rec.zip_code}")
            print(f"   subdivision  : {rec.subdivision}")
            detail_owner_match = any(_owner_matches(name, owner)
                                     for owner in rec.owners)
            if detail_owner_match and rec.property_address != "Not shown on site":
                print("[probe] detail extraction OK")
            else:
                steps_ok = False
                print("[probe] !! detail owner/address extraction incomplete — field layout "
                      "may differ; extraction is defensive so nothing is "
                      "invented, but review raw/ output")
    except Exception as exc:
        steps_ok = False
        print(f"[probe] !! {type(exc).__name__}: {exc}")
        print("        (browser bootstrap or challenge failed — see "
              "out/debug/ screenshots if the run directory exists)")
    finally:
        session.close()

    verdict = "PASS" if steps_ok else "FAIL"
    print(f"\n[probe] VERDICT: {verdict} — {cfg.county_name}")

    if save and verdict == "PASS":
        path = _save_county(cfg, county, controls, save_name, sample_name=name)
        print(f"[probe] saved registry entry -> {path}")
    elif save:
        print("[probe] not saved (probe failed); fix the URL and retry")

    return 0 if steps_ok else 1


def _save_county(cfg: Config, county: County, controls: dict,
                 save_name: str | None, sample_name: str) -> Path:
    """Merge the probed county into <data_dir>/counties.json."""
    raw = controls.get("raw") or {}
    search = controls.get("search") or {}
    key = county.key if county.source != "ad-hoc URL" else derive_key_from_url(
        county.search_url)
    entry = {
        "key": key,
        "name": save_name or county.name,
        "search_url": county.search_url,
        "sample_name": sample_name,
        "source": "probe verified (live run)",
        "name_input_id": controls.get("name_input_id") or "",
        "grid_id": raw.get("grid") or "",
    }
    if search.get("kind") == "link":
        entry["search_target"] = search.get("target") or ""
    reg_path = Path(cfg.data_dir) / "counties.json"
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    registry = {}
    if reg_path.exists():
        try:
            registry = json.loads(reg_path.read_text(encoding="utf-8"))
        except Exception:
            registry = {}
    registry[key] = entry
    reg_path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")
    return reg_path
