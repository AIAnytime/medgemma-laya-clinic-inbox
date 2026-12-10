"""LangGraph flow for one inbox item.

    triage (Laya) ──► clinical? ──yes──► chart_review (MedGemma) ──► draft (MedGemma)
                           └──no (admin)──────────────────────────► draft (MedGemma)
    draft ──► verify (citations + Laya) ──► clinician_review (interrupt) ──► END

Nothing is sent to a patient. The graph ends with the clinician's decision recorded.
"""

from __future__ import annotations

import sqlite3
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import config
from .llm import chat_json
from .store import audit, chart_ids, chart_text, sha
from .triage import laya_engine

SYSTEM = (
    "You are a clinical documentation assistant inside a US primary care clinic. "
    "You help a licensed clinician work through their inbox. You never make final decisions. "
    "Use only facts in the provided message and chart. Every chart line has an id in square brackets, "
    "for example [L1] or [M2]; the inbox message itself is [MSG]. In `sources`, list only those ids. "
    "If something is not in the chart, say it is not documented. Be brief and specific."
)

SAFETY_REPLIES = {
    "possible suicidal ideation": (
        "Thank you for telling us. Your safety matters to us. If you are thinking about harming yourself "
        "or feel unsafe right now, please call or text 988 (Suicide & Crisis Lifeline) or call 911. "
        "A member of our care team will call you today."
    ),
    "possible allergic reaction": (
        "Thank you for letting us know. A member of our care team will call you today about this reaction. "
        "If you notice trouble breathing, swelling of your lips, tongue or throat, or feel faint, call 911 now."
    ),
    "emergency": (
        "Thank you for your message. Based on what you describe, please do not wait: call 911 or go to "
        "the nearest emergency department now. A member of our care team will also call you."
    ),
    "same_day": (
        "Thank you for your message. A member of our care team will call you today. "
        "If your symptoms get worse before then, call 911 or go to the nearest emergency department."
    ),
}


def _safety_reply(triage: dict[str, Any]) -> str:
    hits = triage["red_flag"]["rule_hits"]
    if "possible suicidal ideation" in hits:
        return SAFETY_REPLIES["possible suicidal ideation"]
    if triage["urgency"]["level"] >= 3:
        return SAFETY_REPLIES["emergency"]
    if "possible allergic reaction" in hits:
        return SAFETY_REPLIES["possible allergic reaction"]
    return SAFETY_REPLIES["same_day"]

CHART_REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "key_points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "sources": {"type": "array", "items": {"type": "string"}}},
                "required": ["text", "sources"],
            },
        },
        "concerns": {"type": "array", "items": {"type": "string"}},
        "missing_information": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["key_points", "concerns", "missing_information"],
}

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "reply_to_patient": {"type": "string"},
        "suggested_actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "sources": {"type": "array", "items": {"type": "string"}}},
                "required": ["text", "sources"],
            },
        },
        "rationale": {"type": "string"},
        "suggested_route": {"type": "string", "enum": ["physician", "nurse", "refill", "scheduling", "billing"]},
        "suggested_urgency": {"type": "integer", "minimum": 0, "maximum": 3},
    },
    "required": ["reply_to_patient", "suggested_actions", "rationale", "suggested_route", "suggested_urgency"],
}


def _with_sources(schema: dict[str, Any], ids: list[str]) -> dict[str, Any]:
    """Copy of `schema` whose every `sources` array may only hold real chart ids (or MSG)."""
    import copy

    out = copy.deepcopy(schema)

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "sources" in node.get("properties", {}):
                node["properties"]["sources"] = {"type": "array", "items": {"type": "string", "enum": ids}}
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(out)
    return out


def _source_ids(patient: dict[str, Any]) -> list[str]:
    return ["MSG", *sorted(chart_ids(patient))]


class ItemState(TypedDict, total=False):
    message: dict[str, Any]
    patient: dict[str, Any]
    triage: dict[str, Any]
    chart_review: dict[str, Any]
    draft: dict[str, Any]
    verification: dict[str, Any]
    decision: dict[str, Any]
    provenance: list[dict[str, Any]]


def _msg_text(m: dict[str, Any]) -> str:
    return f"[MSG] Channel: {m['channel']}\nReceived: {m['received_at']}\nSubject: {m['subject']}\n\n{m['body']}"


def triage_node(state: ItemState) -> ItemState:
    t = state.get("triage") or laya_engine.triage(state["message"]["subject"], state["message"]["body"])
    return {
        "triage": t,
        "provenance": state.get("provenance", [])
        + [{"step": "triage", "engine": "Laya", "model": t["model"], "ms": t["latency_ms"]}],
    }


def is_clinical(state: ItemState) -> str:
    t = state["triage"]
    if not t["red_flag"]["flag"] and t["route"]["choice"] in ("scheduling", "billing"):
        return "admin"
    return "clinical"


