"""Argdown words: the notice, escaping and the metadata braces."""

from __future__ import annotations

import json
import re

NOTICE = "Exported from the private working analysis; not evidence and not a finding."


GROUP_WORDS = {"joint": "jointly required", "alternative": "any one of", "context": "context only, not needed"}
GROUP_JOIN = {"joint": " and ", "alternative": " or ", "context": ", "}
SCOPE_WORDS = {"argument": "argument", "claim": "claim", "element": "element", "inference": "reasoning step"}


# ================================================================== text helpers

_ESCAPE = re.compile(r"([\\\[\]<>{}#@])")


def _one_line(text: str) -> str:
    return " ".join((text or "").split())


def esc(text: str) -> str:
    """Statement or argument text on one line, with Argdown's special characters backslash-escaped."""
    out = _ESCAPE.sub(r"\\\1", _one_line(text))
    return out.replace("//", "/\\/").replace("/*", "/\\*")


def esc_title(text: str) -> str:
    """A title inside [...] or <...>: one line, no brackets."""
    t = _one_line(text).translate(str.maketrans({"[": "(", "]": ")", "<": "(", ">": ")", "{": "(", "}": ")"}))
    return t.replace("\\", "/")


def unesc(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def meta(**pairs) -> str:
    """Inline YAML metadata ``{key: "value", ...}`` (JSON strings are valid YAML); empty values are left out."""
    parts = []
    for k, v in pairs.items():
        if v is None or v == "" or v == []:
            continue
        if isinstance(v, bool):
            val = "true" if v else "false"
        elif isinstance(v, (int, float)):
            val = str(v)
        elif isinstance(v, list):
            val = "[" + ", ".join(str(x) for x in v) + "]"
        else:
            clean = _one_line(str(v)).translate(str.maketrans({"{": "(", "}": ")"}))
            val = json.dumps(clean, ensure_ascii=False)
        parts.append(f"{k}: {val}")
    return "{" + ", ".join(parts) + "}" if parts else ""
