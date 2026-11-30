"""Offline self-test: parses a real fixture captured in the pilot run, checks
the six extracted fields against known ground truth, and writes a sample
output set to a temp directory. No network, no browser. Exit 0 = PASS."""
from __future__ import annotations

import tempfile
from pathlib import Path

from .config import Config
from .extract import build_record, parse_detail
from .models import NOT_SHOWN, NameOutcome
from . import store

GROUND_TRUTH = {
    "parcel_id": "147.3.2.059.0000",
    "owners": ["KOUMEDI ABLA DELALI", "AMEDAYENOU GALLEY KOFFI"],
    "property_address": "197 HIGH POINT WAY",
    "city": "HIRAM",
    "state": "GA",
    "zip_code": "30141",
    "subdivision": "HIGHLAND FALLS PHS 5",
}


def _fixture_text() -> str:
    path = Path(__file__).parent / "fixtures" / "detail_sample.txt"
    return path.read_text(encoding="utf-8")


def run() -> int:
    checks: list[tuple[str, bool, str]] = []

    def check(label: str, ok: bool, got) -> None:
        checks.append((label, ok, str(got)))

    cfg0 = Config()
    text = _fixture_text()
    parsed = parse_detail(text)
    rec = build_record(parsed, parcel_id=GROUND_TRUTH["parcel_id"],
                       matched_names=["Koffi"],
                       source_url="fixture://detail_sample.txt")

    check("owners", rec.owners == GROUND_TRUTH["owners"], rec.owners)
    check("property_address", rec.property_address == GROUND_TRUTH["property_address"],
          rec.property_address)
    check("city", rec.city == GROUND_TRUTH["city"], rec.city)
    check("state", rec.state == GROUND_TRUTH["state"], rec.state)
    check("zip_code", rec.zip_code == GROUND_TRUTH["zip_code"], rec.zip_code)
    check("subdivision", rec.subdivision == GROUND_TRUTH["subdivision"],
          rec.subdivision)
    check("no unexpected notes", rec.notes == [], rec.notes)

    # Sample output set writes cleanly and has the right shape.
    outcome = NameOutcome(name="Koffi", status="ok",
                          candidates=["Koffi"], parcel_ids=[rec.parcel_id],
                          per_candidate={"Koffi": 1}, seconds=1.0)
    with tempfile.TemporaryDirectory() as tmp:
        files = store.write_outputs(Path(tmp), [rec], [outcome], Config(),
                                    label="selftest",
                                    summary={"parcels": 1, "names_total": 1,
                                             "ok": 1, "cached": 0, "zero": 0,
                                             "failed": 0, "seconds": 1.0,
                                             "resumed": False})
        rows = [ln for ln in files[0].read_text(encoding="utf-8-sig").splitlines() if ln]
        check("csv row count", len(rows) == 2, len(rows))
        expected_header = (
            "Queried Name(s),Owner(s) as recorded,Property Address,City,State,"
            "Zip Code,Subdivision,Notes,Source URL"
        )
        csv_text = files[0].read_text(encoding="utf-8-sig")
        md_text = files[1].read_text(encoding="utf-8")
        check("csv header", rows[0] == expected_header, rows[0])
        check("parcel ID omitted", rec.parcel_id not in csv_text + md_text,
              "results.csv / results.md")
        check("md table written", "| Queried Name(s) | Owner(s) as recorded |" in md_text,
              "results.md")
        check("run log written", "Status: ok" in files[2].read_text(), "run_log.md")

    # Multi-county layer: registry loads, default matches, caches are isolated.
    from .counties import get_county, load_registry
    from .store import cache_path

    registry = load_registry()
    check("registry has >= 135 counties", len(registry) >= 135, list(registry))
    paulding = get_county("paulding-ga")
    check("paulding-ga registered", paulding is not None and
          "App=PauldingCountyGA" in paulding.search_url,
          paulding.search_url if paulding else "missing")
    check("default config matches registry", cfg0.search_url == paulding.search_url,
          cfg0.search_url)
    cfg_a, cfg_b = Config(), Config()
    cfg_b.county_key = "other-county"
    check("cache keys county-isolated",
          cache_path(cfg_a, "Koffi") != cache_path(cfg_b, "Koffi"),
          "same path!")

    failed = [c for c in checks if not c[1]]
    for label, ok, got in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + ("" if ok else f"  got: {got}"))
    print(f"\nselftest: {len(checks) - len(failed)}/{len(checks)} checks passed "
          f"({NOT_SHOWN} convention active)")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(run())
