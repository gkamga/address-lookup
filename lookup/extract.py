"""Extract the six agreed fields from a qPublic detail page's plain text.

The input text is what `search.fetch_detail` returns: body innerText after
stripping script/style and collapsing whitespace. All functions here are pure
and unit-testable against fixtures -- no browser required.

Extraction rules (from the agreed spec):
- Owner(s) as recorded: the name lines of the Owner card, verbatim, in order.
- Property Address: Summary (including "Composite Summary") -> address label.
- City / State: the site has NO separate property city/state field; they come
  from the owner card mailing line, with or without a comma before the state.
  Differences vs the location address are recorded as notes.
- Zip Code: Summary -> "Zip Code" (cross-checked against the mailing line).
- Subdivision: Summary -> "Subdivision" ("Not shown on site" when absent).
Nothing is ever invented: a missing field is "Not shown on site".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from .models import NOT_SHOWN, ParcelRecord

CITY_LINE_RE = re.compile(
    r"^(?P<city>(?!\d).+?)[,\s]+"
    r"(?P<state>[A-Za-z]{2})\s+(?P<zip>\d{5})"
    r"(?:[-\s]*(?P<zip4>\d{4})|[-\s]+(?P<invalid_zip_suffix>\d{1,3}|\d{5,})"
    r"|(?P<empty_zip_suffix>\s*-))?$",
    re.IGNORECASE,
)

OWNER_HEADERS = {"owner", "primaryowner"}
SUMMARY_HEADERS = {"summary", "compositesummary", "summary-personalproperty"}

# Lines that terminate the Summary label/value scan.
SECTION_STOPS = {
    "untitledsection", "viewmap", "mytaxdollars", "accessoryinformation",
    "map", "land", "residentialimprovementinformation", "valuation",
    "valuationinformation", "sales", "salesinformation", "print",
    "ownershipinformation", "changeofmailingaddress",
}
SECTION_STOPS |= OWNER_HEADERS

# Summary labels we need (with alias spellings seen across qPublic counties),
# and every known label (value capture stops at any known label, so an empty
# value is never confused with the next label).
WANTED_LABELS = {"parcelnumber", "parcelid", "locationaddress",
                 "propertyaddress", "zipcode", "subdivision",
                 "subdivisionname"}
KNOWN_LABELS = WANTED_LABELS | {
    "account/realkey", "account/realkey2", "parentpin", "legaldescription",
    "class", "zoning", "taxdistrict", "millagerate", "acres", "neighborhood",
    "homesteadexemption", "landlot/district/section", "landlot/district",
    "section", "lot#", "landsquarefootage", "accounttype", "realestatereference",
    "naic", "accgrp", "vendor/businesslicense#", "boat/plane#",
}

# The Owner card sits before Summary on some counties and after it on others.
# Stop at the parsed mailing line or a known section heading; this is only a
# guard for unexpected pages, not the boundary used to identify owner names.
OWNER_CARD_MAX_LINES = 32
OWNER_INFO_UPDATED_RE = re.compile(r"^owner\s+info\s+last\s+updated\b", re.I)
OWNER_LABELS = {
    "mostcurrentowner", "currentowner", "ownername", "ownerofrecord",
    "primaryowner", "owner", "owners", "owner(s)",
}
OWNER_SECTION_STOPS = SECTION_STOPS | {
    "ruralland", "commercialland", "agriculturalland", "residentialland",
    "commercialimprovementinformation", "personalproperty", "propertyrecordcards",
    "permits", "photos", "sketches", "recentsalesinarea",
}


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s).lower()


@dataclass
class ParsedDetail:
    parcel_number: str = ""
    location_address: str = ""
    zip_code: str = ""
    subdivision: str = ""
    owner_lines: list[str] = field(default_factory=list)
    mailing_street: str = ""
    mailing_city_line: str = ""
    warnings: list[str] = field(default_factory=list)
    address_label_found: bool = False


def _split_lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines()]


def _find_summary_index(lines: list[str]) -> int | None:
    return next((i for i, line in enumerate(lines)
                 if _squash(line) in SUMMARY_HEADERS), None)


def _is_owner_section_end(line: str) -> bool:
    return (_squash(line) in OWNER_SECTION_STOPS
            or bool(OWNER_INFO_UPDATED_RE.match(line)))


def _owner_names(lines: list[str]) -> list[str]:
    """Keep name lines, removing known labels and repeated current-owner text."""
    owners: list[str] = []
    seen: set[str] = set()
    for line in lines:
        name = " ".join(line.split())
        key = re.sub(r"[:：]+$", "", _squash(name))
        if not name or key in OWNER_LABELS or key in seen:
            continue
        if CITY_LINE_RE.match(name) or OWNER_INFO_UPDATED_RE.match(name):
            continue
        owners.append(name)
        seen.add(key)
    return owners


def _address_tokens(value: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", value.casefold())


def _looks_like_street_address(line: str) -> bool:
    return bool(re.match(
        r"^(?:\d+[A-Za-z]?\b|P\.?\s*O\.?\s+BOX\b|POST\s+OFFICE\s+BOX\b|"
        r"RURAL\s+ROUTE\s+\d+\b|RR\s+\d+\b|HC\s+\d+\b|"
        r"(?:US|STATE|GA)\s+(?:HIGHWAY|HWY|ROUTE)\s+\d+\b|"
        r"(?:HIGHWAY|HWY)\s+\d+\b)",
        line.strip(), re.I,
    ))


def _location_address_line_index(block: list[str], location_address: str) -> int | None:
    """Find a likely street line, allowing the summary to append a city name."""
    location = _address_tokens(location_address)
    if not location:
        return None
    for i, line in enumerate(block):
        candidate = _address_tokens(line)
        if (candidate and _looks_like_street_address(line)
                and location[:len(candidate)] == candidate):
            return i
    return None


def _same_location_as_mailing(
    mailing_street: str, location_address: str, mailing_city: str = "",
    mailing_locality: str = "",
) -> bool:
    """Compare street lines when a county appends city text to Location Address."""
    street = _address_tokens(mailing_street)
    location = _address_tokens(location_address)
    if not street or not location:
        return False
    if street == location:
        return True
    if location[:len(street)] != street:
        return False
    suffix = location[len(street):]
    localities = [_address_tokens(mailing_city), _address_tokens(mailing_locality)]
    mailing = CITY_LINE_RE.match(mailing_locality)
    if mailing:
        localities.append(_address_tokens(
            f"{mailing.group('city')} {mailing.group('state')} {mailing.group('zip')}"))
    return bool(suffix and suffix in localities)


def _find_owner_card(lines: list[str], summary_i: int | None,
                     location_address: str = "") -> tuple[list[str], str, str, list[str]]:
    """Locate the Owner card in either qPublic layout.

    Search both sides of Summary for the card. A recognized mailing locality
    line is the strongest boundary; a property-address prefix is a safe
    fallback for cards that omit locality. Ambiguous blocks return no owner
    lines so the caller can use the search-grid owner instead of page text.
    """
    warnings: list[str] = []
    if summary_i is None:
        return [], "", "", ["Summary section not found in detail text"]
    n = len(lines)
    before = next((i for i in range(summary_i - 1, -1, -1)
                   if _squash(lines[i]) in OWNER_HEADERS), None)
    after = next((i for i in range(summary_i + 1, n)
                  if _squash(lines[i]) in OWNER_HEADERS), None)
    fallback_blocks: list[list[str]] = []

    for own_i in (before, after):
        if own_i is None:
            continue
        hard_end = summary_i if own_i < summary_i else n
        block: list[str] = []
        for j in range(own_i + 1, min(hard_end, own_i + 1 + OWNER_CARD_MAX_LINES)):
            line = lines[j]
            if not line:
                continue
            if _is_owner_section_end(line):
                break
            block.append(line)
            if CITY_LINE_RE.match(line):   # card ends at its mailing line
                break
        city_i = next((i for i, l in enumerate(block) if CITY_LINE_RE.match(l)), None)
        if city_i is not None:
            street_i = city_i - 1 if city_i > 0 else None
            owners = _owner_names(block[:street_i] if street_i is not None else [])
            street = block[street_i] if street_i is not None else ""
            return owners, street, block[city_i], warnings
        if block:
            fallback_blocks.append(block)

    for block in fallback_blocks:
        owners, street, city_line = split_owner_block(block, location_address)
        if owners or street:
            if not city_line:
                warnings.append(
                    "owner card: no recognized city/state/ZIP mailing line found; "
                    "city/state/zip may be missing")
            return owners, street, city_line, warnings
    if before is None and after is None:
        warnings.append("Owner card block not found")
    else:
        warnings.append(
            "owner card boundary could not be determined; detail owner names omitted")
    return [], "", "", warnings


def parse_summary(lines: list[str], summary_i: int) -> dict[str, str]:
    """Scan label/value lines of the Summary section for the wanted labels."""
    out: dict[str, str] = {}
    n = len(lines)
    i = summary_i + 1
    while i < n:
        line = lines[i]
        if not line:
            i += 1
            continue
        sq = _squash(line)
        if sq in SECTION_STOPS:
            break
        if sq in WANTED_LABELS:
            j = i + 1
            while j < n and not lines[j]:
                j += 1
            val = ""
            if j < n:
                nxt = lines[j]
                if nxt and _squash(nxt) not in KNOWN_LABELS and _squash(nxt) not in SECTION_STOPS:
                    val = nxt
                    if sq in {"locationaddress", "propertyaddress"}:
                        k = j + 1
                        while k < n and not lines[k]:
                            k += 1
                        if k < n and CITY_LINE_RE.match(lines[k]):
                            val += " " + lines[k]
                            j = k
            out[sq] = val
            # An empty field can be followed immediately by another label.
            # Revisit that label instead of skipping it.
            i = j if val else j - 1
        i += 1
    return out


def split_owner_block(
    block: list[str], location_address: str
) -> tuple[list[str], str, str]:
    """Split an Owner card block into (owner name lines, street, city line)."""
    if not block:
        return [], "", ""
    city_i = next((i for i, l in enumerate(block) if CITY_LINE_RE.match(l)), None)
    if city_i is not None and city_i > 0:
        street_i = city_i - 1
        owners = _owner_names(block[:street_i])
        return owners, block[street_i], block[city_i]

    street_i = _location_address_line_index(block, location_address)
    if street_i is None:
        return [], "", ""
    owners = _owner_names(block[:street_i])
    mailing_street = block[street_i]
    city_line = block[city_i] if city_i is not None else ""
    return owners, mailing_street, city_line


class _OwnershipTable(HTMLParser):
    """Read explicit ownership rows without inferring names from joined page text."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.rows = []
        self.row = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            if self.depth:
                self.depth += 1
            elif re.search(r"(?:^|_)gvwOwners$", attrs.get("id", ""), re.I):
                self.depth = 1
        if self.depth != 1:
            return
        if tag == "tr":
            self.row = []
        elif tag in {"td", "th"}:
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_data(self, data):
        if self.depth == 1 and self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if self.depth == 1:
            if tag in {"td", "th"} and self.cell is not None:
                self.row.append(" ".join("".join(self.cell).split()))
                self.cell = None
            elif tag == "tr" and any(self.row):
                self.rows.append(self.row)
        if tag == "table" and self.depth:
            self.depth -= 1


