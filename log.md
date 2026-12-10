I looked into the new model, Laya and the US rules, and checked your Mac (M3, 16 GB RAM, Ollama and uv already installed, no models pulled yet). Here's what I think.

## What's new

**MedGemma 2** came out on Dec 3, 2026. It's built on Gemma 4 and has native medical tool calling.
- **Two sizes:** `medgemma2:26b` is a mixture-of-experts model with about 4B parameters active, and needs roughly 18–19 GB. `medgemma2:e4b` is about 7 GB, reads text and images, and handles 128K tokens of context.
- **On your Mac:** only E4B fits in 16 GB alongside Laya, the app and the OS. That's fine for building. The 26B is what you'd run on a hospital's GPU server later.
- **Serving:** Ollama exposes an OpenAI-compatible API at `localhost:11434/v1`. Moving to vLLM on RunPod or a hospital box later only means changing `base_url`, with no code changes. I won't touch RunPod.

**Laya** is a small model that makes a typed decision in one pass. It has three question types:
- `choice`: pick one label.
- `score`: pick an ordinal level, like urgency.
- `noul`: a yes/no answer returned as P(true).

It also returns `prediction_set`, `abstain` and `route: auto | review`. It runs locally on MPS or CPU.

**The catch with Laya:** an independent audit found its confidence scores are not calibrated out of the box. Median calibration error was 0.164, and 26% of answers with ≥0.9 confidence were wrong. The README itself says to gate on `route`, not on the confidence number. So we calibrate it on our own labeled examples (`agent.fit` / `agent.calibrate` works from about 35 rows) and treat its output as a router, never as the clinical decision.

## How they work together

- **Laya is the fast first pass.** It triages, flags red flags, decides who should look and when to escalate.
- **MedGemma is the slow reasoning step.** It reads the chart, writes drafts and cites evidence.
- **Laya checks MedGemma's output again.** For example, a `noul` question like "Is every claim in this draft supported by the chart?" If the answer is no, the case goes to the doctor flagged for review.
- **LangGraph** connects the steps with conditional edges and an `interrupt()` that waits for the doctor's sign-off. A local checkpointer keeps every step on record for auditing.

## Use case I'd build: clinician inbox and referral triage

Patient messages, referrals and lab results pile up in the EHR (electronic health record) inbox. It's one of the biggest sources of burnout for US doctors, and it maps almost exactly onto Laya:
- `score`: urgency, from routine to same-day to emergency.
- `choice`: where it goes (nurse, PCP, specialist, refill, billing).
- `noul`: red flags such as chest pain or suicidal ideation, plus "needs an appointment?"
- MedGemma then summarizes the relevant chart, drafts a reply or order suggestion with cited evidence, and the doctor approves, edits or rejects.

Other cases that would work later: pre-visit chart summaries, ICD-10/CPT coding suggestions, prior-authorization drafts, discharge summaries.

**I'd keep image reading (X-rays, skin photos) out of v1.** Under FDA rules, software that analyzes medical images counts as a medical device no matter how it's labeled.

## US requirements and what they mean for the design

1. **HIPAA:** software can't be certified "HIPAA compliant". Compliance belongs to the organization using it. What we can honestly build is "HIPAA-ready":
   - Fully on-prem, so patient data never leaves the machine and no outside AI vendor needs a business associate agreement (BAA).
   - Unique user logins, role-based access and automatic logoff.
   - Encryption at rest and in transit.
   - An append-only audit log of who saw or changed what.
   - The proposed Security Rule overhaul (mandatory MFA and encryption, 12-month log retention) has been pushed to July 2027, but we should design for it now.
2. **FDA clinical decision support guidance (Jan 2026):** the tool avoids being regulated as a device if it's clinician-facing and the doctor can independently check the basis for each recommendation. So the UI must show inputs, evidence and why each suggestion was made. That's a legal requirement, not decoration. No time-critical autonomous alerts, and every action needs a human approval step.
3. **ONC HTI-1 transparency:** show where each output came from (model, version, input data). It's cheap to add and buyers expect it.
4. **Data:** use Synthea synthetic patients in FHIR R4 format. No real patient data during development.

## Stack

