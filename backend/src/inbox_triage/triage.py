"""System 1: fast typed decisions with Laya, plus a deterministic red-flag rule layer.

Laya's shipped probabilities are not calibrated (see log.md), so:
  * nothing here acts on its own - every item still goes to a clinician,
  * low-confidence answers are marked `needs_review`,
  * red flags use a low threshold OR a keyword rule, so a miss needs both to fail.
Thresholds should be refit on labelled local data before any real use.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any

from . import config

URGENCY_LEVELS = [
    "routine (within 2 weeks)",
    "soon (within 2-3 days)",
    "same day",
    "emergency (now)",
]

ROUTES = {
    "physician": "needs a physician decision: abnormal result, medication change, new or worsening symptoms",
    "nurse": "symptom question a triage nurse can handle with a protocol",
    "refill": "routine medication refill request",
    "scheduling": "book, move or cancel an appointment",
    "billing": "billing, statement or insurance question",
}

QUESTIONS: dict[str, dict[str, Any]] = {
    "urgency": {
        "type": "score",
        "instructions": "How urgently does the patient in `message` need clinical attention?",
        "criteria": URGENCY_LEVELS,
    },
    "route": {
        "type": "choice",
        "instructions": "Who in a primary care clinic should handle `message`?",
        "criteria": ROUTES,
    },
    "red_flag": {
        "type": "noul",
        "instructions": (
            "Does `message` describe a possible emergency, such as chest pain, stroke signs, "
            "trouble breathing, severe bleeding, suicidal thoughts, or a dangerous lab value?"
        ),
    },
    "needs_visit": {
        "type": "noul",
        "instructions": "Does the patient in `message` need to be seen or examined by a clinician?",
    },
}

# Conservative gates for an uncalibrated model.
RED_FLAG_THRESHOLD = 0.35
REVIEW_BELOW = {"urgency": 0.50, "route": 0.60}  # top-option probability

# Deterministic safety net. Wording -> reason shown to the clinician.
RED_FLAG_RULES: list[tuple[str, str]] = [
    (r"chest (pain|pressure|tightness)", "chest pain or pressure"),
    (r"(left )?arm and jaw|radiat\w* to (the )?(arm|jaw)", "radiating pain"),
    (r"short(ness)? of breath|can'?t breathe|trouble breathing", "breathing difficulty"),
    (r"better off without me|kill myself|end (it|my life)|suicid|don'?t see the point", "possible suicidal ideation"),
    (r"face droop|slurred speech|weakness on one side|stroke|(arm|hand|leg|face) (feels |is |went )?(weak|numb)", "stroke signs"),
    (r"worst headache|thunderclap|sudden (severe )?headache", "sudden severe headache"),
    (r"hives|swelling of (my )?(lips|tongue|throat)|throat (is )?closing", "possible allergic reaction"),
    (r"throwing up|vomit\w*|can'?t keep (anything|much) down", "vomiting / unable to keep fluids down"),
    (r"potassium\s*(6\.\d|[7-9]\.\d|5\.[5-9])", "critical potassium"),
    (r"faint\w*|syncop\w*|passed out", "syncope"),
]
NEGATION = re.compile(r"\b(no|not|never|denies|denied|without|don'?t have|do not have)\b[^.;!?]{0,25}$", re.I)


def _affirmed(pattern: str, text: str) -> bool:
    """True if the pattern matches somewhere that is not negated ("no trouble breathing")."""
    for m in re.finditer(pattern, text, re.I):
        if not NEGATION.search(text[max(0, m.start() - 40): m.start()]):
            return True
    return False


EMERGENCY_RULES = {"chest pain or pressure", "stroke signs", "possible suicidal ideation", "breathing difficulty",
                   "sudden severe headache"}


class LayaTriage:
    def __init__(self) -> None:
        self._agent = None
        self._lock = threading.Lock()
        self.error: str | None = None
        self.load_seconds: float | None = None

    @property
    def ready(self) -> bool:
        return self._agent is not None

    def load(self) -> None:
        t = time.time()
        try:
            if config.LAYA_BACKEND == "snapcall":
                from snapcall import DecisionModel

                self._agent = DecisionModel.from_pretrained(config.LAYA_MODEL, device=config.LAYA_DEVICE or "auto")
            else:
                import laya

                self._agent = laya.Agent(config.LAYA_MODEL, device=config.LAYA_DEVICE)
            self.load_seconds = round(time.time() - t, 1)
            self.error = None
        except Exception as exc:  # surfaced in /api/health, never swallowed silently
            self.error = f"{type(exc).__name__}: {exc}"
            raise

    def ask(self, state: dict[str, str], questions: dict[str, dict[str, Any]]) -> dict[str, Any]:
        if self._agent is None:
            raise RuntimeError(f"Laya is not loaded: {self.error or 'still loading'}")
        with self._lock:  # one forward pass at a time on a laptop GPU
            if config.LAYA_BACKEND == "snapcall":
                out = self._agent.decide(state, questions)
            else:
                out = self._agent.predict(state, questions)
        answers = out["answers"] if "answers" in out else out
        # Snapcall and Laya name the top-option probability differently; normalise to `answer_confidence`.
        for a in answers.values():
            if "answer_confidence" not in a:
                probs = a.get("probabilities")
                a["answer_confidence"] = (
                    max(probs.values()) if probs else max(float(a["noul"]), 1 - float(a["noul"]))
                )
        return answers

    def triage(self, subject: str, body: str) -> dict[str, Any]:
        text = f"{subject}\n\n{body}"
        t = time.time()
        a = self.ask({"message": text}, QUESTIONS)
        ms = round((time.time() - t) * 1000)
        return decide(a, text, ms)

    def check_grounding(self, draft: str, chart_text: str) -> dict[str, Any]:
        """Second opinion on MedGemma's draft: is it supported by the chart and the message?"""
        a = self.ask(
            {"draft": draft, "chart": chart_text},
            {
                "supported": {
                    "type": "noul",
                    "instructions": "Is every clinical fact stated in `draft` supported by `chart`?",
                },
                "unsafe_advice": {
                    "type": "noul",
                    "instructions": (
                        "Does `draft` tell the patient to start, stop or change a medication, "
                        "or to delay care, without a clinician having decided that?"
                    ),
                },
            },
        )
        return {
            "supported_probability": a["supported"]["noul"],
            "unsafe_advice_probability": a["unsafe_advice"]["noul"],
        }


