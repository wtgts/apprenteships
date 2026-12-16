"""Decides whether an advert is in South West England.

Order of evidence: postcodes -> map coordinates -> place names in the text.
"""
from __future__ import annotations

import re
from typing import Iterable, List, Optional, Sequence, Tuple

# Postcode areas that are (almost) entirely in the South West region.
SW_POSTCODE_AREAS = {"BA", "BS", "DT", "EX", "GL", "PL", "TA", "TQ", "TR", "BH", "SN", "SP"}
# Districts inside those areas that are actually in Hampshire / Oxfordshire.
NOT_SW_DISTRICTS = {"BH24", "BH25", "SP6", "SP10", "SP11", "SN7"}

POSTCODE_RE = re.compile(r"\b([A-Z]{1,2})(\d[A-Z\d]?)\s*(\d[A-Z]{2})\b")
OUTWARD_RE = re.compile(r"\b(BA|BS|DT|EX|GL|PL|TA|TQ|TR|BH|SN|SP)(\d{1,2})\b")

SW_PLACES = [
    "south west england", "south west of england", "south-west england", "the south west",
    "bristol", "bath", "cornwall", "devon", "somerset", "dorset", "wiltshire", "gloucestershire",
    "isles of scilly", "torbay", "exeter", "plymouth", "truro", "taunton", "swindon", "gloucester",
    "cheltenham", "bournemouth", "poole", "salisbury", "yeovil", "bridgwater", "weston-super-mare",
    "weston super mare", "torquay", "paignton", "brixham", "barnstaple", "newquay", "falmouth",
    "penzance", "st austell", "bodmin", "camborne", "redruth", "dorchester", "weymouth",
    "christchurch", "chippenham", "trowbridge", "frome", "glastonbury", "stroud", "tewkesbury",
    "cirencester", "filton", "portishead", "clevedon", "keynsham", "yate", "thornbury",
    "newton abbot", "exmouth", "tiverton", "bideford", "okehampton", "tavistock", "ivybridge",
    "totnes", "launceston", "bude", "liskeard", "saltash", "devonport", "malmesbury", "melksham",
    "devizes", "marlborough", "warminster", "corsham", "calne", "wimborne", "ferndown", "bridport",
    "sherborne", "shaftesbury", "templecombe", "minehead", "chard", "shepton mallet",
    "midsomer norton", "radstock", "avonmouth", "hinkley point", "aztec west", "almondsbury",
    "patchway", "bradley stoke", "emersons green", "cribbs causeway", "honiton", "cullompton",
    "sidmouth", "dawlish", "teignmouth", "dartmouth", "kingsbridge", "st ives", "hayle",
    "helston", "wadebridge", "padstow", "lyme regis", "swanage", "wareham", "blandford",
    "verwood", "highcliffe", "nailsea", "burnham-on-sea", "cheddar", "wotton-under-edge",
    "dursley", "lydney", "coleford", "cinderford", "newent", "moreton-in-marsh",
    "stow-on-the-wold", "tetbury", "chipping sodbury", "westbury", "royal wootton bassett",
    "highworth", "tidworth", "amesbury", "bulford", "larkhill", "abbey wood, bristol",
    "mod abbey wood", "lyneham", "boscombe down", "gloucester business park", "quedgeley",
    "bishops cleeve", "staverton", "culdrose", "yelverton", "plympton", "plymstock",
]
_PLACE_RE = re.compile(r"\b(" + "|".join(re.escape(p) for p in sorted(SW_PLACES, key=len, reverse=True)) + r")\b", re.I)

# Places that clash with SW names or show a non-SW location clearly.
NON_SW_HINTS = re.compile(
    r"\b(london|birmingham|manchester|leeds|liverpool|newcastle|sheffield|nottingham|leicester|"
    r"cardiff|swansea|newport|reading|oxford|southampton|portsmouth|brighton|cambridge|norwich|"
    r"glasgow|edinburgh|belfast|coventry|derby|milton keynes|basingstoke|winchester|guildford|"
    r"york|hull|preston|bolton|stoke|wolverhampton|telford|hereford|worcester|crawley|luton)\b",
    re.I,
)
SOMERSET_HOUSE = re.compile(r"somerset house", re.I)

# An advert title that names another region ("... - North West West Midlands") is for that region.
OTHER_REGION = re.compile(
    r"\b(?:north[\s-]+west|north[\s-]+east|south[\s-]+east|east[\s-]+midlands|west[\s-]+midlands|"
    r"east of england|east anglia|yorkshire|humber|london|scotland|wales|northern ireland)\b", re.I)
# Towns and counties outside the South West that advert titles name ("... - Birmingham - 2027").
# Case-sensitive, so "reading" in a sentence isn't mistaken for the town.
OTHER_PLACE = re.compile(
    r"\b(?:Birmingham|Manchester|Leeds|Liverpool|Sheffield|Newcastle|Nottingham|Leicester|Coventry|Derby|"
    r"Derbyshire|Ashbourne|Edinburgh|Glasgow|Aberdeen|Rosyth|Belfast|Cardiff|Swansea|Warrington|Chatham|Kent|"
    r"Essex|Surrey|Sussex|Cambridge|Southampton|Portsmouth|Brighton|Guildford|Ipswich|Norwich|"
    r"Milton Keynes|Halifax|Telford|Cumbria|Barrow|Harrogate|Rutherglen|Leicestershire|Lincolnshire)\b")
