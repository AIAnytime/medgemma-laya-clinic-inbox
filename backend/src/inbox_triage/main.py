"""Local API: inbox worklist, per-item pipeline state, clinician decisions, audit log."""

from __future__ import annotations

import threading
import traceback
from datetime import date
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel

from . import config, llm
from .graph import graph, is_clinical
from .store import MESSAGES, PATIENTS, add_message, audit
from .triage import laya_engine

app = FastAPI(title="Inbox Triage", docs_url=None, redoc_url=None)

_lock = threading.Lock()
_status: dict[str, dict[str, Any]] = {mid: {"state": "waiting", "step": None, "error": None} for mid in MESSAGES}
_triage: dict[str, dict[str, Any]] = {}
_queue: list[str] = []
_wake = threading.Event()
_boot = {"stage": "starting", "error": None}


def _cfg(mid: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": mid}}


def _set(mid: str, **kw: Any) -> None:
    with _lock:
        _status[mid].update(kw)


def _age(dob: str) -> int:
    b, t = date.fromisoformat(dob), date(2026, 12, 10)
    return t.year - b.year - ((t.month, t.day) < (b.month, b.day))


def _restore(mid: str) -> bool:
    """Pick up work a previous run already did, so a restart does not re-run MedGemma."""
    snap = graph.get_state(_cfg(mid))
    if not snap.values:
        return False
    if snap.values.get("triage"):
        _triage[mid] = snap.values["triage"]
    if snap.values.get("decision"):
        _set(mid, state="completed", step=None)
    elif snap.next == ("clinician_review",):
        _set(mid, state="awaiting_review", step=None)
    else:
        return False
    return True


def _run_item(mid: str) -> None:
    m = MESSAGES[mid]
    _set(mid, state="running", step="triage", error=None)
    inputs = {"message": m, "patient": PATIENTS[m["patient_id"]], "triage": _triage.get(mid), "provenance": []}
    try:
        nxt = {"triage": "chart_review", "chart_review": "draft", "draft": "verify", "verify": "clinician_review"}
        for update in graph.stream(inputs, _cfg(mid), stream_mode="updates"):
            for node, out in update.items():
                if node == "triage":
                    _set(mid, step="chart_review" if is_clinical(out) == "clinical" else "draft")
                elif node in nxt:
                    _set(mid, step=nxt[node])
        _set(mid, state="awaiting_review", step=None)
    except Exception as exc:
        traceback.print_exc()
        _set(mid, state="error", step=None, error=f"{type(exc).__name__}: {exc}")


def _worker() -> None:
    # 1. Load Laya, triage the whole inbox (fast), so the worklist is sorted before any LLM call.
    try:
        _boot["stage"] = "loading Laya"
        laya_engine.load()
        _boot["stage"] = "triaging inbox"
        for mid, m in MESSAGES.items():
            if _restore(mid):
                continue
            _triage[mid] = laya_engine.triage(m["subject"], m["body"])
            _set(mid, state="queued")
            audit.write("system", "triage", mid, **{k: _triage[mid][k] for k in ("needs_review",)},
                        urgency=_triage[mid]["urgency"]["level"], route=_triage[mid]["route"]["choice"])
        _boot["stage"] = "ready"
    except Exception as exc:
        traceback.print_exc()
        _boot.update(stage="error", error=f"{type(exc).__name__}: {exc}")
        return

    # 2. Run MedGemma steps, most urgent first. A clinician opening an item moves it to the front.
    with _lock:
        _queue.extend(sorted((mid for mid, s in _status.items() if s["state"] == "queued"), key=_sort_key))
    while True:
        if not llm.health()["ok"]:
            _boot["stage"] = f"Triage done. Drafts start when {config.LLM_MODEL} is available in Ollama"
            _wake.wait(10)
            _wake.clear()
            continue
        _boot["stage"] = "ready"
        with _lock:
            mid = _queue.pop(0) if _queue else None
        if mid is None:
            _wake.wait()
            _wake.clear()
            continue
        _run_item(mid)


def _sort_key(mid: str):
    t = _triage.get(mid)
    if not t:
        return (9, 0, MESSAGES[mid]["received_at"])
    return (-int(t["red_flag"]["flag"]), -t["urgency"]["level"], MESSAGES[mid]["received_at"])


@app.on_event("startup")
def _start() -> None:
    threading.Thread(target=_worker, daemon=True, name="triage-worker").start()


def _require_user(x_clinician: str | None) -> str:
    if not x_clinician:
        raise HTTPException(401, "sign in required")
    return x_clinician


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "boot": _boot,
        "laya": {"ready": laya_engine.ready, "model": config.LAYA_MODEL, "error": laya_engine.error,
                 "load_seconds": laya_engine.load_seconds},
        "llm": llm.health(),
        "audit_chain_ok": audit.verify(),
        "bind": f"{config.HOST}:{config.PORT}",
    }