- **Backend:** Python with uv, LangGraph, the `openai` SDK pointed at Ollama, `laya`, FastAPI, and SQLite for both the LangGraph checkpointer and the audit log.
- **Frontend:** Vite + React + TypeScript, served locally. Nothing goes to Vercel or any cloud, since the point is that it runs offline.
- **Fully offline:** Laya and MedGemma checkpoints get downloaded once, then everything runs with the network off.

## UI

Light grey background, one blue for primary actions, Inter with a system-ui fallback.
- **Left:** the inbox as a worklist, sorted by urgency.
- **Center:** the message plus the relevant chart context.
- **Right:** the suggested route, urgency, red flags with their prediction set or "review" tag, and the draft with citations.
- **Bottom:** Approve / Edit / Reject.

No chat bubbles, no sparkles, no gradients. It should feel like a calm EHR tool.

## Pushback

- **Keep "multi-agent" small.** About four nodes (triage, chart summarizer, drafter, verifier) is the useful version. Ten agents talking to each other is mostly the AI slop you said you didn't want.
- **Laya is very new.** Most of what's written about it is self-published preprints, so we lean on its `abstain` and `review` routing and calibrate it ourselves.
- **E4B is a small model.** It's good for drafts and summaries but shouldn't be trusted for diagnosis. The design already assumes that.

Two decisions for you:
- Inbox triage as the v1 use case, or a different one?
- Pull `medgemma2:e4b` (about 7 GB) and install Laya so I can start building?

