"""Synthetic inbox + charts, and a tamper-evident audit log."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any

from . import config


def _load(name: str) -> list[dict[str, Any]]:
    return json.loads((config.DATA_DIR / name).read_text())


PATIENTS = {p["id"]: p for p in _load("patients.json")}
MESSAGES = {m["id"]: m for m in _load("messages.json")}

# Messages added live during a demo ("Simulate incoming message"). Kept across restarts.
LIVE_FILE = config.VAR_DIR / "live_messages.json"
if LIVE_FILE.exists():
    MESSAGES.update({m["id"]: m for m in json.loads(LIVE_FILE.read_text())})
_live_lock = threading.Lock()


def add_message(patient_id: str, subject: str, body: str, channel: str) -> dict[str, Any]:
    with _live_lock:
        live = json.loads(LIVE_FILE.read_text()) if LIVE_FILE.exists() else []
        m = {
            "id": f"live-{len(live) + 1:02d}",
            "patient_id": patient_id,
            "channel": channel,
            "received_at": datetime.now().isoformat(timespec="seconds"),
            "subject": subject,
            "body": body,
            "live": True,
        }
        live.append(m)
        LIVE_FILE.write_text(json.dumps(live, indent=1))
        MESSAGES[m["id"]] = m
        return m


def chart_ids(patient: dict[str, Any]) -> set[str]:
    return {item["id"] for key in ("problems", "meds", "allergies", "labs", "notes") for item in patient[key]}


def chart_text(patient: dict[str, Any]) -> str:
    """Chart as plain text with stable source ids the model must cite."""
    lines = [f"Patient: {patient['sex']}, born {patient['dob']}, PCP {patient['pcp']}"]
    lines.append("Problems:")
    lines += [f"  [{p['id']}] {p['text']}" for p in patient["problems"]] or ["  none"]
    lines.append("Medications:")
    lines += [f"  [{m['id']}] {m['text']}" for m in patient["meds"]] or ["  none"]
    lines.append("Allergies:")
    lines += [f"  [{a['id']}] {a['text']}" for a in patient["allergies"]]
    lines.append("Labs:")
    lines += [
        f"  [{l['id']}] {l['date']} {l['name']} {l['value']} {l['unit']} {l['flag']}".rstrip()
        for l in patient["labs"]
    ] or ["  none on file"]
    lines.append("Notes:")
    lines += [f"  [{n['id']}] {n['date']}: {n['text']}" for n in patient["notes"]]
    return "\n".join(lines)


class AuditLog:
    """Append-only, hash-chained. Stores ids and hashes, never message or chart text."""

    def __init__(self, path=config.AUDIT_DB) -> None:
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS audit (
                 seq INTEGER PRIMARY KEY AUTOINCREMENT,
                 at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
                 message_id TEXT, detail TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL)"""
        )
        self._db.execute(
            "CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit "
            "BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END"
        )
        self._db.execute(
            "CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit "
            "BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END"
        )
        self._db.commit()

    def write(self, actor: str, action: str, message_id: str | None = None, **detail: Any) -> None:
        with self._lock:
            row = self._db.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            prev = row[0] if row else "genesis"
            at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            body = json.dumps(detail, sort_keys=True, default=str)
            digest = hashlib.sha256(f"{prev}|{at}|{actor}|{action}|{message_id}|{body}".encode()).hexdigest()
            self._db.execute(
                "INSERT INTO audit (at, actor, action, message_id, detail, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
                (at, actor, action, message_id, body, prev, digest),
            )
            self._db.commit()

    def recent(self, limit: int = 200) -> list[dict[str, Any]]:
        cur = self._db.execute(
            "SELECT seq, at, actor, action, message_id, detail, hash FROM audit ORDER BY seq DESC LIMIT ?", (limit,)
        )
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) | {"detail": json.loads(r[5])} for r in cur.fetchall()]

    def verify(self) -> bool:
        prev = "genesis"
        for at, actor, action, mid, body, p, h in self._db.execute(
            "SELECT at, actor, action, message_id, detail, prev_hash, hash FROM audit ORDER BY seq"
        ):
            expect = hashlib.sha256(f"{prev}|{at}|{actor}|{action}|{mid}|{body}".encode()).hexdigest()
            if p != prev or h != expect:
                return False
            prev = h
        return True


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


audit = AuditLog()
