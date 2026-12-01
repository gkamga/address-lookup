"""Data models shared across the pipeline."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

NOT_SHOWN = "Not shown on site"


@dataclass
class ParcelRecord:
    """The six agreed fields for one parcel (+ keys/audit)."""
    parcel_id: str
    owners: list[str] = field(default_factory=list)
    property_address: str = NOT_SHOWN
    city: str = NOT_SHOWN
    state: str = NOT_SHOWN
    zip_code: str = NOT_SHOWN
    subdivision: str = NOT_SHOWN
    matched_names: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    source_url: str = ""

    def owners_cell(self, sep: str = "; ") -> str:
        return sep.join(self.owners) if self.owners else NOT_SHOWN

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ParcelRecord":
        return cls(**d)


@dataclass
class NameOutcome:
    """What happened when one input name was searched."""
    name: str
    case_id: str | None = None
    candidates: list[str] = field(default_factory=list)
    status: str = "pending"  # ok | zero | partial | failed | cached
    parcel_ids: list[str] = field(default_factory=list)
    parcel_errors: dict[str, str] = field(default_factory=dict)
    matched_count: int = 0
    per_candidate: dict[str, int] = field(default_factory=dict)
    error: str | None = None
    seconds: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "NameOutcome":
        return cls(**d)


@dataclass
class GridParcel:
    """One row of the qPublic results grid."""
    parcel_id: str
    owner: str = ""
    address: str = ""
    subdivision: str = ""
    detail_href: str = ""