def _ownership_names(html: str) -> tuple[list[str], bool]:
    parser = _OwnershipTable()
    parser.feed(html)
    owner_i, owners, incomplete = None, [], False
    for row in parser.rows:
        header = [_squash(cell) for cell in row]
        if "ownername" in header:
            owner_i = header.index("ownername")
        elif owner_i is not None:
            if len(row) <= owner_i or not row[owner_i]:
                incomplete = True
            else:
                owners.append(row[owner_i])
    return _owner_names(owners), incomplete


def parse_detail(text: str, html: str = "") -> ParsedDetail:
    lines = _split_lines(text)
    p = ParsedDetail()
    sum_i = _find_summary_index(lines)
    summary = parse_summary(lines, sum_i) if sum_i is not None else {}
    p.parcel_number = (summary.get("parcelnumber")
                       or summary.get("parcelid") or "")
    p.location_address = (summary.get("locationaddress")
                          or summary.get("propertyaddress") or "")
    p.address_label_found = bool({"locationaddress", "propertyaddress"} & summary.keys())
    p.zip_code = summary.get("zipcode", "")
    p.subdivision = (summary.get("subdivision")
                     or summary.get("subdivisionname") or "")
    if sum_i is None:
        p.warnings.append("Summary section not found in detail text")
        return p
    p.owner_lines, p.mailing_street, p.mailing_city_line, warn = _find_owner_card(
        lines, sum_i, p.location_address)
    p.warnings.extend(warn)
    if html:
        ownership, incomplete = _ownership_names(html)
        if incomplete:
            p.warnings.append("ownership table contains an unreadable owner name")
        if ownership:
            if not p.owner_lines or not {_squash(name) for name in p.owner_lines} <= {_squash(name) for name in ownership}:
                p.warnings.append("primary owner disagrees with the ownership table")
            else:
                p.owner_lines = ownership
    if not p.parcel_number:
        p.warnings.append("Parcel Number not found in Summary")
    return p


