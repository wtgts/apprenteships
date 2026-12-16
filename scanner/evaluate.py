"""Puts every opportunity into a bucket:

  match    - at a level you want (5, 6 or 7 by default), in the South West, entry requirement found and <= your max,
             and a good fit for Economics / Business / Geography
  likely   - same, but the advert doesn't state grades (most adverts don't)
  check    - could be right but something is unclear (location, level, requirement)
  excluded - fails a rule (with the reason recorded so you can see why), including
             adverts whose link shows they have closed or been taken down
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

from .linkcheck import closed_reason
from .models import Assessment, Opportunity
from .region import classify
from .relevance import FIT_ORDER, detect_level, fit_score
from .requirements import analyse


def _bump(fit: str, steps: int) -> str:
    i = max(0, min(len(FIT_ORDER) - 1, FIT_ORDER.index(fit) + steps))
    return FIT_ORDER[i]


def assess(opp: Opportunity, profile: Dict[str, Any], today: date = None) -> Assessment:
    today = today or date.today()
    held: List[str] = profile.get("a_levels", [])
    max_ucas: int = int(profile.get("max_ucas_points", 112))
    levels = set(int(x) for x in profile.get("levels", [5, 6, 7]))
    min_fit = profile.get("min_fit", "possible")

    region, region_reason = classify(
        postcodes=opp.postcodes, coords=opp.coords, location_text=opp.location,
        body_text=opp.all_text(), national=opp.national, region_hint=opp.region_hint, title=opp.title,
    )
    level, level_status = detect_level(opp.level, opp.title, opp.course, opp.all_text(), min_level=min(levels))
    req = analyse(opp.all_text(), opp.qualifications, held, profile.get("gcse") or {})
    fit, score, labels = fit_score(opp.title, opp.course, opp.route, f"{opp.summary}\n{opp.text}")

    if req.matched_subjects:
        fit = _bump(fit, 1)
        score += 3
    if req.min_ucas is None and req.no_alevels_needed:
        ucas_verdict = "ok"                      # only GCSEs asked for - any A level grades will do
        score += 3
    elif req.min_ucas is None:
        ucas_verdict = "unknown"
    elif req.min_ucas <= max_ucas:
        ucas_verdict = "ok"
        score += 3
    elif req.ucas_firm:
        ucas_verdict = "too_high"
    else:
        ucas_verdict = "probably_too_high"

    a = Assessment(bucket="check", score=score, region=region, level=level,
                   level_status=level_status, ucas_verdict=ucas_verdict, fit=fit,
                   requirements=req)

    # ---- highlights shown in notifications / report
    if region == "yes":
        a.highlights.append(f"South West ({region_reason})")
        a.score += 2
    if level:
        a.highlights.append(f"Level {level}")
    if ucas_verdict == "ok" and req.min_ucas is None:
        a.highlights.append("No A level grades asked for (GCSEs only)")
    elif ucas_verdict == "ok":
        a.highlights.append(f"Entry {req.min_ucas} UCAS points or less (you: up to {max_ucas})")
    elif ucas_verdict == "unknown":
        a.highlights.append("No grade requirement stated")
    if req.matched_subjects:
        a.highlights.append("Mentions your subject(s): " + ", ".join(req.matched_subjects))
    if labels:
        a.highlights.append("Fit: " + ", ".join(labels[:4]))

    # ---- hard exclusions
    excl: List[str] = []
    if opp.closing_date:
        try:
            if date.fromisoformat(opp.closing_date[:10]) < today:
                excl.append(f"closed on {opp.closing_date[:10]}")
        except ValueError:
            pass
    link = (opp.extra or {}).get("link") or {}
    if link.get("state") in ("closed", "gone"):
        excl.append(f"no longer available: {link.get('reason') or link.get('state')}")
    elif opp.source != "faa_api":
        why = closed_reason(opp.text, head_only=False) if opp.text else ""
        if why:
            excl.append(f"no longer available: advert says “{why}”")
    if region == "no":
        excl.append(f"not in the South West ({region_reason})")
    if level_status == "lower" or (level is not None and level not in levels and level_status == "confirmed"):
        excl.append(f"level {level or f'below {min(levels)}'} (you want levels {', '.join(map(str, sorted(levels)))})")
    if ucas_verdict == "too_high":
        excl.append(f"needs {req.min_ucas} UCAS points (over your {max_ucas})")
    if req.required_missing_subjects:
        excl.append("requires A level(s) you don't take: " + ", ".join(req.required_missing_subjects))
    if req.degree_required and profile.get("exclude_if_degree_required", True):
        excl.append("needs an existing degree")
    if req.internal_only and profile.get("exclude_internal_only", True):
        excl.append("only open to existing staff")
    if min_fit != "any" and FIT_ORDER.index(fit) < FIT_ORDER.index(min_fit):
        excl.append(f"poor fit for {', '.join(held)} ({', '.join(labels[:3]) or 'no related keywords'})")

    if excl:
        a.bucket = "excluded"
        a.reasons = excl
        return a

    # ---- match / likely / check
    unclear: List[str] = []
    if region in ("unknown", "national"):
        unclear.append(region_reason)
    if level_status == "unknown":
        unclear.append("level not stated - may not be a degree apprenticeship")
    if level_status == "degree_hint" and level is None:
        a.highlights.append("Looks degree-level (BSc/BA/MSc or 'degree apprenticeship')")
    if level_status == "degree_hint" and level:
        a.highlights.append(f"Mentions Level {level}, possibly after a lower-level start")
    if ucas_verdict == "probably_too_high":
        unclear.append(f"grades suggest about {req.min_ucas} UCAS points - check the advert")
    if req.gcse_short:
        unclear.extend(req.gcse_short)
    if req.preferred_missing_subjects:
        a.highlights.append("Prefers (not required): " + ", ".join(req.preferred_missing_subjects))

    degree_level = level_status in ("confirmed", "degree_hint")
    if not unclear and degree_level and region == "yes":
        if ucas_verdict == "ok" and FIT_ORDER.index(fit) >= FIT_ORDER.index("good"):
            a.bucket = "match"
            a.reasons = ["meets every rule"]
            a.score += 5
        else:
            a.bucket = "likely"
            a.reasons = ["right level, in the South West; grades not stated" if ucas_verdict == "unknown"
                         else "right level, in the South West; weaker subject fit"]
    else:
        a.bucket = "check"
        a.reasons = unclear or ["some details unclear"]
    return a