def chart_review_node(state: ItemState) -> ItemState:
    p, m = state["patient"], state["message"]
    data, meta = chat_json(
        SYSTEM,
        f"INBOX MESSAGE\n{_msg_text(m)}\n\nCHART\n{chart_text(p)}\n\n"
        "Task: list the chart facts that matter for handling this message (key_points, each with its source ids), "
        "clinical concerns a physician should weigh, and information that is missing from the chart. "
        "Return JSON only.",
        _with_sources(CHART_REVIEW_SCHEMA, _source_ids(p)),
    )
    audit.write("system", "chart_review", m["id"], model=meta["model"], seconds=meta["seconds"])
    return {
        "chart_review": data,
        "provenance": state["provenance"] + [{"step": "chart_review", "engine": "MedGemma", **meta}],
    }


def draft_node(state: ItemState) -> ItemState:
    p, m, t = state["patient"], state["message"], state["triage"]
    review = state.get("chart_review")
    context = f"CHART\n{chart_text(p)}\n\n" if review else ""
    findings = f"CHART REVIEW\n{review}\n\n" if review else ""
    data, meta = chat_json(
        SYSTEM,
        f"INBOX MESSAGE\n{_msg_text(m)}\n\n{context}{findings}"
        f"TRIAGE: urgency={t['urgency']['label']}, route={t['route']['choice']}, red_flag={t['red_flag']['flag']}\n\n"
        "Task: (1) draft a short, plain-language reply to the patient at a 6th-grade reading level, signed "
        "on its own line as 'Your care team'. Do not change or start medications in the reply; say the clinician will review. "
        "(2) suggested_actions for the clinician, each with chart source ids (empty list if none). "
        "(3) a one-sentence rationale. (4) your own suggested_route (physician, nurse, refill, scheduling, billing) "
        "and suggested_urgency (0 routine within 2 weeks, 1 within 2-3 days, 2 same day, 3 emergency now). "
        "Return JSON only.",
        _with_sources(DRAFT_SCHEMA, _source_ids(p)),
    )
    if t["red_flag"]["flag"]:
        data["model_reply"] = data["reply_to_patient"]
        data["reply_to_patient"] = _safety_reply(t)
        data["reply_source"] = "safety template"
    else:
        data["reply_source"] = "MedGemma draft"
    audit.write("system", "draft_created", m["id"], model=meta["model"], reply_sha=sha(data["reply_to_patient"]))
    return {"draft": data, "provenance": state["provenance"] + [{"step": "draft", "engine": "MedGemma", **meta}]}


def verify_node(state: ItemState) -> ItemState:
    known = set(_source_ids(state["patient"]))
    cited: list[str] = []
    for section in (state.get("chart_review", {}).get("key_points", []), state["draft"]["suggested_actions"]):
        for item in section:
            cited += [s.strip("[] ") for s in item.get("sources", [])]
    unknown = sorted({c for c in cited if c and c not in known})

    draft = state["draft"]
    model_reply = draft["reply_to_patient"] if draft["reply_source"] != "safety template" else ""
    claims = model_reply + "\n" + "\n".join(a["text"] for a in draft["suggested_actions"])
    g = laya_engine.check_grounding(claims, _msg_text(state["message"]) + "\n\n" + chart_text(state["patient"]))

    issues = []
    if unknown:
        issues.append(f"cites ids not in chart: {', '.join(unknown)}")
    # Laya's zero-shot grounding scores proved noisy on this data, so they are shown, not enforced.
    t = state["triage"]
    disagree = []
    if draft.get("suggested_route") and draft["suggested_route"] != t["route"]["choice"]:
        disagree.append(f"route: Laya {t['route']['choice']}, MedGemma {draft['suggested_route']}")
    if isinstance(draft.get("suggested_urgency"), int) and abs(draft["suggested_urgency"] - t["urgency"]["level"]) >= 1:
        disagree.append(f"urgency: Laya {t['urgency']['level']}, MedGemma {draft['suggested_urgency']}")
    issues += [f"models disagree on {d}" for d in disagree]
    return {
        "verification": {"unknown_citations": unknown, "laya": g, "issues": issues, "passed": not issues},
        "provenance": state["provenance"] + [{"step": "verify", "engine": "rules + Laya"}],
    }


def clinician_review_node(state: ItemState) -> ItemState:
    decision = interrupt({"awaiting": "clinician_review", "message_id": state["message"]["id"]})
    audit.write(
        decision["clinician"],
        f"decision_{decision['action']}",
        state["message"]["id"],
        final_reply_sha=sha(decision.get("final_reply") or ""),
        edited=decision.get("edited", False),
        route=decision.get("route"),
    )
    return {"decision": decision}


def build_graph():
    g = StateGraph(ItemState)
    g.add_node("triage", triage_node)
    g.add_node("chart_review", chart_review_node)
    g.add_node("draft", draft_node)
    g.add_node("verify", verify_node)
    g.add_node("clinician_review", clinician_review_node)
    g.add_edge(START, "triage")
    g.add_conditional_edges("triage", is_clinical, {"clinical": "chart_review", "admin": "draft"})
    g.add_edge("chart_review", "draft")
    g.add_edge("draft", "verify")
    g.add_edge("verify", "clinician_review")
    g.add_edge("clinician_review", END)
    saver = SqliteSaver(sqlite3.connect(config.CHECKPOINT_DB, check_same_thread=False))
    return g.compile(checkpointer=saver)


graph = build_graph()