Sources:
- [MedGemma 2 model card](https://developers.google.com/health-ai-developer-foundations/medgemma/model-card)
- [Google Research: Introducing MedGemma 2](https://research.google/blog/introducing-medgemma-2-our-most-capable-open-model-for-health-ai-developers/)
- [The Decoder on MedGemma 2](https://the-decoder.com/google-releases-medgemma-2-as-an-open-healthcare-ai-that-runs-offline-on-phones-and-local-computers/)
- [Ollama medgemma2:e4b](https://ollama.com/library/medgemma2:e4b-gguf-bf16)
- [Ollama medgemma2:26b](https://ollama.com/library/medgemma2:26b-gguf-bf16)
- [Unsloth MedGemma 2 docs](https://unsloth.ai/docs/models/medgemma-2)
- [MedGemma 2 on Ollama](https://computingforgeeks.com/medgemma-2-ollama/)
- [Laya GitHub](https://github.com/NandhaKishorM/laya)
- [Laya README](https://github.com/NandhaKishorM/laya/blob/main/README.md)
- [Confident, Not Calibrated (arXiv)](https://arxiv.org/html/2612.00235)
- [Fast Models, Slow Evidence (arXiv)](https://arxiv.org/pdf/2610.02267)
- [Recalibrating Laya (arXiv)](https://arxiv.org/pdf/2611.16499)
- [Covington: FDA CDS guidance 2026](https://www.cov.com/en/news-and-insights/insights/2026/01/5-key-takeaways-from-fdas-revised-clinical-decision-support-cds-software-guidance)
- [Orrick: FDA eases CDS oversight](https://www.orrick.com/en/insights/2026/01/FDA-Eases-Oversight-for-AI-Enabled-Clinical-Decision-Support-Software-and-Wearables)
- [Fierce Healthcare: HIPAA Security Rule delayed to July 2027](https://www.fiercehealthcare.com/health-tech/feds-push-back-hipaa-security-rule-overhaul-july-2027)
- [CBIZ: HIPAA Security Rule changes](https://cbiz.com/insights/article/5-hipaa-security-rule-changes-in-2026-and-how-to-prepare)
- [Medcurity: HIPAA Security Rule update](https://www.medcurity.com/hipaa-security-rule-2026-update/)

---

I've built the app and Laya triage works fully offline, but none of the MedGemma steps have been tested. The model download is only about 2.9 of roughly 7 GB done because the connection is slow. When it finishes, the app starts writing drafts on its own and I'll test that part.

**What's running now**

Open http://127.0.0.1:8020 and sign in. Ports 8000 and 8010 were already used by other apps on your Mac, so I moved this one to 8020.

- **Inbox list:** 10 synthetic patient messages: chest pain, a suicidal-ideation message, a potassium 5.9 lab result, a vomiting diabetic on Jardiance, a refill, a billing question and others. They're sorted by red flag, then urgency, then time received.
- **Triage:** Laya handles each message in about 0.3 s on your Mac's GPU, with no internet calls (Hugging Face downloads are switched off at runtime).
- **Middle column:** the message, a patient banner showing allergies, and the chart. Every chart line has an ID such as `L1` or `M2`.
- **Right column:**
  - Triage: urgency, route and red flag, with the reasons.
  - MedGemma's chart review, with source chips that highlight the matching chart line.
  - Suggested actions and checks.
  - An editable reply with Approve and Reject buttons.
- **Audit log tab:** append-only, with each entry hash-linked to the one before so tampering shows. It records who, what and when by message ID, and stores no patient text.

**How the LangGraph flow works**

1. Laya triages the message, with keyword safety rules running alongside it.
2. Clinical messages go to a MedGemma chart review. Scheduling and billing messages skip it.
3. MedGemma writes the draft reply.
4. A verify step checks the draft: every cited chart ID must exist, Laya judges whether the draft is grounded in the chart, and any disagreement between Laya and MedGemma on route or urgency is flagged.
5. The graph pauses until a clinician decides. Progress is saved to SQLite, so a restart doesn't re-run MedGemma.

**What testing showed so far**

- **Laya's zero-shot triage is weak on its own.** It gave the suicidal-ideation message 12% red-flag probability, the potassium 5.9 result 0%, and rated the likely heart attack "same day" rather than emergency. The keyword rule layer caught all three, and the UI labels Laya's probabilities as uncalibrated. Before this is used for anything real, Laya needs calibrating on labelled examples.
- **Red flags use a fixed reply.** For red-flag messages, the patient reply is a standard template ("call 911 / 988") instead of MedGemma's text.

**Files**

- Backend: `backend/src/inbox_triage/` (`triage.py`, `graph.py`, `llm.py`, `store.py`, `main.py`)
- UI: `frontend/src/`
- Start everything: `./run.sh`
- `README.md` has the run steps, the steps to switch to a hospital GPU server, and the list of HIPAA gaps still open: real sign-in with MFA, encryption at rest, TLS, and access roles.

I ran `git init` at the project root but haven't committed anything.

---

## Fine-tuned decision model + comparison (ai-anytime/laya-medical-decision-model)

- Specialty task (496 held-out notes, 40 classes): base Laya 32.1% acc / ECE 0.373; fine-tune 64.3% / ECE 0.052 (model card: 64.31% / 0.048, reproduced). On a 50-note subset: MedGemma 2 E4B 40% at 3.1 s/note, fine-tune 70% at 0.7 s.
- Inbox (10 synthetic messages, my reference labels): route accuracy — base Laya 6/10, fine-tune 9/10, MedGemma 9/10. The fine-tune gets the diabetic-on-Jardiance and warfarin+ibuprofen messages right (base Laya didn't), at ~0.3 s vs 10–37 s for MedGemma.
- Red flags: every model alone caught 1/4; with the keyword rules, 4/4. The vomiting diabetic (possible DKA) was rated no higher than "same day" by any engine.
- App now uses the fine-tune for triage by default (`LAYA_BACKEND=laya LAYA_MODEL=convaiinnovations/laya` switches back).
- New Evaluation tab in the app; script at backend/eval/compare.py; README has a Model comparison section; video_script.md has a new 10:00 comparison segment.

---

## Live demo message
- "+ New message" in the inbox header opens "Simulate incoming message" (3 presets: hives on amoxicillin with a penicillin allergy, sudden severe headache with hand weakness, ACE-inhibitor cough). The message is triaged in <1 s, jumps to the front of the queue, and the workflow band follows it live (~30 s end to end on the M3).
- Fixed: red-flag rules now skip negated phrases ("No trouble breathing" no longer fires).
- Fixed: the safety template follows urgency: "call 911" only for emergencies; same-day red flags get "we'll call you today"; allergic reactions get their own wording.
- In the hives demo, MedGemma cited the documented penicillin allergy [A1].
