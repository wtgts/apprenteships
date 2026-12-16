"""Loads config.yaml and secrets (from environment variables or a .env file)."""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any, Dict

import yaml

SECRET_NAMES = [
    "FAA_API_KEY", "REED_API_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY", "JOOBLE_API_KEY",
    "PUSH_SETUP", "NTFY_TOPIC", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "DISCORD_WEBHOOK_URL",
    "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "EMAIL_FROM", "EMAIL_TO",
]

# Search centres cover the whole South West region with overlapping circles.
# 'name' is what the GOV.UK website / job boards search for; lat/lon are used by the API.
DEFAULT_CENTRES = [
    {"name": "Bristol, Bristol", "lat": 51.4545, "lon": -2.5879, "miles": 20},
    {"name": "Bath, Somerset", "lat": 51.3811, "lon": -2.3590, "miles": 15},
    {"name": "Gloucester, Gloucestershire", "lat": 51.8642, "lon": -2.2382, "miles": 20},
    {"name": "Cheltenham, Gloucestershire", "lat": 51.8994, "lon": -2.0783, "miles": 15},
    {"name": "Swindon, Wiltshire", "lat": 51.5558, "lon": -1.7797, "miles": 20},
    {"name": "Chippenham, Wiltshire", "lat": 51.4586, "lon": -2.1150, "miles": 15},
    {"name": "Salisbury, Wiltshire", "lat": 51.0688, "lon": -1.7945, "miles": 20},
    {"name": "Taunton, Somerset", "lat": 51.0150, "lon": -3.1029, "miles": 20},
    {"name": "Yeovil, Somerset", "lat": 50.9421, "lon": -2.6336, "miles": 20},
    {"name": "Bournemouth, Dorset", "lat": 50.7192, "lon": -1.8808, "miles": 15},
    {"name": "Dorchester, Dorset", "lat": 50.7154, "lon": -2.4367, "miles": 20},
    {"name": "Exeter, Devon", "lat": 50.7184, "lon": -3.5339, "miles": 30},
    {"name": "Barnstaple, Devon", "lat": 51.0800, "lon": -4.0580, "miles": 30},
    {"name": "Plymouth, Devon", "lat": 50.3755, "lon": -4.1427, "miles": 20},
    {"name": "Launceston, Cornwall", "lat": 50.6370, "lon": -4.3600, "miles": 20},
    {"name": "Truro, Cornwall", "lat": 50.2632, "lon": -5.0510, "miles": 30},
]

DEFAULTS: Dict[str, Any] = {
    "profile": {
        "a_levels": ["Economics", "Business", "Geography"],
        "max_ucas_points": 112,
        "levels": [5, 6, 7],
        "gcse": {"maths": None, "english": None},
        "min_fit": "possible",
        "exclude_if_degree_required": True,
        "exclude_internal_only": True,
    },
    "region": {"name": "South West England", "search_centres": DEFAULT_CENTRES},
    "sources": {
        "faa_api": {"include_nhs_and_civil_service": True, "max_detail_fetches": 150},
        "faa_website": {"enabled": "auto", "max_detail_fetches": 80},
        "nhs_jobs": {"enabled": True},
        "reed": {}, "adzuna": {}, "jooble": {},
        "pages": {"enabled": True, "file": "data/pages.yaml", "follow_default": 8},
        "watchlist": {"enabled": True, "file": "data/watchlist.yaml"},
    },
    "notify": {
        "buckets": ["match", "likely", "check"],
        "closing_reminder_days": 5,
        "desktop": True,
        "max_individual_push": 8,
        "ntfy_server": "https://ntfy.sh",
        "watch_alerts": True,
    },
    "linkcheck": {"enabled": True, "max_checks_per_scan": 80, "recheck_hours": 20},
    "output": {"dir": "output", "state_dir": "state"},
    "http": {"delay_seconds": 1.5, "timeout": 30},
    "schedule": {"full_every_hours": 6, "quick_sources": ["faa_api", "faa_website", "nhs_jobs"]},
}


def _merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _read_env_file(path: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def load(path: str = "config.yaml") -> Dict[str, Any]:
    p = Path(path)
    root = p.resolve().parent if p.exists() else Path.cwd()
    user = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    cfg = _merge(DEFAULTS, user or {})
    env_file = _read_env_file(root / ".env")
    secrets = {}
    for name in SECRET_NAMES:
        val = os.environ.get(name) or env_file.get(name) or ""
        if val:
            secrets[name] = val
    cfg["_secrets"] = secrets
    cfg["_root"] = str(root)
    return cfg
