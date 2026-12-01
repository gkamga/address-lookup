"""Output writing (results.csv / results.md / run_log.md) and result cache."""
from __future__ import annotations

import csv
import hashlib
import json
import io
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import Config
from .models import NameOutcome, ParcelRecord
from .validation import engine_version, records_valid, result_context
from .files import atomic_write

BASE_COLUMNS = [
    "Queried Name(s)", "Owner(s) as recorded",
    "Property Address", "City", "State", "Zip Code", "Subdivision",
    "Notes", "Source URL",
]


def _md_escape(s: str) -> str:
    return (s or "").replace("|", "\\|").replace("\n", " ")


def write_outputs(run_dir: Path, records: list[ParcelRecord],
                  outcomes: list[NameOutcome], cfg: Config, label: str,
                  summary: dict, spreadsheet_safe: bool = False) -> list[Path]:
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    columns = BASE_COLUMNS

    # --- results.csv ---------------------------------------------------------
    csv_path = run_dir / "results.csv"
    buffer = io.StringIO(newline="")
    with buffer as fh:
        w = csv.writer(fh)
        w.writerow(columns)
        for rec in records:
            row = [
                "; ".join(rec.matched_names),
                rec.owners_cell("; "),
                rec.property_address,
                rec.city,
                rec.state,
                rec.zip_code,
                rec.subdivision,
                " | ".join(rec.notes),
                rec.source_url,
            ]
            if spreadsheet_safe:
                row = ["'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value for value in row]
            w.writerow(row)
        atomic_write(csv_path, fh.getvalue(), encoding="utf-8-sig")

    # --- results.md ----------------------------------------------------------
    md_path = run_dir / "results.md"
    county_name = summary.get("county_name") or cfg.county_name
    lines = [
        f"# {county_name} — owner lookup ({label})",
        "",
        f"Retrieved {now}. Address records found: **{summary.get('parcels', len(records))}** "
        f"for **{summary.get('names_total', len(outcomes))}** queried name(s). "
        f"Statuses: ok {summary.get('ok', 0)} · cached {summary.get('cached', 0)} · "
        f"zero {summary.get('zero', 0)} · partial {summary.get('partial', 0)} · "
        f"failed {summary.get('failed', 0)}.",
        "",
        "Fields transcribed exactly as recorded on the site; \"Not shown on site\" "
        "means the field was absent. City/state come from the owner card mailing "
        "line (the site has no separate property city/state field).",
        "",
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join(["---"] * len(columns)) + " |",
    ]
    for rec in records:
        row = [
            _md_escape("; ".join(rec.matched_names)),
            _md_escape(rec.owners_cell("<br>")),
            _md_escape(rec.property_address),
            _md_escape(rec.city),
            _md_escape(rec.state),
            _md_escape(rec.zip_code),
            _md_escape(rec.subdivision),
            _md_escape(" | ".join(rec.notes)),
            _md_escape(rec.source_url),
        ]
        lines.append("| " + " | ".join(row) + " |")
    atomic_write(md_path, "\n".join(lines) + "\n")

    # --- run_log.md ----------------------------------------------------------
    log_path = run_dir / "run_log.md"
    log = [
        f"# Run log — {label}",
        "",
        f"Finished {now}. Duration: {summary.get('seconds', 0):.0f}s. "
        f"Resumed state: {'yes' if summary.get('resumed') else 'no'}.",
        "",
        "## Configuration",
        "",
        f"- County: **{cfg.county_name}** (`{cfg.county_key}`)",
        f"- Search URL: `{cfg.search_url}`",
        f"- Delays (s): name {cfg.name_delay} · page {cfg.page_delay} · "
        f"detail {cfg.detail_delay}",
        f"- Limits: max names {cfg.max_names} · max address records/name "
        f"{cfg.max_parcels_per_name} · max pages/search {cfg.max_pages_per_search}",
        f"- Typeahead variants: {'on' if cfg.variants else 'off'} "
        f"(max {cfg.typeahead_max})",
        f"- Cache TTL: {cfg.cache_ttl_hours}h · retries per request: "
        f"{cfg.request_retries}",
        f"- Engine version: `{engine_version()}` · automatically removed cache entries: "
        f"{summary.get('cache_removed', 0)}",
        "",
        "## Per-name results",
        "",
    ]
    if summary.get("controls"):
        c = summary["controls"]
        search = c.get("search") or {}
        trigger = (f"submit button `{search.get('name')}`" if search.get("kind") == "submit"
                   else f"postback target `{search.get('target')}`")
        log.insert(9, f"- Discovered controls: name input `{c.get('name_input_id')}` · "
                      f"search via {trigger} · grid `{c.get('grid_id') or '(default)'}`")
        log.insert(10, "")
    for o in outcomes:
        log.append(f"### {o.name}" + (f"  (case_id: {o.case_id})" if o.case_id else ""))
        log.append("")
        log.append(f"- **Status: {o.status}** in {o.seconds:.1f}s")
        log.append(f"- Candidates searched: {', '.join(o.candidates) or '(none)'}")
        if o.per_candidate:
            counts = ", ".join(f"`{k}` → {v}" for k, v in o.per_candidate.items())
            log.append(f"- Address records per candidate: {counts}")
        log.append(f"- Address records matched: {o.matched_count or len(o.parcel_ids)}")
        log.append(f"- Address records exported: {len(o.parcel_ids)}")
        log.append(f"- Selected parcels with errors: {len(o.parcel_errors)}")
        if o.error:
            log.append(f"- **Error:** {o.error}")
        for pid, error in o.parcel_errors.items():
            log.append(f"- **Parcel `{pid}`:** {_md_escape(error)}")
        log.append("")
    atomic_write(log_path, "\n".join(log))
    return [csv_path, md_path, log_path]


# --- result cache ------------------------------------------------------------

def _cache_key(county_key: str, name: str) -> str:
    """Cache keys are per-county: the same name means different parcels."""
    return hashlib.sha1(f"{county_key}|{name.casefold()}".encode("utf-8")).hexdigest()[:20]


def cache_path(cfg: Config, name: str) -> Path:
    return (Path(cfg.data_dir) / "cache" /
            f"{_cache_key(cfg.county_key, name)}.json")


def cache_get(cfg: Config, name: str) -> dict | None:
    path = cache_path(cfg, name)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if (_cache_valid(payload, cfg)
                and payload.get("county") == cfg.county_key
                and payload.get("context") == result_context(cfg)
                and payload.get("name", "").casefold() == name.casefold()):
            return payload
    except Exception:
        pass
    path.unlink(missing_ok=True)
    return None


def _cache_valid(payload: dict, cfg: Config) -> bool:
    try:
        age_h = (time.time() - payload.get("ts", 0)) / 3600.0
        return (payload.get("engine_version") == engine_version()
                and 0 <= age_h <= cfg.cache_ttl_hours
                and records_valid(payload["records"], payload["parcel_ids"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def cache_prune(cfg: Config) -> int:
    """Delete expired, corrupt and outdated caches for all counties at run start."""
    removed = 0
    for path in (Path(cfg.data_dir) / "cache").glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if _cache_valid(payload, cfg):
                continue
        except (OSError, ValueError):
            pass
        path.unlink(missing_ok=True)
        removed += 1
    return removed


def cache_put(cfg: Config, name: str, parcel_ids: list[str],
              records: list[dict], per_candidate: dict[str, int],
              candidates: list[str]) -> None:
    if not records_valid(records, parcel_ids):
        raise ValueError("refusing to cache incomplete or invalid parcel records")
    path = cache_path(cfg, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "ts": time.time(),
        "engine_version": engine_version(),
        "context": result_context(cfg),
        "county": cfg.county_key,
        "name": name,
        "parcel_ids": parcel_ids,
        "records": records,
        "per_candidate": per_candidate,
        "candidates": candidates,
    }
    atomic_write(path, json.dumps(payload, ensure_ascii=False))
