# Clinic Inbox: MedGemma 2 + Laya, on-device

A primary-care inbox assistant that runs entirely on one machine. Laya triages every message in about 0.3 s. MedGemma 2 reads the chart and drafts a reply. A clinician approves, edits or rejects every item. Nothing is ever sent to a patient.

Synthetic patients only. This is not a medical device and it is not production software.

## Run

```bash
ollama pull medgemma2:e4b        # once, about 7 GB
./run.sh                          # http://127.0.0.1:8020
```

The first run downloads the decision model, `ai-anytime/laya-medical-decision-model` (about 1.6 GB), from Hugging Face. After that, `run.sh` sets `HF_HUB_OFFLINE=1`, so the app makes no outbound calls.

For UI development: `cd frontend && npm run dev` (Vite on :5173, proxies `/api` to :8020).

## Flow (LangGraph)

```
triage (Laya + red-flag rules)
   ├─ clinical ─► chart_review (MedGemma) ─► draft (MedGemma)
   └─ admin ───────────────────────────────► draft (MedGemma)
draft ─► verify (citation check + Laya grounding + Laya/MedGemma agreement)
      ─► clinician_review (interrupt; waits for a human) ─► END
```

- **Triage:** the Laya medical fine-tune answers a `score` (urgency), a `choice` (route) and a `noul` (red flag). A keyword rule layer runs alongside, so a red flag only gets missed if both fail.
- **Red flags:** the patient reply is replaced by a fixed safety template (911 / 988). The model's own text is kept for reference.
- **Citations:** every chart fact the model cites carries a source id (`L1`, `M2`, …). The verify step rejects ids that aren't in the chart, and in the UI the id chips highlight the source line.
- **State:** checkpointed in `var/graph_checkpoints.sqlite`, so a restart doesn't re-run MedGemma.

## Swap the model server

Any OpenAI-compatible endpoint works, for example vLLM on a hospital GPU running `medgemma2:26b`:

```bash
LLM_BASE_URL=http://gpu-box:8000/v1 LLM_MODEL=google/medgemma-2-26b-a4b-it ./run.sh
```

## Compliance posture (HIPAA-ready, not "HIPAA compliant")

What this prototype already does:
- Binds to loopback only. No cloud calls at runtime, so no third-party business associate agreement (BAA) is needed for inference.
- Keeps an append-only, hash-chained audit log (`var/audit.sqlite`) of triage, views, drafts and decisions, by user and message id. It stores no patient text.
- Keeps a human in the loop on every item. The clinician sees inputs, evidence and model provenance, in line with FDA non-device CDS Criterion 4.

What it still needs before it can touch real patient data:
- SSO with MFA instead of the development sign-in.
- Encryption at rest (FileVault / SQLCipher) and TLS.
- RBAC and automatic logoff.
- EHR integration over FHIR R4.
- Calibrating Laya on labelled local data (`laya.Agent.fit` / `calibrate`).
- A formal risk analysis.

## Model comparison

Run with `cd backend && HF_HUB_OFFLINE=1 uv run python -I eval/compare.py --test-parquet <test.parquet>`. It writes `src/inbox_triage/data/eval_results.json`, which the **Evaluation** tab renders. Everything ran on an Apple M3 with 16 GB.

### 1. Medical specialty: the fine-tune's own task
`galileo-ai/medical_transcription_40` test split: 496 notes, 40 specialties. Every model saw the first 4,000 characters of each note.

| Model | Accuracy | Macro F1 | ECE ↓ | Median latency |
|---|---|---|---|---|
| Laya base (`convaiinnovations/laya`) | 32.1% | 0.19 | 0.373 | 266 ms |
| **Laya medical fine-tune** (`ai-anytime/laya-medical-decision-model`) | **64.3%** | **0.59** | **0.052** | 717 ms |

- The fine-tune's model card reports 64.31% accuracy and ECE 0.048. We reproduced the accuracy exactly, and ECE within 0.005.
- On a fixed 50-note random subset, MedGemma 2 E4B scored 40% at a median 3.1 s per note. The fine-tune scored 70% at 0.7 s, and base Laya 36%.

### 2. Clinic inbox triage: 10 synthetic messages, a task neither Laya model was trained on
The reference labels were written by the prototype author, not adjudicated by clinicians. With n = 10, read this as a sanity check, not a benchmark.

| Engine | Route | Urgency ±1 | Emergencies | Red flags | Latency |
|---|---|---|---|---|---|
| Laya base | 6/10 | 8/10 | 0/3 | 1/4 | ~0.3 s |
| Laya medical fine-tune | **9/10** | 9/10 | 0/3 | 1/4 | ~0.3 s |
| Laya base + rules | 7/10 | 10/10 | 2/3 | **4/4** | ~0.3 s |
| **Laya medical fine-tune + rules (app default)** | **9/10** | 10/10 | 2/3 | **4/4** | ~0.3 s |
| MedGemma 2 E4B | 9/10 | 10/10 | 2/3 | n/a | 10–37 s per step |

What this shows:
- **Fine-tuning on medical text transferred to routing.** Base Laya misrouted the vomiting diabetic on an SGLT2 inhibitor (to the nurse) and the warfarin + ibuprofen question (as a refill). The fine-tune routed both to the physician, which are the same two calls MedGemma made, at about 100× the speed.
- **No decision model is a safety net by itself.** Base and fine-tune each caught only 1 of 4 red flags. The fine-tune gave the suicidal-ideation message 9%, and the K⁺ 5.9 result 2%. The keyword rule layer catches all 4, which is why it stays.
- **Specialty transfers poorly to short patient messages** (2/6 for both Laya models, against 4/6 for MedGemma). The fine-tune learned transcription-note style, such as "SOAP / Chart / Progress Notes", not portal messages.
- **One emergency is missed by every engine:** the vomiting diabetic on empagliflozin. The reference label says emergency because of possible euglycemic DKA. No engine rated it above "same day".

## Known limits

- Neither Laya model's probabilities are calibrated for inbox triage. The fine-tune was calibrated on specialty classification only. Both missed the suicidal-ideation message and the K⁺ 5.9 result, and the rule layer caught them. Treat the numbers as rankings, not risks.
- The triage engine defaults to the medical fine-tune. For base Laya, use `LAYA_BACKEND=laya LAYA_MODEL=convaiinnovations/laya ./run.sh`.
- MedGemma 2 E4B is a small model. Use it for summaries and drafts, not diagnosis.
