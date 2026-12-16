"""Data structures shared by every part of the scanner."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class Opportunity:
    """One apprenticeship advert (or possible advert) found by a source."""

    source: str                      # e.g. "faa_api", "reed", "page:UCAS"
    key: str                         # unique id within the source
    title: str
    url: str = ""
    employer: str = ""
    location: str = ""               # human readable location text
    postcodes: List[str] = field(default_factory=list)
    coords: List[Tuple[float, float]] = field(default_factory=list)  # (lat, lon)
    level: Optional[int] = None      # apprenticeship level (2-7) if known for certain
    course: str = ""                 # apprenticeship standard / course name
    route: str = ""                  # FAA route, e.g. "Business and administration"
    closing_date: Optional[str] = None   # ISO date YYYY-MM-DD
    start_date: Optional[str] = None
    posted_date: Optional[str] = None
    wage: str = ""
    summary: str = ""                # short description
    text: str = ""                   # full text used for requirement parsing
    qualifications: List[Dict[str, str]] = field(default_factory=list)
    national: bool = False           # "recruiting nationally" advert
    region_hint: Optional[str] = None  # set by a source that already filtered by region
    needs_details: bool = False      # True if a detail fetch would add useful text
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def uid(self) -> str:
        return f"{self.source}:{self.key}"

    def all_text(self) -> str:
        parts = [self.title, self.course, self.summary, self.text]
        return "\n".join(p for p in parts if p)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Opportunity":
        d = dict(d)
        d["coords"] = [tuple(c) for c in d.get("coords") or []]
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class RequirementInfo:
    """What the scanner could work out about entry requirements."""

    min_ucas: Optional[int] = None         # lowest UCAS tariff that gets you in
    ucas_firm: bool = False                # True = stated explicitly, False = estimated
    ucas_evidence: List[str] = field(default_factory=list)
    required_missing_subjects: List[str] = field(default_factory=list)   # e.g. ["Maths"]
    preferred_missing_subjects: List[str] = field(default_factory=list)
    matched_subjects: List[str] = field(default_factory=list)            # your subjects mentioned
    gcse_notes: List[str] = field(default_factory=list)
    gcse_short: List[str] = field(default_factory=list)
    no_alevels_needed: bool = False        # advert asks only for GCSEs (or says no A levels needed)
    degree_required: bool = False
    internal_only: bool = False
    notes: List[str] = field(default_factory=list)


@dataclass
class Assessment:
    """The verdict for one opportunity."""

    bucket: str                     # match | likely | check | excluded
    score: int
    region: str                     # yes | no | unknown | national
    level: Optional[int]
    level_status: str               # confirmed | degree_hint | lower | unknown
    ucas_verdict: str               # ok | too_high | probably_too_high | unknown
    fit: str                        # strong | good | possible | poor
    reasons: List[str] = field(default_factory=list)     # why it was put in this bucket
    highlights: List[str] = field(default_factory=list)  # good things to show
    requirements: RequirementInfo = field(default_factory=RequirementInfo)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class WatchAlert:
    """A change on an employer / provider page worth telling you about."""

    name: str
    url: str
    kind: str          # opened | changed | window | error
    message: str
    status: str = ""