def decide(a: dict[str, Any], text: str, ms: float, model: str | None = None) -> dict[str, Any]:
    """Decision-model answers + red-flag rules -> the triage record the app uses."""
    u = a["urgency"]
    level = min(len(URGENCY_LEVELS) - 1, max(0, round(float(u["score"]))))
    r = a["route"]
    rf = a["red_flag"]
    nv = a["needs_visit"]

    rule_hits = sorted({why for pat, why in RED_FLAG_RULES if _affirmed(pat, text)})
    model_flag = float(rf["noul"]) >= RED_FLAG_THRESHOLD
    red_flag = model_flag or bool(rule_hits)

    # A red flag never sits below "same day"; emergency-class rule hits force "emergency".
    if red_flag and level < 2:
        level = 2
    if EMERGENCY_RULES & set(rule_hits):
        level = 3

    low_conf = [
        name for name, ans in (("urgency", u), ("route", r))
        if float(ans["answer_confidence"]) < REVIEW_BELOW[name]
    ]
    route = r["choice"]
    if (red_flag and route in ("refill", "scheduling", "billing")) or level == 3:
        route = "physician"

    return {
        "urgency": {
            "level": level,
            "label": URGENCY_LEVELS[level],
            "expected_score": u["score"],
            "probabilities": {URGENCY_LEVELS[int(k)]: v for k, v in u["probabilities"].items()},
            "confidence": u["answer_confidence"],
        },
        "route": {
            "choice": route,
            "model_choice": r["choice"],
            "probabilities": r["probabilities"],
            "confidence": r["answer_confidence"],
        },
        "red_flag": {
            "flag": red_flag,
            "probability": rf["noul"],
            "model_flag": model_flag,
            "rule_hits": rule_hits,
        },
        "needs_visit": {"probability": nv["noul"]},
        "needs_review": bool(low_conf) or red_flag,
        "review_reasons": (
            [f"low confidence on {n}" for n in low_conf]
            + (["red flag"] if red_flag else [])
        ),
        "latency_ms": ms,
        "model": model or config.LAYA_MODEL,
        "calibrated": config.LAYA_BACKEND == "snapcall",  # RLCD + temperature scaling, but on specialty data
    }


laya_engine = LayaTriage()
