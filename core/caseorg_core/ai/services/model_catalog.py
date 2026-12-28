"""Model presets and reasoning-effort support for managed CLI agents and AI provider profiles."""

from __future__ import annotations

import re
from typing import Any

LOCAL_QWEN_MODEL = "qwen3.5:4b-q4_K_M"
RETIRED_LOCAL_MODELS = frozenset({"llama3.2", "llama3.2:3b", "lfm3", "lfm3:1.7b"})

REASONING_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")
VALID_REASONING_EFFORTS = frozenset(REASONING_EFFORTS)

# Curated defaults shown in the UI picker; users can always enter any custom model ID.
AGENT_MODEL_CATALOG: dict[str, dict[str, Any]] = {
    "codex": {
        "models": [
            "gpt-5.3-codex",
            "gpt-5.4",
            "gpt-5.2-codex",
            "gpt-5.1-codex-mini",
            "o3",
            "o4-mini",
        ],
        "supports_reasoning": True,
        "reasoning_efforts": ["low", "medium", "high", "xhigh"],
        "supports_fast": True,
        "fast_models": [],
        "fast_label": "Codex fast service tier",
    },
    "claude": {
        "models": [
            "claude-opus-5-5",
            "claude-sonnet-5-5",
            "claude-haiku-5-5",
            "opus",
            "sonnet",
            "haiku",
        ],
        "supports_reasoning": True,
        "reasoning_efforts": ["low", "medium", "high", "max"],
        "supports_fast": True,
        "fast_models": ["claude-opus-5-5", "claude-opus-4-6", "opus"],
        "fast_label": "Claude fast mode (Opus)",
    },
    "gemini": {
        "models": [
            "gemini-helium",
            "gemini-3.8-flash",
            "gemini-3.1-pro-preview",
            "gemini-3.5-flash-lite",
        ],
        "supports_reasoning": False,
        "reasoning_efforts": [],
        "supports_fast": False,
        "fast_models": [],
        "fast_label": "",
    },
}

PROVIDER_MODEL_CATALOG: dict[str, dict[str, Any]] = {
    "openai": {
        "models": [
            "gpt-5.4",
            "gpt-5.3-codex",
            "gpt-4.1",
            "gpt-4.1-mini",
            "o3",
            "o4-mini",
        ],
        "supports_reasoning": True,
        "reasoning_efforts": ["low", "medium", "high"],
        "supports_fast": True,
        "fast_models": [],
        "fast_label": "Priority / fast service tier",
    },
    "anthropic": {
        "models": [
            "claude-opus-5-5",
            "claude-sonnet-5-5",
            "claude-haiku-5-5",
        ],
        "supports_reasoning": True,
        "reasoning_efforts": ["low", "medium", "high", "xhigh", "max"],
        "supports_fast": True,
        "fast_models": ["claude-opus-5-5"],
        "fast_label": "Claude fast mode (Opus 5.5, twice the price)",
    },
    "gemini": {  # https://aistudio.google.com/docs/models, read 2026-12-23
        "models": [
            "gemini-helium",
            "gemini-4-neon",
            "gemini-4-carbon",
            "gemini-3.8-flash",
            "gemini-3.5-flash-lite",
        ],
        "supports_reasoning": True,
        "reasoning_efforts": ["low", "medium", "high", "xhigh"],
        "supports_fast": False,
        "fast_models": [],
        "fast_label": "",
    },
    "openai_compatible": {
        "models": [],
        "supports_reasoning": True,
        "reasoning_efforts": ["low", "medium", "high"],
        "supports_fast": False,
        "fast_models": [],
        "fast_label": "",
    },
    "local_ollama": {
        "models": [LOCAL_QWEN_MODEL],
        "supports_reasoning": True,
        "reasoning_efforts": ["low", "medium", "high"],
        "supports_fast": False,
        "fast_models": [],
        "fast_label": "",
    },
    "hermes_local": {
        "models": [],
        "supports_reasoning": False,
        "reasoning_efforts": [],
        "supports_fast": False,
        "fast_models": [],
        "fast_label": "",
    },
}


def current_model_id(kind: str, model_id: str) -> str:
    if kind == "local_ollama" and model_id in RETIRED_LOCAL_MODELS:
        return LOCAL_QWEN_MODEL
    return model_id


def supports_fast_mode(kind_or_agent: str, model_id: str | None = None) -> bool:
    """Return True if the given CLI agent or provider kind (+ optional model) supports fast mode."""
    key = (kind_or_agent or "").strip().lower()
    entry = AGENT_MODEL_CATALOG.get(key) or PROVIDER_MODEL_CATALOG.get(key)
    if not entry or not entry.get("supports_fast"):
        return False
    fast_models = entry.get("fast_models") or []
    if not fast_models:
        return True
    clean_model = (model_id or "").strip().lower()
    if not clean_model:
        return False
    return any(clean_model == m.lower() or m.lower() in clean_model for m in fast_models)


