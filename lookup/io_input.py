"""Load the input name list from CSV / TXT / XLSX.

Input contract: one name per row. CSV/XLSX may carry a header with an
``owner_name`` column (any of owner_name / owner / name accepted) plus an
optional ``case_id`` helper column; TXT is one name per line with ``#``
comment support. Names are used exactly as given -- no normalization.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

NAME_HEADERS = {"owner_name", "owner", "name"}
CASE_HEADERS = {"case_id", "caseid", "id", "ref"}


@dataclass
class NameEntry:
    name: str
    case_id: str | None = None


def _clean(s: str) -> str:
    return " ".join((s or "").split())


def _header_row(cells: list[str]) -> bool:
    first = _clean(cells[0] if cells else "").lower()
    return first in NAME_HEADERS


def _row_to_entry(cells: list[str], name_idx: int, case_idx: int | None) -> NameEntry | None:
    if name_idx >= len(cells):
        return None
    name = _clean(cells[name_idx])
    if not name or name.startswith("#"):
        return None
    case = _clean(cells[case_idx]) if case_idx is not None and case_idx < len(cells) else None
    return NameEntry(name=name, case_id=case or None)


def _finalize(entries: list[NameEntry], max_names: int, source: str) -> list[NameEntry]:
    seen: set[str] = set()
    out: list[NameEntry] = []
    for e in entries:
        if len(e.name) < 2:
            raise ValueError(f"{source}: name {e.name!r} is shorter than 2 characters")
        key = e.name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    if not out:
        raise ValueError(f"{source}: no names found")
    if len(out) > max_names:
        raise ValueError(
            f"{source}: {len(out)} names exceed the configured maximum of "
            f"{max_names} (LOOKUP_MAX_NAMES). Split the file into batches."
        )
    return out


def _load_csv(path: Path, max_names: int) -> list[NameEntry]:
    import csv

    entries: list[NameEntry] = []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csv.reader(fh) if any(_clean(c) for c in r)]
    if not rows:
        raise ValueError(f"{path}: empty CSV")
    start, name_idx, case_idx = 0, 0, None
    if _header_row(rows[0]):
        header = [_clean(c).lower() for c in rows[0]]
        name_idx = next((i for i, h in enumerate(header) if h in NAME_HEADERS), 0)
        case_idx = next((i for i, h in enumerate(header) if h in CASE_HEADERS), None)
        start = 1
    for r in rows[start:]:
        e = _row_to_entry(r, name_idx, case_idx)
        if e:
            entries.append(e)
    return _finalize(entries, max_names, str(path))


def _load_txt(path: Path, max_names: int) -> list[NameEntry]:
    entries = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name = _clean(line.split("#", 1)[0])
        if name:
            entries.append(NameEntry(name=name))
    return _finalize(entries, max_names, str(path))


def _load_xlsx(path: Path, max_names: int) -> list[NameEntry]:
    from openpyxl import load_workbook  # lazy: only needed for xlsx inputs

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = [[("" if c is None else str(c)) for c in row] for row in ws.iter_rows()]
    wb.close()
    rows = [r for r in rows if any(_clean(c) for c in r)]
    if not rows:
        raise ValueError(f"{path}: empty worksheet")
    start, name_idx, case_idx = 0, 0, None
    if _header_row(rows[0]):
        header = [_clean(c).lower() for c in rows[0]]
        name_idx = next((i for i, h in enumerate(header) if h in NAME_HEADERS), 0)
        case_idx = next((i for i, h in enumerate(header) if h in CASE_HEADERS), None)
        start = 1
    entries = []
    for r in rows[start:]:
        e = _row_to_entry(r, name_idx, case_idx)
        if e:
            entries.append(e)
    return _finalize(entries, max_names, str(path))


def load_names(path: str | Path, max_names: int = 200) -> list[NameEntry]:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"input file not found: {path}")
    ext = path.suffix.lower()
    if ext == ".csv":
        return _load_csv(path, max_names)
    if ext in {".txt", ".list", ""}:
        return _load_txt(path, max_names)
    if ext in {".xlsx", ".xlsm"}:
        return _load_xlsx(path, max_names)
    raise ValueError(f"unsupported input format {ext!r} (use .csv, .txt or .xlsx)")


def names_from_list(names: list[str], max_names: int = 200) -> list[NameEntry]:
    """Build entries from a JSON-style list (API mode)."""
    entries = [NameEntry(name=_clean(n)) for n in names if _clean(n)
               and not _clean(n).startswith("#")]
    return _finalize(entries, max_names, "names[]")
