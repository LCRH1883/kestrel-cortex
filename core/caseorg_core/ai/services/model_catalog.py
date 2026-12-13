"""Model presets and reasoning-effort support for managed CLI agents and AI provider profiles."""

from __future__ import annotations

from typing import Any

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
            "claude-opus-4-6",
            "claude-sonnet-4-6",
            "claude-haiku-4-5",
            "opus",
            "sonnet",
            "haiku",
        ],
        "supports_reasoning": True,
        "reasoning_efforts": ["low", "medium", "high", "max"],
        "supports_fast": True,
        "fast_models": ["claude-opus-4-6", "opus"],
        "fast_label": "Claude fast mode (Opus)",
    },
    "gemini": {
        "models": [
            "gemini-2.5-pro",
            "gemini-2.5-flash",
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
            "claude-opus-4-6",
            "claude-sonnet-4-6",
            "claude-haiku-4-5",
        ],
        "supports_reasoning": True,
        "reasoning_efforts": ["low", "medium", "high", "max"],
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
        "models": [],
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


def anthropic_thinking_budget(value: str | None) -> int | None:
    """Return Anthropic extended-thinking ``budget_tokens`` for the chosen effort, or None."""
    clean = normalize_reasoning_effort(value)
    return {
        "low": 2048,
        "medium": 8192,
        "high": 16384,
        "xhigh": 24576,
        "max": 32768,
    }.get(clean)
