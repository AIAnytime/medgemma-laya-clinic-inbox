"""System 2: MedGemma through any OpenAI-compatible endpoint (Ollama by default)."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from openai import OpenAI

from . import config

client = OpenAI(base_url=config.LLM_BASE_URL, api_key=config.LLM_API_KEY, timeout=config.LLM_TIMEOUT_S)


def _extract_json(text: str) -> dict[str, Any]:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.S)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"model returned no JSON object: {text[:200]!r}")
    return json.loads(text[start : end + 1])


def chat_json(system: str, user: str, schema: dict[str, Any], max_tokens: int = 900) -> tuple[dict[str, Any], dict[str, Any]]:
    """Ask for a JSON object matching `schema`. Returns (data, call metadata)."""
    t = time.time()
    resp = client.chat.completions.create(
        model=config.LLM_MODEL,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=0.2,
        max_tokens=max_tokens,
        reasoning_effort=config.LLM_REASONING_EFFORT,
        response_format={"type": "json_schema", "json_schema": {"name": "out", "schema": schema}},
    )
    content = resp.choices[0].message.content or ""
    if resp.choices[0].finish_reason == "length":
        raise ValueError(f"model hit max_tokens={max_tokens} before finishing its answer")
    meta = {
        "model": resp.model or config.LLM_MODEL,
        "reasoning_effort": config.LLM_REASONING_EFFORT,
        "endpoint": config.LLM_BASE_URL,
        "seconds": round(time.time() - t, 1),
        "output_tokens": getattr(resp.usage, "completion_tokens", None),
    }
    return _extract_json(content), meta


def health() -> dict[str, Any]:
    try:
        ids = [m.id for m in client.models.list().data]
        return {"ok": config.LLM_MODEL in ids or any(i.startswith(config.LLM_MODEL) for i in ids),
                "model": config.LLM_MODEL, "available": ids}
    except Exception as exc:
        return {"ok": False, "model": config.LLM_MODEL, "error": f"{type(exc).__name__}: {exc}"}