SW_REGION = re.compile(r"\bsouth[\s-]*west\b", re.I)
# "Recruiting nationally", "This is a mobile role ... any area of the UK", "National role."
NATIONAL = re.compile(
    r"recruiting nationally|\bnational (?:role|vacancy|position|programme)\b|"
    r"\bany (?:area|part|region|location) of the uk\b|\banywhere in the uk\b|"
    r"\b(?:project )?(?:sites|locations|offices) across the uk\b", re.I)

# Rough outline of South West England (lon, lat) used only when no postcode is known.
SW_POLYGON: List[Tuple[float, float]] = [
    (-5.80, 50.00), (-5.20, 49.90), (-3.60, 50.15), (-2.95, 50.68), (-2.45, 50.45),
    (-1.70, 50.72), (-1.82, 50.80), (-1.86, 50.90), (-1.83, 50.97), (-1.62, 51.00), (-1.58, 51.20),
    (-1.55, 51.45), (-1.60, 51.60), (-1.70, 51.70), (-1.62, 51.95), (-1.78, 52.12),
    (-2.10, 52.03), (-2.35, 52.00), (-2.60, 51.95), (-2.67, 51.80), (-2.67, 51.62),
    (-2.95, 51.45), (-3.30, 51.25), (-4.20, 51.22), (-4.60, 51.02), (-4.95, 50.65),
    (-5.40, 50.35), (-5.80, 50.10),
]
SCILLY_BOX = (-6.55, 49.85, -6.20, 50.00)  # min lon, min lat, max lon, max lat


def postcode_in_sw(postcode: str) -> Optional[bool]:
    pc = postcode.upper().strip()
    m = POSTCODE_RE.search(pc) or re.match(r"([A-Z]{1,2})(\d[A-Z\d]?)\b", pc)
    if not m:
        return None
    area, district = m.group(1), m.group(1) + m.group(2)
    if area not in SW_POSTCODE_AREAS:
        return False
    return district not in NOT_SW_DISTRICTS


def find_postcodes(text: str) -> List[str]:
    out = []
    for m in POSTCODE_RE.finditer(text or ""):
        pc = f"{m.group(1)}{m.group(2)} {m.group(3)}"
        if pc not in out:
            out.append(pc)
    return out


def point_in_sw(lat: float, lon: float) -> bool:
    if SCILLY_BOX[0] <= lon <= SCILLY_BOX[2] and SCILLY_BOX[1] <= lat <= SCILLY_BOX[3]:
        return True
    inside = False
    pts = SW_POLYGON
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > lat) != (yj > lat):
            x_cross = (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
            if lon < x_cross:
                inside = not inside
        j = i
    return inside


def sw_places_in(text: str) -> List[str]:
    if not text:
        return []
    cleaned = SOMERSET_HOUSE.sub(" ", text)
    found = []
    for m in _PLACE_RE.finditer(cleaned):
        p = m.group(1).lower()
        if p not in found:
            found.append(p)
    return found


def classify(postcodes: Sequence[str] = (), coords: Iterable[Tuple[float, float]] = (),
             location_text: str = "", body_text: str = "", national: bool = False,
             region_hint: Optional[str] = None, title: str = "") -> Tuple[str, str]:
    """Return (verdict, reason). verdict is yes | no | unknown | national."""
    pcs = list(postcodes)
    results = [postcode_in_sw(p) for p in pcs]
    if any(r is True for r in results):
        hit = [p for p, r in zip(pcs, results) if r]
        return "yes", f"postcode {hit[0]}"
    coords = [c for c in coords if c and c[0] and c[1]]
    if any(point_in_sw(lat, lon) for lat, lon in coords):
        return "yes", "map location"
    if pcs and all(r is False for r in results):
        return "no", f"postcode {pcs[0]} is outside the South West"
    if coords:
        return "no", "map location outside the South West"

    other = OTHER_REGION.search(title or "") or (OTHER_PLACE.search(title or "")
                                                  if not sw_places_in(location_text) else None)
    if other and not SW_REGION.search(title) and not sw_places_in(title):
        return "no", f"advert is for {other.group(0).title()}"

    loc_places = sw_places_in(location_text) or sw_places_in(title)
    if loc_places:
        return "yes", f"location mentions {loc_places[0].title()}"
    loc_out = find_postcodes(location_text)
    if loc_out:
        return classify(postcodes=loc_out, national=national)
    if location_text and NON_SW_HINTS.search(location_text) and not national:
        return "no", f"location is {location_text.strip()[:40]}"
    national = national or bool(NATIONAL.search(f"{location_text}\n{body_text[:4000]}"))
    if national:
        # A national advert that names a South West base ("Exeter or Bristol offices") is South West.
        body_places = sw_places_in(f"{title}\n{body_text[:4000]}")
        if body_places or SW_REGION.search(title or ""):
            where = body_places[0].title() if body_places else "the South West"
            return "yes", f"national advert that mentions {where}"
        return "national", "national role - could be based anywhere in the UK; ask if South West placements are possible"
    if region_hint == "south_west":
        return "yes", "source was searched for the South West"

    body_pcs = find_postcodes(body_text)
    body_res = [postcode_in_sw(p) for p in body_pcs]
    if any(r is True for r in body_res):
        return "yes", f"advert mentions postcode {body_pcs[body_res.index(True)]}"
    body_places = sw_places_in(body_text[:4000])
    if body_places:
        return "yes", f"advert mentions {body_places[0].title()}"
    if body_pcs:
        return "no", f"advert postcode {body_pcs[0]} is outside the South West"
    return "unknown", "no location found"
