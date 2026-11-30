"""County registry: the engine is qPublic-generic; counties are data.

Registry sources, merged in order (later wins per key):
1. built-in ``lookup/counties.json`` (official public qPublic/Beacon sources)
2. user file ``<data_dir>/counties.json`` (add/override counties without
   touching the package -- survives image rebuilds since data/ is a volume)

Every county is just: display name + the qPublic search URL. Control IDs
(owner-name input, search trigger, results grid) are auto-discovered on the
live page by ``search.discover_controls``; the optional override fields exist
for the rare county whose qPublic template deviates -- ``probe --save`` writes
them for you.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BUILTIN_REGISTRY = Path(__file__).parent / "counties.json"
USER_REGISTRY_NAME = "counties.json"


@dataclass
class County:
    key: str
    name: str
    search_url: str
    sample_name: str = "Smith"   # probe default search name
    source: str = ""
    verification_status: str = ""
    # optional overrides for non-standard qPublic templates (rare)
    name_input_id: str = ""
    search_target: str = ""
    grid_id: str = ""


def _to_county(key: str, d: dict) -> County:
    return County(
        key=d.get("key", key),
        name=d.get("name", key),
        search_url=d.get("search_url", ""),
        sample_name=d.get("sample_name", "Smith"),
        source=d.get("source", ""),
        verification_status=d.get("verification_status", ""),
        name_input_id=d.get("name_input_id", ""),
        search_target=d.get("search_target", ""),
        grid_id=d.get("grid_id", ""),
    )


def user_registry_path(data_dir: str | Path = "data") -> Path:
    return Path(data_dir) / USER_REGISTRY_NAME


def load_registry(data_dir: str | Path = "data") -> dict[str, County]:
    registry: dict[str, County] = {}
    for src in (BUILTIN_REGISTRY, user_registry_path(data_dir)):
        if not src.exists():
            continue
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid county registry {src}: {exc}") from exc
        for key, entry in data.items():
            county = _to_county(key, entry)
            if not county.search_url:
                raise ValueError(f"county {county.key!r} in {src} has no search_url")
            registry[county.key] = county
    return registry


def get_county(key: str, data_dir: str | Path = "data") -> County | None:
    return load_registry(data_dir).get(key)


def list_counties(data_dir: str | Path = "data") -> list[County]:
    return sorted(load_registry(data_dir).values(), key=lambda c: c.name)


def derive_key_from_url(url: str) -> str:
    """Stable key from a qPublic URL: App= slug > AppID > host+path."""
    q = parse_qs(urlsplit(url).query)
    app = (q.get("App") or [""])[0]
    if app:
        return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", app).lower()
    app_id = (q.get("AppID") or [""])[0]
    if app_id:
        return f"app-{app_id}"
    parts = urlsplit(url)
    slug = f"{parts.netloc}{parts.path}".lower()
    return re.sub(r"[^a-z0-9]+", "-", slug).strip("-")[:60]


def display_name_from_key(key: str) -> str:
    """'jackson-county-ga' -> 'Jackson County GA' (2-letter tail uppercased)."""
    parts = [p for p in key.split("-") if p]
    if parts and len(parts[-1]) == 2:
        parts[-1] = parts[-1].upper()
    return " ".join(w.capitalize() if len(w) > 2 else w.upper()
                    for w in parts) if parts else key


def county_from_url(url: str, name: str | None = None) -> County:
    """Ad-hoc county from any qPublic search URL (CLI --url / API)."""
    return County(
        key=derive_key_from_url(url),
        name=name or display_name_from_key(derive_key_from_url(url)),
        search_url=url,
        source="ad-hoc URL",
    )


def apply_county(cfg, county: County):
    """Stamp a county onto a Config (returns the same config object)."""
    cfg.county_key = county.key
    cfg.county_name = county.name
    cfg.search_url = county.search_url
    cfg.sample_name = county.sample_name
    cfg.name_input_id = county.name_input_id
    cfg.search_target = county.search_target
    cfg.grid_id = county.grid_id
    return cfg
