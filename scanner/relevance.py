"""How well an apprenticeship suits A levels in Economics, Business and Geography,
and what level it is."""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

# (pattern, points, label). Matched against title + course + route + summary.
FIT_KEYWORDS: List[Tuple[str, int, str]] = [
    # Economics
    (r"\beconom(?:ist|ists|ics|ic|y)\b", 6, "economics"),
    (r"\bpolicy\b|\bpublic sector\b|\bsocial research", 2, "policy / research"),
    # Business & finance
    (r"\bchartered manager\b|\bbusiness (?:management|leadership)\b|\bleadership and management\b|\bmanagement degree\b"
     r"|\boperations (?:or departmental )?manager\b|\bdepartmental manager\b|\boperations management\b|\bretail leadership\b", 5, "business management"),
    (r"\bbusiness\b", 2, "business"),
    (r"\baccount(?:ing|ancy|ant)\b|\baudit\b|\btax(?:ation)?\b|\bacca\b|\baca\b|\bcima\b|\bcta\b", 4, "accounting / audit / tax"),
    (r"\bfinanc(?:e|ial)\b|(?<!food )\bbank(?:ing|er)?\b|\binvestment\b|\bwealth\b|\bactuar", 4, "finance / banking"),
    (r"\binsurance\b|\bunderwrit|\brisk\b|\bcompliance\b", 3, "insurance / risk"),
    (r"\bconsult(?:ing|ancy|ant)\b|\badvisory\b|\bstrategy\b", 3, "consulting"),
    (r"\bproject (?:management|manager|controls|delivery)\b|\bprogramme management\b", 4, "project management"),
    (r"\bimprovement (?:specialist|practitioner|technician|leader)\b|\bcontinuous improvement\b|\bbusiness improvement\b"
     r"|\blean\b|\bsix sigma\b|\boperational excellence\b", 4, "business improvement"),
    (r"\bsupply chain\b|\bprocurement\b|\bcommercial\b|\blogistics\b|\bpurchasing\b", 4, "supply chain / commercial"),
    (r"\bmarketing\b|\bdigital marketer\b|\bsales\b|\bretail management\b", 3, "marketing / sales"),
    (r"\bdata analy|\bbusiness analy|\banalytics\b|\bdata scien", 3, "data / business analysis"),
    (r"\bhr\b|\bhuman resources\b|\bpeople professional\b|\btalent\b|\blearning and development\b", 2, "HR / people"),
    # Geography
    (r"\bgeograph", 6, "geography"),
    (r"\bgeospatial\b|\bgis\b|\bmapping\b|\bcartograph|\bhydrograph|\bsurvey(?:ing)? technician", 5, "geospatial / mapping"),
    (r"\btown planner\b|\btown planning\b|\burban planning\b|\bplanning officer\b|\bspatial planning\b|\bchartered town", 6, "town planning"),
    (r"\benvironment(?:al)?\b|\bsustainab|\bclimate\b|\bnet zero\b|\becolog|\bconservation\b|\bflood\b|\bwater resources\b|\bforest(?:ry|er)\b|\bwoodland\b|\bland management\b", 5, "environment / sustainability"),
    (r"\bsurveyor\b|\bsurveying\b|\bproperty\b|\breal estate\b|\bvaluation\b|\bestate management\b|\brural\b|\bland agent", 5, "surveying / property"),
    (r"\btransport planning\b|\btransport planner\b|\bhighways\b|\btransport\b", 3, "transport"),
    (r"\bhousing\b|\bregeneration\b|\bcommunity\b", 2, "housing / regeneration"),
    # Subject-neutral routes that accept any A levels
    (r"\bsolicitor\b|\blegal\b|\blaw\b|\bparalegal\b|\bchartered legal executive", 3, "law (no subject needed)"),
    (r"\bpolice\b|\bconstable\b|\bdetective\b", 2, "policing (no subject needed)"),
    (r"\bsocial work", 1, "social work"),
]

# Areas that usually need Maths/Science A levels, or are a poor fit.
POOR_FIT: List[Tuple[str, int, str]] = [
    (r"\bnurs(?:e|ing)\b|\bnursing associate\b|\bassistant practitioner\b|\bleader in adult care\b|\bmidwi|\bparamedic|\bphysiotherap|\boccupational therap|\bradiograph|\bpharmac|\bdental\b|\bpodiatr|\bdietitian|\bhealthcare science|\bodp\b|\boperating department", -6, "healthcare (needs health/science route)"),
    (r"\bteacher\b|\bteaching\b|\bearly years\b", -5, "teaching (usually needs a degree first)"),
    (r"\b(?:mechanical|electrical|electronic|aerospace|aeronautical|manufacturing|electro-mechanical|chemical|nuclear|structural|systems|control|software|embedded|marine)\s+engineer", -5, "engineering (usually needs Maths/Physics)"),
    (r"(?<!data )(?<!analytics )\bengineer(?:ing)?\b", -3, "engineering"),   # a data / analytics engineer is not
    (r"\bsoftware\b|\bcyber\b|\bdevops\b|\bnetwork engineer|\bdeveloper\b|\bcomputer science\b", -3, "software / cyber (often needs Maths/Computing)"),
    (r"\blaboratory\b|\bscientist\b|\bchemist\b", -4, "laboratory science"),
    (r"\bchef\b|\bhair\b|\bbeauty\b|\bcare worker\b|\bcarer\b", -4, "unrelated"),
]