def normalize_reasoning_effort(value: str | None) -> str:
    clean = (value or "").strip().lower()
    if clean in VALID_REASONING_EFFORTS:
        return clean
    return ""


def codex_reasoning_effort(value: str | None) -> str:
    """Map generic effort names onto Codex CLI's ``model_reasoning_effort`` values."""
    clean = normalize_reasoning_effort(value)
    if clean == "max":
        return "xhigh"
    return clean


def claude_reasoning_effort(value: str | None) -> str:
    """Map generic effort names onto Claude Code's ``--effort`` values."""
    clean = normalize_reasoning_effort(value)
    if clean == "xhigh":
        return "max"
    return clean


def openai_reasoning_effort(value: str | None) -> str:
    """Map generic effort names onto OpenAI Responses API ``reasoning.effort`` values."""
    clean = normalize_reasoning_effort(value)
    if clean in ("xhigh", "max"):
        return "high"
    return clean


# https://aistudio.google.com/docs/thinking: the other Gemini 3 and 4 models stop at "high".
_GEMINI_XHIGH = re.compile(r"gemini-(helium|4-neon|4-hydrogen)")
# A Gemini reply limit counts the model's thinking too, which a short limit would use up before any answer.
GEMINI_MIN_MAX_TOKENS = 16000


def gemini_thinking_level(model_id: str | None, effort: str | None) -> str:
    """The ``thinking_level`` for a chosen effort; empty leaves the model's own default.

    Gemini 2.x takes a token budget instead of a level, so nothing is sent for it.
    """
    clean, model = normalize_reasoning_effort(effort), (model_id or "").strip().lower()
    if not clean or "gemini-2" in model:
        return ""
    if clean in ("xhigh", "max"):
        clean = "xhigh" if _GEMINI_XHIGH.search(model) else "high"
    return clean.upper()


def gemini_max_tokens(max_tokens: int) -> int:
    return max(max_tokens, GEMINI_MIN_MAX_TOKENS)


def anthropic_thinking_budget(value: str | None) -> int | None:
    """Return the extended-thinking ``budget_tokens`` for the chosen effort, or None (Claude 4.5 and older only)."""
    clean = normalize_reasoning_effort(value)
    return {
        "low": 2048,
        "medium": 8192,
        "high": 16384,
        "xhigh": 24576,
        "max": 32768,
    }.get(clean)


# Claude 4.5 and older take a fixed thinking budget; Claude 4.6 and later reject or deprecate it and take adaptive
# thinking with an effort level instead. Matches plain and provider-prefixed ids ("anthropic.claude-haiku-4-5").
_BUDGET_MODELS = re.compile(r"(^|[.:/])claude-(3|(opus|sonnet|haiku)-4(-[0-5])?(-\d{8}|@|$))")
# Claude 5 models always think, even with no effort chosen.
_ALWAYS_THINKING = re.compile(r"(^|[.:/])claude-((opus|sonnet|haiku)-[5-9]|fable|mythos)")
# The Messages API cap when the model thinks: room for the thinking and the answer.
ANTHROPIC_THINKING_MAX_TOKENS = 16000


def anthropic_uses_budget(model_id: str | None) -> bool:
    return bool(_BUDGET_MODELS.search((model_id or "").strip().lower()))


def anthropic_request_options(model_id: str | None, effort: str | None, max_tokens: int) -> dict[str, Any]:
    """``max_tokens`` plus the thinking settings for one Anthropic Messages request.

    Claude 4.5 and older: ``thinking.budget_tokens`` from the effort (none chosen: no thinking).
    Claude 4.6 and later: ``thinking: adaptive`` and ``output_config.effort`` when an effort is chosen, else the
    model's own default; Claude 4.6 has no ``xhigh``, so it becomes ``max`` there. When the model will think (an
    effort is chosen, or a Claude 5 model, which always thinks) the cap is raised to leave room for an answer after
    the thinking; otherwise the caller's cap stands.
    """
    clean = normalize_reasoning_effort(effort)
    if anthropic_uses_budget(model_id):
        budget = anthropic_thinking_budget(clean)
        if not budget:
            return {"max_tokens": max_tokens}
        return {"max_tokens": max(max_tokens, budget + 1024), "thinking": {"type": "enabled", "budget_tokens": budget}}
    thinks = bool(clean) or bool(_ALWAYS_THINKING.search((model_id or "").strip().lower()))
    out: dict[str, Any] = {"max_tokens": max(max_tokens, ANTHROPIC_THINKING_MAX_TOKENS) if thinks else max_tokens}
    if clean:
        if clean == "xhigh" and "-4-6" in (model_id or ""):
            clean = "max"
        out["thinking"] = {"type": "adaptive"}
        out["output_config"] = {"effort": clean}
    return out
