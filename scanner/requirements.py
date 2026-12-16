"""Reads entry requirements out of advert text.

Works out:
  * the lowest UCAS tariff that would get you in (A-level grade strings like
    "BBC", "AAB", "A*AA", tariff numbers like "112 UCAS points", BTEC grades
    like "DMM", and phrases like "3 A levels at grade C or above")
  * required A-level subjects you do not take (e.g. Maths, Physics)
  * GCSE requirements
  * whether the role needs an existing degree or is only for current staff
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .models import RequirementInfo

GRADE_POINTS = {"A*": 56, "A": 48, "B": 40, "C": 32, "D": 24, "E": 16}
GRADE_ORDER = ["A*", "A", "B", "C", "D", "E"]

# BTEC Extended Diploma (3 A-level equivalent) tariff
BTEC_POINTS = {
    "D*D*D*": 168, "D*D*D": 160, "D*DD": 152, "DDD": 144, "DDM": 128,
    "DMM": 112, "MMM": 96, "MMP": 80, "MPP": 64, "PPP": 48,
}

NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "1": 1, "2": 2, "3": 3, "4": 4}

# Words that show a grade string is talking about exam grades
GRADE_CONTEXT = re.compile(
    r"a[\s-]?levels?|\bgrades?\b|ucas|tariff|or equivalent|predicted|minimum|"
    r"\bachieve|entry requirement|at least|qualifications?|typical offer|btec",
    re.I,
)

# Subjects. Keys are display names; values are regexes (lower-case text).
SUBJECT_PATTERNS: Dict[str, str] = {
    "Maths": r"\b(?:further\s+)?math(?:s|ematics)?\b",
    "Physics": r"\bphysics\b",
    "Chemistry": r"\bchemistry\b",
    "Biology": r"\bbiology\b",
    "Computer Science": r"\bcomputer\s+science\b|\bcomputing\b",
    "Electronics": r"\belectronics?\b",
    "Engineering": r"\bengineering\b(?=[^.]{0,20}\ba[\s-]?level)|\ba[\s-]?level\s+engineering\b",
    "Design & Technology": r"\bdesign\s*(?:&|and)\s*technology\b|\bd\s*&\s*t\b",
    "a science subject": r"\b(?:a|one)\s+(?:physical\s+)?science(?:\s+subject)?\b|\bscience\s+subjects?\b",
    "a STEM subject": r"\bstem\s+subjects?\b|\bstem\b(?=[^.]{0,15}a[\s-]?level)",
    "Economics": r"\beconomics\b",
    "Business": r"\bbusiness(?:\s+studies)?\b",
    "Geography": r"\bgeography\b",
    "Accounting": r"\baccounting\b(?=[^.]{0,20}a[\s-]?level)",
    "Law": r"\blaw\b(?=[^.]{0,20}a[\s-]?level)",
    "English": r"\benglish\b",
    "History": r"\bhistory\b",
    "Psychology": r"\bpsychology\b",
}

STRONG_WORDS = re.compile(
    r"\bmust\b|\bessential\b|\brequired?\b|\brequirements?\b|\bincluding\b|\binclude\b|"
    r"\bto include\b|\bin\s+(?:a[\s-]?level\s+)?(?=math|phys|chem|bio)|\bneed\b|\bminimum\b",
    re.I,
)
SOFT_WORDS = re.compile(
    r"desirabl|preferr|ideally|advantage|beneficial|welcome|useful|helpful|"
    r"\bsuch as\b|\be\.g\.|\bbonus\b|\bplus\b|\bnot essential\b|\bnot required\b",
    re.I,
)
ANY_SUBJECT = re.compile(r"\bany\s+(?:subject|discipline)s?\b|\bin any\b|\bsubject\s*:?\s*any\b", re.I)

DEGREE_REQUIRED = [
    r"\b(?:must|should|will need to|need to|required to|you)\s+(?:already\s+)?(?:have|hold|possess)\s+(?:a|an)\s+(?:[\w:.-]+\s+){0,4}(?:degree|bachelor)",
    r"\b2[:.][12]\b[^.\n]{0,40}\bdegree\b",
    r"\bdegree\b[^.\n]{0,30}\b(?:at|of|grade)\s+2[:.][12]\b",
    r"\b(?:undergraduate|honours|bachelor'?s?)\s+degree\s+(?:in|at|or above|is required|required)",
    r"\bgraduates?\s+only\b",
    r"\bdegree[\s-]qualified\b",
    r"\bnon[\s-]?property(?:[\s-]related)?\s+(?:honours\s+)?degree\b",
    r"\bgraduate\s+(?:entry|scheme|programme)\b[^.\n]{0,40}\brequire",
]
NOT_DEGREE = re.compile(
    r"(?:not|n't|never)\s+(?:already\s+)?(?:have|hold|possess|need|require)[^.\n]{0,40}degree|"
    r"no degree (?:is )?(?:required|needed)|without a degree|don'?t need a degree|"
    r"do not need a degree|degree is not required|not need a degree",
    re.I,
)
INTERNAL_ONLY = re.compile(
    r"\b(?:only\s+open\s+to|open\s+only\s+to|restricted\s+to|available\s+only\s+to|for)\s+"
    r"(?:existing|current|internal)\s+(?:staff|employees|colleagues|members of staff)\b|"
    r"\binternal\s+(?:applicants|candidates|vacancy)\s+only\b|"
    r"\bexisting\s+(?:staff|employees)\s+only\b",
    re.I,
)

UCAS_NUM_AFTER = re.compile(          # "112 UCAS points", "96 UCAS", "120 tariff points", "104 points"
    r"\b(\d{2,3})\s*\+?\s*(?:"
    r"\(?\s*(?:new\s+)?ucas\)?\s*(?:tariff\s*)?(?:points|pts)?"
    r"|(?:tariff\s*)?(?:points|pts)"
    r")(?![a-z])", re.I
)
UCAS_NUM_BEFORE = re.compile(
    r"\b(?:ucas|tariff)\b(?:\s*(?:tariff|points?|score|of|:|-|–|in|any|at\s+least|minimum(?:\s+of)?|a|total|\(grade))*\s*(\d{2,3})\b",
    re.I,
)
GRADE_STRING = re.compile(r"(?<![A-Za-z*])((?:A\*|[A-E]){3})(?![A-Za-z*])")
BTEC_STRING = re.compile(r"(?<![A-Za-z*])((?:D\*|D|M|P){3})(?![A-Za-z*])")
COUNT_LEVEL_GRADE = re.compile(
    r"\b(one|two|three|four|[1-4])\s*(?:x\s*)?(?:full\s+)?a[\s-]?levels?\b"
    r"(?P<tail>[^.\n;]{0,60})",
    re.I,
)
GRADE_RANGE_IN_TAIL = re.compile(r"\bA\*?\s*(?:[-–]|to)\s*(?P<low>[A-E])\b")
SINGLE_GRADE_IN_TAIL = re.compile(
    r"(?:grades?\s*(?:of\s*)?|at\s+|minimum\s+(?:of\s+)?)(A\*|[A-E])(?![A-Za-z*])"
    r"|\b(?P<grade2>[A-E])\s+(?:grade\s+)?or\s+(?:above|higher|better)\b",
)
# Subject names on Find an Apprenticeship that mean "any subject": "Any", "3 A-Levels", "Another subject"
ANY_SUBJECT_NAME = re.compile(
    r"^\s*(?:any(?:thing)?|any subjects?|all subjects|n/?a|none|not specified|"
    r"(?:\d+|one|two|three)\s*(?:x\s*)?(?:full\s+)?(?:a[\s-]?levels?|subjects?)|"
    r"(?:an)?other(?: subjects?)?|another subject|subject of (?:your )?choice)\s*(?:\(|,|$)", re.I)

# Adverts that ask for no A levels at all (you qualify whatever your grades)
NO_ALEVELS = re.compile(
    r"\bno (?:specific |minimum )?(?:a[\s-]?level|ucas)(?: tariff)?(?: points| grades?)? (?:are |is )?"
    r"(?:asked for|required|needed|requirements?)\b"
    r"|\b(?:a[\s-]?levels?|ucas points) (?:are|is) not (?:required|needed|essential)\b"
    r"|\byou (?:do not|don'?t) need (?:any )?a[\s-]?levels\b", re.I)
# Find an Apprenticeship advert pages: "Essential qualifications GCSE in: English and Maths (grade C) ..."
FAA_ESSENTIAL = re.compile(
    r"essential qualifications\s*:?(.{0,400}?)(?=desirable qualifications|share if you have|\bskills\b|"
    r"about this employer|$)", re.I | re.S)
LEVEL3_WORDS = re.compile(r"a[\s-]?level|ucas|btec|t[\s-]?level|level 3|diploma|degree|higher|baccalaureate", re.I)
NON_LEVEL3_QUALS = re.compile(r"gcse|functional skills|level [12]\b|english|math", re.I)

# Find an Apprenticeship advert pages list A levels one by one:
# "A Level in: Economics (grade B) any (grade C) any (grade C)"
FAA_A_LEVELS = re.compile(r"\ba[\s-]?levels?\s+in\s*:\s*((?:[^()\n]{1,40}?\(grade\s*(?:A\*|[A-E])\)\s*){1,4})", re.I)
FAA_GRADE = re.compile(r"\(grade\s*(A\*|[A-E])\)", re.I)
GCSE_SENTENCE = re.compile(r"\bgcses?\b", re.I)
GCSE_GRADE = re.compile(r"\bgrades?\s*(?:of\s*)?([4-9])\b|\b([4-9])\s*(?:or above|\+|-\s*9)|\bgrade\s*([A-C])\b", re.I)


def _sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+|•|•|;", text)
    return [p.strip() for p in parts if p and p.strip()]


def grades_to_points(grades: str) -> Optional[int]:
    tokens = re.findall(r"A\*|[A-E]", grades)
    if not tokens:
        return None
    # grade strings are written best grade first, e.g. "ABB" not "BBA"
    idx = [GRADE_ORDER.index(t) for t in tokens]
    if idx != sorted(idx):
        return None
    return sum(GRADE_POINTS[t] for t in tokens)


def _context_ok(text: str, start: int, end: int, window: int = 70) -> bool:
    ctx = text[max(0, start - window): end + window]
    return bool(GRADE_CONTEXT.search(ctx))


def _looks_like_broadcaster(text: str, start: int, end: int) -> bool:
    ctx = text[max(0, start - 25): end + 25].lower()
    return bool(re.search(r"\bthe bbc\b|bbc (?:news|studios|bitesize|radio|one|two|three|iplayer|world|bristol|south west)", ctx))


def parse_ucas(text: str) -> Tuple[Optional[int], bool, List[str]]:
    """Return (lowest tariff mentioned, firm?, evidence snippets)."""
    firm: List[Tuple[int, str]] = []
    soft: List[Tuple[int, str]] = []

    def snippet(s: int, e: int) -> str:
        a, b = max(0, s - 40), min(len(text), e + 40)
        while a > 0 and not text[a - 1].isspace() and s - a < 60:
            a -= 1
        while b < len(text) and not text[b].isspace() and b - e < 60:
            b += 1
        return " ".join(text[a:b].split())

    for rx in (UCAS_NUM_AFTER, UCAS_NUM_BEFORE):
        for m in rx.finditer(text):
            val = int(m.group(1))
            ctx = text[max(0, m.start() - 60): m.end() + 60].lower()
            if "ucas" not in ctx and "tariff" not in ctx:
                continue
            if not 40 <= val <= 200:   # >200 = old pre-2017 tariff, ignore
                continue
            firm.append((val, snippet(m.start(), m.end())))

    for m in GRADE_STRING.finditer(text):
        g = m.group(1)
        if g in {"ACE", "BAD", "CAB", "DAB", "BED", "BEE", "ADD", "ABE"}:
            continue
        if g == "BBC" and _looks_like_broadcaster(text, m.start(), m.end()):
            continue
        if not _context_ok(text, m.start(), m.end()):
            continue
        pts = grades_to_points(g)
        if pts:
            firm.append((pts, snippet(m.start(), m.end())))

    for m in BTEC_STRING.finditer(text):
        g = m.group(1)
        ctx = text[max(0, m.start() - 80): m.end() + 80].lower()
        if "btec" not in ctx and "extended diploma" not in ctx:
            continue
        if g in BTEC_POINTS:
            firm.append((BTEC_POINTS[g], snippet(m.start(), m.end())))

    for m in FAA_A_LEVELS.finditer(text):
        grades = [g.upper() for g in FAA_GRADE.findall(m.group(1))]
        grades.sort(key=GRADE_ORDER.index)
        if len(grades) >= 2:              # one listed A level alone isn't the full offer
            firm.append((sum(GRADE_POINTS[g] for g in grades), snippet(m.start(), m.end())))

    for m in COUNT_LEVEL_GRADE.finditer(text):
        n = NUMBER_WORDS.get(m.group(1).lower())
        tail = m.group("tail") or ""
        rm = GRADE_RANGE_IN_TAIL.search(tail)
        gm = SINGLE_GRADE_IN_TAIL.search(tail)
        if not n or not (rm or gm):
            continue
        grade = rm.group("low") if rm else (gm.group(1) or gm.group("grade2"))
        if grade:
            firm.append((n * GRADE_POINTS[grade], snippet(m.start(), m.end())))

    if firm:
        val = min(v for v, _ in firm)
        return val, True, [s for v, s in firm if v == val][:2] + [s for v, s in firm if v != val][:2]
    if soft:
        val = min(v for v, _ in soft)
        return val, False, [s for _, s in soft][:3]
    return None, False, []


def _a_level_segments(sentence: str) -> List[str]:
    """Parts of a sentence that talk about A levels (stopping at any GCSE part)."""
    low = sentence.lower()
    segs = []
    for m in re.finditer(r"a[\s-]?levels?|\bucas\b|\blevel\s*3\b|\ba2\b", low):
        seg = low[m.start(): m.start() + 220]
        g = re.search(r"\bgcses?\b", seg)
        if g:
            seg = seg[: g.start()]
        segs.append(seg)
    # also catch "Maths A level" (subject before the phrase)
    for m in re.finditer(r"([a-z ,&]{3,40})\s+a[\s-]?levels?", low):
        pre = m.group(1)
        if "gcse" not in pre:
            segs.append(pre)
    return segs


def _held_aliases(held: Sequence[str]) -> List[str]:
    out = []
    for h in held:
        out.append(h.lower())
        if h.lower().startswith("business"):
            out.append("business")
    return out


def parse_subjects(text: str, held: Sequence[str]) -> Tuple[List[str], List[str], List[str]]:
    """Return (required_missing, preferred_missing, matched_held)."""
    held_names = {h.lower() for h in _held_aliases(held)}
    required, preferred, matched = [], [], []
    for sent in _sentences(text):
        for seg in _a_level_segments(sent):
            mentioned = [name for name, rx in SUBJECT_PATTERNS.items() if re.search(rx, seg, re.I)]
            if not mentioned:
                continue
            held_here = [m for m in mentioned if m.lower() in held_names]
            missing_here = [m for m in mentioned if m.lower() not in held_names
                            and m not in ("English", "History", "Psychology", "Law", "Accounting")]
            for h in held_here:
                if h not in matched:
                    matched.append(h)
            if not missing_here:
                continue
            soft = bool(SOFT_WORDS.search(sent)) or bool(ANY_SUBJECT.search(seg))
            # "Maths, Economics or Geography" -> one of your subjects satisfies it
            alternative = bool(held_here) and re.search(r"\bor\b|/", seg)
            for s in missing_here:
                if s == "a science subject" and "geography" in seg:
                    soft = True
                if alternative or soft or not STRONG_WORDS.search(sent):
                    if s not in preferred and s not in required:
                        preferred.append(s)
                else:
                    if s not in required:
                        required.append(s)
                    if s in preferred:
                        preferred.remove(s)
    return required, preferred, matched


def parse_gcse(text: str, gcse_profile: Dict[str, Optional[int]]) -> Tuple[List[str], List[str]]:
    notes, short = [], []
    for sent in _sentences(text):
        if not GCSE_SENTENCE.search(sent):
            continue
        low = sent.lower()
        for subj, rx in (("maths", r"math"), ("english", r"english")):
            if not re.search(rx, low):
                continue
            # find a grade within ~60 chars after the subject mention
            m = re.search(rx + r"[^.]{0,60}", low)
            seg = m.group(0) if m else low
            g = GCSE_GRADE.search(seg) or GCSE_GRADE.search(low)
            grade = None
            if g:
                if g.group(1) or g.group(2):
                    grade = int(g.group(1) or g.group(2))
                elif g.group(3):
                    grade = {"A": 7, "B": 6, "C": 4}[g.group(3).upper()]
            note = f"GCSE {subj.title()}" + (f" grade {grade}+" if grade else "")
            if note not in notes:
                notes.append(note)
            mine = gcse_profile.get(subj)
            if grade and mine and int(mine) < grade:
                msg = f"GCSE {subj.title()} grade {grade} needed (you entered {mine})"
                if msg not in short:
                    short.append(msg)
    return notes, short


def parse_structured(quals: Iterable[Dict[str, str]], held: Sequence[str]) -> RequirementInfo:
    """Read the structured 'qualifications' list from the Find an Apprenticeship API."""
    info = RequirementInfo()
    held_names = {h.lower() for h in _held_aliases(held)}
    per_subject_points = []
    for q in quals or []:
        qtype = str(q.get("qualificationType") or q.get("type") or "").strip()
        subject = str(q.get("subject") or "").strip()
        grade = str(q.get("grade") or "").strip()
        weighting = str(q.get("weighting") or "Essential").strip().lower()
        tlow = qtype.lower()
        if "ucas" in tlow:
            m = re.search(r"\d{2,3}", grade)
            if m and 40 <= int(m.group()) <= 200:
                info.ucas_evidence.append(f"{qtype}: {grade} ({weighting})")
                if info.min_ucas is None or int(m.group()) < info.min_ucas:
                    info.min_ucas = int(m.group())
                    info.ucas_firm = True
        elif "a level" in tlow or "a-level" in tlow or tlow == "as level":
            gm = re.match(r"\s*(A\*|[A-E])", grade.upper())
            if gm:
                per_subject_points.append(GRADE_POINTS[gm.group(1)])
            sub_low = subject.lower()
            if sub_low and not ANY_SUBJECT_NAME.match(sub_low):
                is_held = any(h in sub_low for h in held_names)
                if is_held:
                    info.matched_subjects.append(subject)
                else:
                    target = info.required_missing_subjects if weighting == "essential" else info.preferred_missing_subjects
                    target.append(f"{subject} (grade {grade})" if grade else subject)
            info.ucas_evidence.append(f"A Level {subject or 'any'} grade {grade or '?'} ({weighting})")
        elif "btec" in tlow:
            g = grade.upper().replace(" ", "")
            if g in BTEC_POINTS:
                pts = BTEC_POINTS[g]
                info.ucas_evidence.append(f"BTEC {grade} ({weighting})")
                if info.min_ucas is None or pts < info.min_ucas:
                    info.min_ucas, info.ucas_firm = pts, True
        elif "gcse" in tlow:
            info.gcse_notes.append(f"GCSE {subject} grade {grade}".strip())
    if info.min_ucas is None and per_subject_points:
        # Grades given per subject, number of A levels not stated: assume three.
        info.min_ucas = min(per_subject_points) * 3
        info.ucas_firm = False
        info.notes.append("Estimated from per-subject A-level grade (assumed 3 A levels)")
    return info


def analyse(text: str, quals: Iterable[Dict[str, str]] = (), held: Sequence[str] = (),
            gcse_profile: Optional[Dict[str, Optional[int]]] = None) -> RequirementInfo:
    gcse_profile = gcse_profile or {}
    info = parse_structured(quals, held)

    ucas, firm, evidence = parse_ucas(text or "")
    if ucas is not None:
        if info.min_ucas is None or (firm and not info.ucas_firm) or (firm == info.ucas_firm and ucas < info.min_ucas):
            info.min_ucas, info.ucas_firm = ucas, firm
        info.ucas_evidence.extend(evidence)

    req, pref, matched = parse_subjects(text or "", held)
    for s in req:
        if not any(s.lower() in r.lower() for r in info.required_missing_subjects):
            info.required_missing_subjects.append(s)
    for s in pref:
        if not any(s.lower() in r.lower() for r in info.preferred_missing_subjects + info.required_missing_subjects):
            info.preferred_missing_subjects.append(s)
    for s in matched:
        if s not in info.matched_subjects:
            info.matched_subjects.append(s)

    notes, short = parse_gcse(text or "", gcse_profile)
    info.gcse_notes.extend(n for n in notes if n not in info.gcse_notes)
    info.gcse_short.extend(short)

    t = text or ""
    if not NOT_DEGREE.search(t):
        for rx in DEGREE_REQUIRED:
            if re.search(rx, t, re.I):
                info.degree_required = True
                break
    info.internal_only = bool(INTERNAL_ONLY.search(t))
    if info.min_ucas is None:
        info.no_alevels_needed = _asks_for_no_alevels(t, quals)
    return info


def _asks_for_no_alevels(text: str, quals: Iterable[Dict[str, str]] = ()) -> bool:
    """True when the advert's essential qualifications are only GCSEs (or it says outright
    that no A levels are needed). Adverts that just don't mention grades stay unknown."""
    if NO_ALEVELS.search(text):
        return True
    m = FAA_ESSENTIAL.search(text)
    if m and LEVEL3_WORDS.search(m.group(1)):
        return False                     # the advert's own list asks for something at A level standard
    essential = [q for q in quals or []
                 if str(q.get("weighting") or "Essential").strip().lower() == "essential"]
    if essential:
        types = " ".join(str(q.get("qualificationType") or q.get("type") or "") for q in essential)
        return bool(NON_LEVEL3_QUALS.search(types)) and not LEVEL3_WORDS.search(types)
    return bool(m and re.search(r"gcse", m.group(1), re.I))
