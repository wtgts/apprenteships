"""SQLite database of everything seen, so you are only notified about new things."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from .models import Assessment, Opportunity

SCHEMA = """
CREATE TABLE IF NOT EXISTS opportunities (
    uid TEXT PRIMARY KEY,
    dedupe TEXT,
    source TEXT,
    title TEXT,
    employer TEXT,
    url TEXT,
    bucket TEXT,
    score INTEGER,
    closing_date TEXT,
    first_seen TEXT,
    last_seen TEXT,
    notified_at TEXT,
    reminded_at TEXT,
    opp_json TEXT,
    assessment_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_dedupe ON opportunities(dedupe);
CREATE TABLE IF NOT EXISTS pages (
    url TEXT PRIMARY KEY,
    data TEXT
);
CREATE TABLE IF NOT EXISTS links (
    url TEXT PRIMARY KEY,
    data TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    started TEXT,
    finished TEXT,
    summary TEXT
);
"""


def now() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # ---- opportunities
    def has(self, uid: str) -> bool:
        return self.db.execute("SELECT 1 FROM opportunities WHERE uid=?", (uid,)).fetchone() is not None

    def get(self, uid: str) -> Optional[sqlite3.Row]:
        return self.db.execute("SELECT * FROM opportunities WHERE uid=?", (uid,)).fetchone()

    def previous(self, uid: str) -> Optional[Opportunity]:
        row = self.get(uid)
        return Opportunity.from_dict(json.loads(row["opp_json"])) if row else None

    def needs_fetch(self, uid: str) -> bool:
        """True if we have never stored this advert, or stored it without its details."""
        prev = self.previous(uid)
        return prev is None or prev.needs_details

    def dedupe_notified(self, dedupe: str) -> bool:
        row = self.db.execute("SELECT 1 FROM opportunities WHERE dedupe=? AND notified_at IS NOT NULL",
                              (dedupe,)).fetchone()
        return row is not None

    def upsert(self, opp: Opportunity, a: Assessment, dedupe: str) -> bool:
        """Save; return True if it was new."""
        ts = now()
        existing = self.get(opp.uid)
        payload = (dedupe, opp.source, opp.title, opp.employer, opp.url, a.bucket, a.score,
                   opp.closing_date, json.dumps(opp.to_dict(), default=str),
                   json.dumps(a.to_dict(), default=str))
        if existing:
            self.db.execute(
                "UPDATE opportunities SET dedupe=?, source=?, title=?, employer=?, url=?, bucket=?, score=?, "
                "closing_date=?, opp_json=?, assessment_json=?, last_seen=? WHERE uid=?",
                payload + (ts, opp.uid))
            return False
        self.db.execute(
            "INSERT INTO opportunities (dedupe, source, title, employer, url, bucket, score, closing_date, "
            "opp_json, assessment_json, uid, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            payload + (opp.uid, ts, ts))
        return True

    def mark_notified(self, uid: str) -> None:
        self.db.execute("UPDATE opportunities SET notified_at=? WHERE uid=?", (now(), uid))

    def mark_reminded(self, uid: str) -> None:
        self.db.execute("UPDATE opportunities SET reminded_at=? WHERE uid=?", (now(), uid))

    def all(self) -> Iterator[Tuple[Opportunity, Dict[str, Any], sqlite3.Row]]:
        for row in self.db.execute("SELECT * FROM opportunities ORDER BY score DESC"):
            yield Opportunity.from_dict(json.loads(row["opp_json"])), json.loads(row["assessment_json"]), row

    def count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0]

    def prune(self, days: int = 90) -> None:
        """Forget adverts not seen for `days` days so the database stays small."""
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()
        self.db.execute("DELETE FROM opportunities WHERE last_seen < ?", (cutoff,))
        recent = (datetime.now() - timedelta(days=min(days, 21))).isoformat()
        self.db.execute("DELETE FROM runs WHERE started < ?", (recent,))
        for url, data in [(r["url"], json.loads(r["data"])) for r in self.db.execute("SELECT * FROM links")]:
            if (data.get("checked") or "") < cutoff:
                self.db.execute("DELETE FROM links WHERE url=?", (url,))

    # ---- advert link checks (see linkcheck.py)
    def get_link(self, url: str) -> Optional[Dict[str, Any]]:
        row = self.db.execute("SELECT data FROM links WHERE url=?", (url,)).fetchone()
        return json.loads(row["data"]) if row else None

    def set_link(self, url: str, data: Dict[str, Any]) -> None:
        self.db.execute("INSERT OR REPLACE INTO links (url, data) VALUES (?, ?)", (url, json.dumps(data)))

    # ---- watched pages
    def page_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM pages").fetchone()[0]

    def get_page(self, url: str) -> Optional[Dict[str, Any]]:
        row = self.db.execute("SELECT data FROM pages WHERE url=?", (url,)).fetchone()
        return json.loads(row["data"]) if row else None

    def update_page(self, url: str, **fields: Any) -> None:
        data = self.get_page(url) or {"first_checked": now()}
        if "status" in fields and fields["status"] != data.get("status"):
            data["status_changed"] = now()
        data.update(fields)
        data["last_checked"] = now()
        self.db.execute("INSERT OR REPLACE INTO pages (url, data) VALUES (?, ?)", (url, json.dumps(data)))

    def pages(self) -> List[Tuple[str, Dict[str, Any]]]:
        return [(r["url"], json.loads(r["data"])) for r in self.db.execute("SELECT * FROM pages")]

    # ---- runs
    def log_run(self, started: str, summary: Dict[str, Any]) -> None:
        self.db.execute("INSERT INTO runs VALUES (?,?,?)", (started, now(), json.dumps(summary)))

    def last_runs(self, n: int = 10) -> List[Dict[str, Any]]:
        rows = self.db.execute("SELECT * FROM runs ORDER BY started DESC LIMIT ?", (n,)).fetchall()
        return [dict(started=r["started"], finished=r["finished"], **json.loads(r["summary"])) for r in rows]

    def commit(self) -> None:
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()
