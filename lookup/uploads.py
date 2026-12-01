"""Strict, bounded CSV validation for the web upload contract."""
import csv
import io

from .io_input import NameEntry


def parse_upload(data: bytes, max_names: int, max_bytes: int) -> tuple[list[NameEntry], dict]:
    if len(data) > max_bytes:
        raise ValueError(f"CSV exceeds the {max_bytes // 1024} KB upload limit.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Save the CSV as UTF-8 and upload it again.") from exc
    if "\0" in text:
        raise ValueError("This file contains binary data. Upload a UTF-8 CSV.")
    try:
        rows = csv.reader(io.StringIO(text, newline=""), strict=True)
        header = next(rows, None)
        if not header:
            raise ValueError("The CSV is empty.")
        columns = [cell.strip().lower() for cell in header]
        if columns.count("owner_name") != 1:
            raise ValueError("The CSV must have exactly one owner_name column.")
        if columns.count("case_id") > 1:
            raise ValueError("The CSV has duplicate case_id columns.")
        name_i = columns.index("owner_name")
        case_i = columns.index("case_id") if "case_id" in columns else None
        entries, seen = [], set()
        blank = duplicates = total = 0
        for row in rows:
            total += 1
            if len(row) > len(columns) or (any(cell.strip() for cell in row) and len(row) != len(columns)):
                raise ValueError(f"Row {rows.line_num} has a different number of columns. Quote names containing commas.")
            name = " ".join(row[name_i].split()) if name_i < len(row) else ""
            if not name:
                blank += 1
                continue
            if not 2 <= len(name) <= 250 or any(ord(ch) < 32 for ch in name):
                raise ValueError(f"Row {rows.line_num}: owner names must contain 2–250 printable characters.")
            if name.casefold() in seen:
                duplicates += 1
                continue
            seen.add(name.casefold())
            case = row[case_i].strip() if case_i is not None else ""
            entries.append(NameEntry(name, case[:250] or None))
            if len(entries) > max_names:
                raise ValueError(f"The file exceeds the {max_names}-name limit. Split it into smaller files.")
    except csv.Error as exc:
        raise ValueError(f"Malformed CSV: {exc}") from exc
    if not entries:
        raise ValueError("No owner names were found beneath the header.")
    return entries, {"rows": total, "accepted": len(entries), "duplicates": duplicates, "blank": blank}
