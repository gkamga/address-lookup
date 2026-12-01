"""Validation and versioning shared by live results, caches and checkpoints."""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

from .config import Config
from .models import GridParcel, NOT_SHOWN, ParcelRecord


class ExtractionError(RuntimeError):
    """A response could not be safely interpreted as the requested parcel."""


@lru_cache(maxsize=1)
def engine_version() -> str:
    """Automatically expire results after any Python source change."""
    digest = hashlib.sha256(b"address-lookup-results-v2")
    for source in sorted(Path(__file__).parent.glob("*.py")):
        digest.update(source.name.encode())
        digest.update(source.read_bytes())
    return digest.hexdigest()[:20]


def result_context(cfg: Config) -> str:
    """Queries with different sources, controls or limits cannot share results."""
    settings = {key: getattr(cfg, key) for key in (
        "county_key", "search_url", "name_input_id", "search_target", "grid_id",
        "variants", "typeahead_max", "max_parcels_per_name", "max_pages_per_search",
    )}
    return hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()


def parcel_key(value: str) -> str:
    return re.sub(r"\s+", "", value).casefold()


def validate_detail(parsed, grid: GridParcel) -> None:
    """Reject unknown layouts and mismatched parcels before publishing a row.

    An explicitly empty address/subdivision is allowed. An unread field or
    a nonempty grid value lost by the detail parser is an extraction error.
    """
    problems = list(parsed.warnings)
    if not parsed.parcel_number:
        problems.append("detail parcel number is missing")
    elif parcel_key(parsed.parcel_number) != parcel_key(grid.parcel_id):
        problems.append(f"detail parcel {parsed.parcel_number!r} does not match "
                        f"requested parcel {grid.parcel_id!r}")
    if not parsed.address_label_found:
        problems.append("property address label was not recognized")
    if grid.address.strip() and not parsed.location_address:
        problems.append("grid shows a property address but detail extraction is empty")
    elif grid.address.strip():
        grid_address = re.findall(r"[a-z0-9]+", grid.address.casefold())
        detail_address = re.findall(r"[a-z0-9]+", parsed.location_address.casefold())
        if (grid_address[:len(detail_address)] != detail_address
                and detail_address[:len(grid_address)] != grid_address):
            problems.append("property address disagrees between search grid and detail")
    if grid.subdivision.strip() and not parsed.subdivision:
        problems.append("grid shows a subdivision but detail extraction is empty")
    elif grid.subdivision.strip():
        if (re.findall(r"[a-z0-9]+", grid.subdivision.casefold())
                != re.findall(r"[a-z0-9]+", parsed.subdivision.casefold())):
            problems.append("subdivision disagrees between search grid and detail")
    if not parsed.owner_lines:
        problems.append("detail owner names were not extracted")
    if problems:
        raise ExtractionError(f"parcel {grid.parcel_id}: " + "; ".join(dict.fromkeys(problems)))


def records_valid(records: list[dict], parcel_ids: list[str]) -> bool:
    """Check saved result completeness and shape before accepting any of it."""
    try:
        if not isinstance(records, list) or not isinstance(parcel_ids, list):
            return False
        parsed = [ParcelRecord.from_dict(record) for record in records]
        ids = [record.parcel_id for record in parsed]
        if len(ids) != len(set(ids)) or set(ids) != set(parcel_ids):
            return False
        for record in parsed:
            if not record.parcel_id or not record.owners or not record.source_url:
                return False
            if any(not isinstance(owner, str) or not owner.strip() or owner == NOT_SHOWN
                   for owner in record.owners):
                return False
            if not all(isinstance(getattr(record, key), str) and getattr(record, key)
                       for key in ("property_address", "city", "state", "zip_code", "subdivision")):
                return False
            if not isinstance(record.notes, list) or not isinstance(record.matched_names, list):
                return False
            if any("not found" in note or "could not be determined" in note
                   or "may be missing" in note for note in record.notes):
                return False
        return True
    except (TypeError, ValueError, KeyError, AttributeError):
        return False