@app.get("/api/inbox")
def inbox() -> dict[str, Any]:
    rows = []
    for mid in sorted(MESSAGES, key=_sort_key):
        m, t = MESSAGES[mid], _triage.get(mid)
        p = PATIENTS[m["patient_id"]]
        rows.append({
            "id": mid,
            "patient": {"name": p["name"], "age": _age(p["dob"]), "sex": p["sex"], "mrn": p["mrn"]},
            "channel": m["channel"],
            "subject": m["subject"],
            "snippet": m["body"][:140],
            "received_at": m["received_at"],
            "live": m.get("live", False),
            "status": _status[mid],
            "triage": t and {
                "urgency": t["urgency"]["level"], "urgency_label": t["urgency"]["label"],
                "route": t["route"]["choice"], "red_flag": t["red_flag"]["flag"], "needs_review": t["needs_review"],
            },
        })
    return {"boot": _boot, "items": rows}


@app.get("/api/items/{mid}")
def item(mid: str, opened: bool = False, x_clinician: str | None = Header(None)) -> dict[str, Any]:
    user = _require_user(x_clinician)
    if mid not in MESSAGES:
        raise HTTPException(404)
    m = MESSAGES[mid]
    p = PATIENTS[m["patient_id"]]
    values = graph.get_state(_cfg(mid)).values or {}
    if opened:
        audit.write(user, "viewed", mid)
    return {
        "message": m,
        "patient": p | {"age": _age(p["dob"])},
        "status": _status[mid],
        "triage": values.get("triage") or _triage.get(mid),
        "chart_review": values.get("chart_review"),
        "draft": values.get("draft"),
        "verification": values.get("verification"),
        "decision": values.get("decision"),
        "provenance": values.get("provenance", []),
    }


class NewMessage(BaseModel):
    patient_id: str
    subject: str
    body: str
    channel: str = "Patient portal"


@app.get("/api/patients")
def patients() -> list[dict[str, Any]]:
    return [{"id": p["id"], "name": p["name"], "age": _age(p["dob"]), "sex": p["sex"]} for p in PATIENTS.values()]


@app.post("/api/messages")
def new_message(n: NewMessage) -> dict[str, Any]:
    """Demo: a message arrives. Triage now (Laya, ~0.3 s), then MedGemma next in line."""
    if n.patient_id not in PATIENTS:
        raise HTTPException(404, "unknown patient")
    if not n.body.strip():
        raise HTTPException(422, "message body is empty")
    if not laya_engine.ready:
        raise HTTPException(503, "triage model is still loading")
    m = add_message(n.patient_id, n.subject.strip() or "(no subject)", n.body.strip(), n.channel)
    mid = m["id"]
    with _lock:
        _status[mid] = {"state": "running", "step": "triage", "error": None}
    _triage[mid] = laya_engine.triage(m["subject"], m["body"])
    audit.write("system", "message_received", mid, channel=m["channel"])
    audit.write("system", "triage", mid, needs_review=_triage[mid]["needs_review"],
                urgency=_triage[mid]["urgency"]["level"], route=_triage[mid]["route"]["choice"])
    _set(mid, state="queued", step=None)
    with _lock:
        _queue.insert(0, mid)
    _wake.set()
    return {"id": mid}


@app.post("/api/items/{mid}/prioritize")
def prioritize(mid: str) -> dict[str, bool]:
    with _lock:
        if mid in _queue:
            _queue.remove(mid)
            _queue.insert(0, mid)
    return {"ok": True}


@app.post("/api/items/{mid}/retry")
def retry(mid: str, x_clinician: str | None = Header(None)) -> dict[str, bool]:
    user = _require_user(x_clinician)
    if _status[mid]["state"] not in ("error", "awaiting_review"):
        raise HTTPException(409, "item is not in a state that can be re-run")
    graph.checkpointer.delete_thread(mid)
    audit.write(user, "rerun_requested", mid)
    _set(mid, state="queued", error=None)
    with _lock:
        _queue.insert(0, mid)
    _wake.set()
    return {"ok": True}


class Decision(BaseModel):
    action: Literal["approve", "edit", "reject"]
    final_reply: str | None = None
    route: str | None = None
    note: str | None = None


@app.post("/api/items/{mid}/decision")
def decide(mid: str, d: Decision, x_clinician: str | None = Header(None)) -> dict[str, Any]:
    user = _require_user(x_clinician)
    if _status.get(mid, {}).get("state") != "awaiting_review":
        raise HTTPException(409, "item is not awaiting review")
    values = graph.get_state(_cfg(mid)).values
    original = values["draft"]["reply_to_patient"]
    payload = d.model_dump() | {
        "clinician": user,
        "edited": d.action != "reject" and (d.final_reply or original).strip() != original.strip(),
    }
    if d.action == "reject":
        payload["final_reply"] = None
    else:
        payload["final_reply"] = d.final_reply or original
    graph.invoke(Command(resume=payload), _cfg(mid))
    _set(mid, state="completed")
    return {"ok": True}


@app.get("/api/eval")
def evaluation() -> dict[str, Any]:
    path = config.DATA_DIR / "eval_results.json"
    if not path.exists():
        raise HTTPException(404, "run backend/eval/compare.py first")
    import json

    return json.loads(path.read_text())


@app.get("/api/audit")
def audit_log() -> dict[str, Any]:
    return {"chain_ok": audit.verify(), "events": audit.recent()}


# Serve the built UI from the same local origin.
_dist = Path(__file__).resolve().parents[3] / "frontend" / "dist"
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        return FileResponse(_dist / "index.html")


def main() -> None:
    import uvicorn

    uvicorn.run("inbox_triage.main:app", host=config.HOST, port=config.PORT)
