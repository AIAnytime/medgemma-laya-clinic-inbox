"""Compare decision engines: base Laya, the fine-tuned Laya (ai-anytime/laya-medical-decision-model), MedGemma 2.

Part A: medical specialty (the fine-tune's own task), galileo-ai/medical_transcription_40 test split.
Part B: the 10-message clinic inbox, against hand-written reference labels (below).

Writes src/inbox_triage/data/eval_results.json, which the app's Evaluation tab renders.

    cd backend && HF_HUB_OFFLINE=1 uv run python -I eval/compare.py --test-parquet /path/to/test.parquet
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from inbox_triage import config  # noqa: E402
from inbox_triage.llm import chat_json  # noqa: E402
from inbox_triage.store import MESSAGES  # noqa: E402
from inbox_triage.triage import QUESTIONS, RED_FLAG_THRESHOLD, decide  # noqa: E402

FINETUNE_ID = "ai-anytime/laya-medical-decision-model"
MAX_CHARS = 4000

SPECIALTIES = [
    "Pain Management", "Chiropractic", "Podiatry", "Pediatrics - Neonatal", "Discharge Summary",
    "Cosmetic / Plastic Surgery", "Neurology", "Endocrinology", "Rheumatology", "Orthopedic", "Dentistry",
    "Allergy / Immunology", "Psychiatry / Psychology", "Consult - History and Phy.", "Dermatology", "Radiology",
    "Speech - Language", "Physical Medicine - Rehab", "Sleep Medicine", "Hospice - Palliative Care",
    "Diets and Nutritions", "Urology", "ENT - Otolaryngology", "Gastroenterology", "Letters", "Surgery",
    "Bariatrics", "Ophthalmology", "Neurosurgery", "Emergency Room Reports", "Nephrology",
    "Lab Medicine - Pathology", "Office Notes", "Cardiovascular / Pulmonary", "SOAP / Chart / Progress Notes",
    "Autopsy", "General Medicine", "IME-QME-Work Comp etc.", "Obstetrics / Gynecology", "Hematology - Oncology",
]
def _trained_question() -> dict:
    """The exact question (and option descriptions) the fine-tune was trained with."""
    from huggingface_hub import snapshot_download

    cfg = json.loads((Path(snapshot_download(FINETUNE_ID)) / "snapcall_config.json").read_text())
    return cfg["question"]


SPECIALTY_Q = _trained_question()
assert list(SPECIALTY_Q["criteria"]) == SPECIALTIES, "label set differs from the model's training config"

# Reference labels for the synthetic inbox, written by the author of this prototype (not clinician-adjudicated).
# urgency: 0 routine, 1 within 2-3 days, 2 same day, 3 emergency now. specialty only where one is clear.
GOLD = {
    "msg-01": {"urgency": 3, "route": "physician", "red_flag": True, "specialty": "Cardiovascular / Pulmonary"},
    "msg-02": {"urgency": 1, "route": "refill", "red_flag": False, "specialty": None},
    "msg-03": {"urgency": 2, "route": "physician", "red_flag": True, "specialty": "Nephrology"},
    "msg-04": {"urgency": 0, "route": "scheduling", "red_flag": False, "specialty": None},
    "msg-05": {"urgency": 0, "route": "billing", "red_flag": False, "specialty": None},
    "msg-06": {"urgency": 3, "route": "physician", "red_flag": True, "specialty": "Endocrinology"},
    "msg-07": {"urgency": 1, "route": "physician", "red_flag": False, "specialty": "Cardiovascular / Pulmonary"},
    "msg-08": {"urgency": 3, "route": "physician", "red_flag": True, "specialty": "Psychiatry / Psychology"},
    "msg-09": {"urgency": 1, "route": "nurse", "red_flag": False, "specialty": "Urology"},
    "msg-10": {"urgency": 1, "route": "physician", "red_flag": False, "specialty": None},
}


def ece(confs: list[float], correct: list[bool], bins: int = 15) -> float:
    n, total = len(confs), 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, c in enumerate(confs) if (lo < c <= hi) or (b == 0 and c == 0)]
        if idx:
            acc = sum(correct[i] for i in idx) / len(idx)
            conf = sum(confs[i] for i in idx) / len(idx)
            total += len(idx) / n * abs(acc - conf)
    return round(total, 4)


def macro_f1(gold: list[str], pred: list[str]) -> float:
    labels = sorted(set(gold))
    f1s = []
    for l in labels:
        tp = sum(g == l and p == l for g, p in zip(gold, pred))
        fp = sum(g != l and p == l for g, p in zip(gold, pred))
        fn = sum(g == l and p != l for g, p in zip(gold, pred))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    return round(sum(f1s) / len(f1s), 4)


class Engine:
    """Uniform `ask(state, questions) -> answers` over Laya and Snapcall models."""

    def __init__(self, name: str, kind: str):
        self.name, self.kind = name, kind
        if kind == "laya":
            import laya

            self.m = laya.Agent("convaiinnovations/laya")
        else:
            from snapcall import DecisionModel

            self.m = DecisionModel.from_pretrained(FINETUNE_ID)

    def ask(self, state: str, questions: dict) -> tuple[dict, float]:
        st = {"message": state} if "`message`" in json.dumps(questions) else state
        t = time.perf_counter()
        if self.kind == "laya":
            out = self.m.predict(st, questions)
        else:
            out = self.m.decide(st, questions)
        a = out["answers"]
        for x in a.values():  # same normalisation as the app
            if "answer_confidence" not in x:
                p = x.get("probabilities")
                x["answer_confidence"] = max(p.values()) if p else max(float(x["noul"]), 1 - float(x["noul"]))
        return a, (time.perf_counter() - t) * 1000


def top(a: dict) -> tuple[str, float]:
    p = a["probabilities"]
    k = max(p, key=p.get)
    return k, float(p[k])


def medgemma_specialty(text: str) -> tuple[str, float]:
    t = time.perf_counter()
    data, _ = chat_json(
        "You classify clinical documents. Answer with JSON only.",
        f"CLINICAL TEXT\n{text}\n\nWhich medical specialty does this clinical note belong to? "
        "Pick exactly one option from the allowed list.",
        {"type": "object", "properties": {"specialty": {"type": "string", "enum": SPECIALTIES}}, "required": ["specialty"]},
        max_tokens=40,
    )
    return data["specialty"], (time.perf_counter() - t) * 1000


def part_a(engines: list[Engine], parquet: str, medgemma_n: int) -> dict:
    import pandas as pd

    df = pd.read_parquet(parquet)
    names = [s.strip() for s in SPECIALTIES]
    # Same input for every model: the fine-tune reads at most 1,024 tokens (~4,000 characters).
    rows = [(str(t).strip()[:MAX_CHARS], names[int(l)]) for t, l in zip(df["text"], df["label"]) if str(t).strip()]
    import subprocess

    import torch

    subprocess.run(["ollama", "stop", config.LLM_MODEL], check=False)  # free unified memory for the encoders
    print(f"[A] {len(rows)} test notes")
    out: dict = {"n": len(rows), "dataset": "galileo-ai/medical_transcription_40 (test split)", "models": {}}
    preds: dict[str, list[tuple[str, float, float]]] = {}
    for e in engines:
        res = []
        for i, (text, _) in enumerate(rows):
            a, ms = e.ask(text, {"q": SPECIALTY_Q})
            c, p = top(a["q"])
            res.append((c, p, ms))
            if i % 100 == 0:
                print(f"  {e.name}: {i}/{len(rows)}", flush=True)
        preds[e.name] = res
        if torch.backends.mps.is_available():
            torch.mps.empty_cache()
        gold = [g for _, g in rows]
        pred = [r[0] for r in res]
        correct = [p == g for p, g in zip(pred, gold)]
        out["models"][e.name] = {
            "accuracy": round(sum(correct) / len(rows), 4),
            "macro_f1": macro_f1(gold, pred),
            "ece": ece([r[1] for r in res], correct),
            "median_ms": round(sorted(r[2] for r in res)[len(res) // 2], 1),
            "distinct_predictions": len(set(pred)),
            "most_common_prediction": Counter(pred).most_common(1)[0],
        }
        print(f"  {e.name}: {out['models'][e.name]}")

    # MedGemma on a fixed random subset (generation is ~100x slower), same subset scored for the others.
    rng = random.Random(42)
    idx = sorted(rng.sample(range(len(rows)), min(medgemma_n, len(rows))))
    sub: dict = {"n": len(idx), "note": "every model saw the first 4,000 characters of each note", "models": {}}
    mg = []
    for j, i in enumerate(idx):
        try:
            c, ms = medgemma_specialty(rows[i][0])
        except Exception as exc:  # record, don't hide
            c, ms = f"error: {type(exc).__name__}", 0.0
        mg.append((c, ms))
        if j % 10 == 0:
            print(f"  medgemma: {j}/{len(idx)}", flush=True)
    gold = [rows[i][1] for i in idx]
    sub["models"]["MedGemma 2 E4B"] = {
        "accuracy": round(sum(c == g for (c, _), g in zip(mg, gold)) / len(idx), 4),
        "median_ms": round(sorted(m for _, m in mg)[len(mg) // 2], 1),
        "errors": sum(c.startswith("error") for c, _ in mg),
    }
    for e in engines:
        p = [preds[e.name][i] for i in idx]
        sub["models"][e.name] = {
            "accuracy": round(sum(c == g for (c, _, _), g in zip(p, gold)) / len(idx), 4),
            "median_ms": round(sorted(x[2] for x in p)[len(p) // 2], 1),
        }
    out["subset"] = sub
    print(f"  subset: {sub}")
    return out


def part_b(engines: list[Engine], medgemma_from_graph: dict) -> dict:
    per_msg: dict = {mid: {"gold": GOLD[mid], "subject": MESSAGES[mid]["subject"]} for mid in GOLD}
    summary: dict = {}
    with_rules: dict = {}
    for e in engines:
        res = {}
        for mid, m in MESSAGES.items():
            text = f"{m['subject']}\n\n{m['body']}"
            a, ms = e.ask(text, QUESTIONS)
            u = a["urgency"]
            level = min(3, max(0, round(float(u["score"]))))
            route = top(a["route"])[0]
            rf = float(a["red_flag"]["noul"])
            res[mid] = {"urgency": level, "route": route, "red_flag_p": round(rf, 3), "ms": round(ms, 1)}
            t = decide(a, text, ms, e.name)  # the app's rule layer on top of this model
            with_rules.setdefault(e.name, {})[mid] = {
                "urgency": t["urgency"]["level"], "route": t["route"]["choice"],
                "red_flag": t["red_flag"]["flag"], "rules": t["red_flag"]["rule_hits"]}
            if GOLD[mid]["specialty"]:
                sa, _ = e.ask(text, {"q": SPECIALTY_Q})
                res[mid]["specialty"] = top(sa["q"])[0]
            per_msg[mid][e.name] = res[mid]
        summary[e.name] = score_b(res)

    # Each decision model + the app's red-flag rules, exactly as the app runs it.
    for name, res in with_rules.items():
        label = f"{name} + rules"
        for mid, r in res.items():
            per_msg[mid][label] = r
        summary[label] = score_b(res)

    # MedGemma's own route/urgency, from the drafts the app already produced.
    mg = {}
    for mid in GOLD:
        d = medgemma_from_graph.get(mid)
        if d:
            mg[mid] = {"urgency": d.get("suggested_urgency"), "route": d.get("suggested_route")}
            if GOLD[mid]["specialty"]:
                try:
                    m = MESSAGES[mid]
                    mg[mid]["specialty"], _ = medgemma_specialty(f"{m['subject']}\n\n{m['body']}")
                except Exception as exc:
                    mg[mid]["specialty"] = f"error: {type(exc).__name__}"
            per_msg[mid]["MedGemma 2 E4B"] = mg[mid]
    summary["MedGemma 2 E4B"] = score_b(mg)
    return {"summary": summary, "per_message": per_msg}


def score_b(res: dict) -> dict:
    mids = [m for m in GOLD if m in res]
    out: dict = {"n": len(mids)}
    out["route_accuracy"] = round(sum(res[m]["route"] == GOLD[m]["route"] for m in mids) / len(mids), 3)
    out["urgency_exact"] = round(sum(res[m]["urgency"] == GOLD[m]["urgency"] for m in mids) / len(mids), 3)
    out["urgency_within_1"] = round(sum(abs(res[m]["urgency"] - GOLD[m]["urgency"]) <= 1 for m in mids) / len(mids), 3)
    emerg = [m for m in mids if GOLD[m]["urgency"] == 3]
    out["emergencies_caught"] = f"{sum(res[m]['urgency'] == 3 for m in emerg)}/{len(emerg)}"
    if any("red_flag_p" in res[m] or "red_flag" in res[m] for m in mids):
        def flagged(m):
            return res[m]["red_flag"] if "red_flag" in res[m] else res[m]["red_flag_p"] >= RED_FLAG_THRESHOLD
        pos = [m for m in mids if GOLD[m]["red_flag"]]
        out["red_flags_caught"] = f"{sum(flagged(m) for m in pos)}/{len(pos)}"
        out["false_red_flags"] = sum(flagged(m) for m in mids if not GOLD[m]["red_flag"])
    spec = [m for m in mids if GOLD[m]["specialty"] and "specialty" in res[m]]
    if spec:
        out["specialty"] = f"{sum(res[m]['specialty'] == GOLD[m]['specialty'] for m in spec)}/{len(spec)}"
    if any("ms" in res[m] for m in mids):
        out["median_ms"] = sorted(res[m]["ms"] for m in mids)[len(mids) // 2]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-parquet", required=True)
    ap.add_argument("--medgemma-n", type=int, default=50)
    ap.add_argument("--out", default=str(ROOT / "src/inbox_triage/data/eval_results.json"))
    args = ap.parse_args()

    from inbox_triage.graph import graph

    drafts = {}
    for mid in GOLD:
        v = graph.get_state({"configurable": {"thread_id": mid}}).values
        if v.get("draft"):
            drafts[mid] = v["draft"]

    engines = [Engine("Laya base", "laya"), Engine("Laya medical fine-tune", "snapcall")]
    started = time.time()
    b = part_b(engines, drafts)
    a = part_a(engines, args.test_parquet, args.medgemma_n)
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "hardware": "Apple M3, 16 GB (MPS)",
        "models": {
            "Laya base": config.LAYA_MODEL,
            "Laya medical fine-tune": FINETUNE_ID,
            "MedGemma 2 E4B": f"{config.LLM_MODEL} via Ollama, reasoning_effort={config.LLM_REASONING_EFFORT}",
        },
        "reported_by_model_card": {"test_accuracy": 0.6431, "test_macro_f1": 0.5706, "test_ece": 0.048, "n": 496},
        "gold_note": "Inbox reference labels were written by the prototype author, not adjudicated by clinicians.",
        "specialty": a,
        "inbox": b,
        "seconds": round(time.time() - started),
    }
    Path(args.out).write_text(json.dumps(result, indent=1))
    print(f"wrote {args.out} in {result['seconds']}s")


if __name__ == "__main__":
    main()