ROUTE_POINTS = {
    "business and administration": 4,
    "legal, finance and accounting": 4,
    "sales, marketing and procurement": 4,
    "construction and the built environment": 2,
    "agriculture, environmental and animal care": 3,
    "transport and logistics": 2,
    "digital": 0,
    "protective services": 1,
    "creative and design": 0,
    "engineering and manufacturing": -3,
    "health and science": -3,
    "education and early years": -3,
    "care services": -3,
    "catering and hospitality": -2,
    "hair and beauty": -4,
}

FIT_ORDER = ["poor", "possible", "good", "strong"]


def fit_score(title: str, course: str = "", route: str = "", summary: str = "") -> Tuple[str, int, List[str]]:
    head = f"{title} {course}".lower()
    body = f"{summary[:1500]}".lower()
    score, labels = 0, []
    for rx, pts, label in FIT_KEYWORDS:
        if re.search(rx, head):
            score += pts
            labels.append(label)
        elif re.search(rx, body):
            score += max(1, pts // 2)
            labels.append(label)
    for rx, pts, label in POOR_FIT:
        if re.search(rx, head):
            score += pts
            labels.append(label)
    r = (route or "").strip().lower()
    if r in ROUTE_POINTS:
        score += ROUTE_POINTS[r]
    if score >= 8:
        fit = "strong"
    elif score >= 4:
        fit = "good"
    elif score >= 1:
        fit = "possible"
    else:
        fit = "poor"
    # de-duplicate labels, keep order
    seen, uniq = set(), []
    for l in labels:
        if l not in seen:
            uniq.append(l)
            seen.add(l)
    return fit, score, uniq


LEVEL_RE = re.compile(r"\blevel\s*([2-7])\b", re.I)
DEGREE_HINTS = re.compile(
    r"\bdegree[\s-]apprentic|\bdegree apprenticeship\b|\bintegrated degree\b|\(degree\)|"
    r"\bbsc\b|\bba\s*\(hons\)|\bba hons\b|\bbeng\b|\bmsc\b|\bmasters?\b|\bmaster's\b|"
    r"\bsolicitor apprentic|\bchartered (?:manager|surveyor|town planner|accountant|legal)\b|"
    r"\bbrightstart\b|\bflying start\b|\bkpmg360\b|\bprofessional accountan(?:t|cy)\b|"
    r"\bpolice constable degree\b|\bpcda\b|\bgraduate apprentic",
    re.I,
)
LOWER_HINTS = re.compile(
    r"\bintermediate apprenticeship\b|\badvanced apprenticeship\b|\bhigher apprenticeship\b|"
    r"\bt[\s-]?level\b|\baat\b|\bnvq\b|\bbtec\b|\bhnc\b|\bhnd\b|\bfoundation degree\b",
    re.I,
)
# Level 5 qualifications (used when Level 5 is one of the levels you want)
LEVEL5_HINTS = re.compile(
    r"\bfoundation degree\b|\bfd(?:a|sc)\b|\bhnd\b|\bhigher national diploma\b|"
    r"\bdiploma of higher education\b|\bdiphe\b", re.I)
# Below Level 5: intermediate (2), advanced (3), HNC / AAT (4). "Higher apprenticeship" covers 4-7.
LOWER_THAN_5 = re.compile(
    r"\bintermediate apprenticeship\b|\badvanced apprenticeship\b|\bt[\s-]?level\b|\bnvq\b|"
    r"\bhnc\b|\bhigher national certificate\b", re.I)


# "Level 3 Compliance & Risk apprenticeship", "the Level 4 Internal Audit Practitioner qualification":
# the qualification an advert leads to, wherever it appears on a long page.
QUAL_LEVEL = re.compile(
    r"\b(?i:level)\s*([2-7])\s+(?:(?:[A-Z][\w'’()-]*|&|and|of|in|for)\s+){1,7}"
    r"(?i:apprenticeship|qualification|standard|diploma|certificate)\b")


def detect_level(level: Optional[int], title: str, course: str, text: str,
                 min_level: int = 6) -> Tuple[Optional[int], str]:
    """Return (level, status). status: confirmed | degree_hint | lower | unknown.
    min_level is the lowest level you want (5 if you want Level 5 as well)."""
    if level:
        return level, ("confirmed" if level >= min_level else "lower")
    head = f"{title} {course}"
    levels_head = [int(x) for x in LEVEL_RE.findall(head)]
    if levels_head:
        top = max(levels_head)
        return top, ("confirmed" if top >= min_level else "lower")
    if DEGREE_HINTS.search(head):
        return None, "degree_hint"
    if min_level <= 5 and LEVEL5_HINTS.search(head):
        return 5, "confirmed"
    body = text[:6000]
    levels_body = [int(x) for x in LEVEL_RE.findall(body)]
    if any(l >= min_level for l in levels_body):
        # "Level 4 progressing to Level 6" reaches the level, but say so with less certainty
        status = "confirmed" if all(l >= min_level for l in levels_body) else "degree_hint"
        return max(levels_body), status
    quals = [int(x) for x in QUAL_LEVEL.findall(text)]
    if quals and max(quals) < min_level:
        return max(quals), "lower"
    if quals:
        return max(quals), "confirmed" if min(quals) >= min_level else "degree_hint"
    if DEGREE_HINTS.search(body):
        return None, "degree_hint"
    if min_level <= 5 and LEVEL5_HINTS.search(body):
        return 5, "degree_hint"
    if levels_body:
        return max(levels_body), "lower"
    lower = LOWER_THAN_5 if min_level <= 5 else LOWER_HINTS
    if lower.search(head):
        return None, "lower"
    return None, "unknown"
