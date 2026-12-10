"""Runtime settings. Everything points at local services; nothing here talks to the internet."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
VAR_DIR = Path(os.getenv("TRIAGE_VAR_DIR", ROOT.parents[1] / "var"))
VAR_DIR.mkdir(parents=True, exist_ok=True)

# Any OpenAI-compatible server: Ollama locally, vLLM / llama.cpp server on a hospital GPU later.
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "ollama")  # Ollama ignores it; vLLM can enforce one.
LLM_MODEL = os.getenv("LLM_MODEL", "medgemma2:e4b")
LLM_TIMEOUT_S = float(os.getenv("LLM_TIMEOUT_S", "180"))
# MedGemma 2 thinks by default; on a laptop that burns the token budget before the answer.
# Set to "low"/"medium"/"high" on a GPU server to turn reasoning back on.
LLM_REASONING_EFFORT = os.getenv("LLM_REASONING_EFFORT", "none")

# Triage decision model. Default: the medical fine-tune of Laya (Snapcall format), which routed
# 9/10 inbox messages correctly vs 6/10 for base Laya (see eval/compare.py). For base Laya:
#   LAYA_BACKEND=laya LAYA_MODEL=convaiinnovations/laya
LAYA_MODEL = os.getenv("LAYA_MODEL", "ai-anytime/laya-medical-decision-model")
LAYA_BACKEND = os.getenv("LAYA_BACKEND", "snapcall")  # "snapcall" or "laya"
LAYA_DEVICE = os.getenv("LAYA_DEVICE") or None  # auto: cuda > mps > cpu

CHECKPOINT_DB = VAR_DIR / "graph_checkpoints.sqlite"
AUDIT_DB = VAR_DIR / "audit.sqlite"

# Bind to loopback only. Exposing this beyond the workstation needs TLS + real auth first.
HOST = os.getenv("TRIAGE_HOST", "127.0.0.1")
PORT = int(os.getenv("TRIAGE_PORT", "8020"))