def build_record(
    parsed: ParsedDetail,
    grid_owner: str | None = None,
    source_url: str = "",
    matched_names: list[str] | None = None,
    parcel_id: str | None = None,
) -> ParcelRecord:
    """Apply the field rules to a parsed detail, producing a ParcelRecord."""
    notes: list[str] = list(parsed.warnings)

    owners = parsed.owner_lines or ([grid_owner] if grid_owner else [])
    if not parsed.owner_lines and grid_owner:
        notes.append("owner names taken from the search results grid")
    if not owners:
        notes.append("owner names not found on detail page")
        owners = []

    property_address = parsed.location_address or NOT_SHOWN

    city = state = NOT_SHOWN
    m = CITY_LINE_RE.match(parsed.mailing_city_line) if parsed.mailing_city_line else None
    mailing_zip = ""
    if m:
        city = m.group("city").strip()
        state = m.group("state").upper()
        mailing_zip = m.group("zip") + (f"-{m.group('zip4')}" if m.group("zip4") else "")
        if m.group("invalid_zip_suffix"):
            notes.append(
                f"mailing line has a nonstandard ZIP extension "
                f"({m.group('invalid_zip_suffix')}); five-digit ZIP "
                f"({m.group('zip')}) retained without inventing an extension")
        elif m.group("empty_zip_suffix"):
            notes.append(
                "mailing line has an empty ZIP extension; five-digit ZIP "
                f"({m.group('zip')}) retained without inventing an extension")
    else:
        notes.append(
            "city/state not found: no recognized city/state/ZIP line in the owner card")

    # Zip: Summary value is primary; cross-check with the mailing line.
    zip_code = parsed.zip_code or NOT_SHOWN
    if parsed.zip_code and mailing_zip and parsed.zip_code != mailing_zip:
        notes.append(
            f"Zip Code on Summary ({parsed.zip_code}) differs from the mailing "
            f"line ({mailing_zip}); Summary value recorded"
        )
    elif not parsed.zip_code and mailing_zip:
        zip_code = mailing_zip
        notes.append("Zip taken from the mailing line (not on Summary)")

    # Mailing vs location transparency note.
    if (parsed.mailing_street and parsed.location_address
            and not _same_location_as_mailing(
                parsed.mailing_street, parsed.location_address, city,
                parsed.mailing_city_line)):
        message = "owner mailing address differs from the property location address"
        if m:
            message += "; city/state/zip were taken from the mailing line as recorded"
        else:
            message += "; mailing city/state/ZIP were not available"
        notes.append(message)

    subdivision = parsed.subdivision or NOT_SHOWN

    return ParcelRecord(
        parcel_id=parcel_id or parsed.parcel_number or "",
        owners=owners,
        property_address=property_address,
        city=city,
        state=state,
        zip_code=zip_code,
        subdivision=subdivision,
        matched_names=list(matched_names or []),
        notes=notes,
        source_url=source_url,
    )
