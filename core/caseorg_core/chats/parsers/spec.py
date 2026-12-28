"""Checking a format profile someone edited, before it is saved or used.

``clean(spec)`` returns a copy holding only the keys the engine reads, each checked: templates use only
known pieces, raw patterns compile and are short, lists are bounded, marker kinds are real message
kinds. Anything wrong raises ``SpecError`` with one message per problem, keyed by field, so the editor
can show each next to its field. Built-in profiles pass unchanged (tests check this).
"""

from __future__ import annotations

from . import patterns

LAYOUTS = ("lines", "blocks")
PLATFORMS = ("whatsapp", "sms", "teams", "kakao", "other")
DATE_HINTS = ("dmy", "mdy", "ymd")
MARKER_KINDS = ("media", "media_missing", "deleted", "call", "location", "poll", "contact")
DIRECTIONS = ("sent", "received")
PREAMBLE_GROUPS = {"exported_on", "tool", "title", "phone", "stated_count"}
MAX_PATTERN = 500
MAX_LIST = 50
MAX_TEXT = 200


class SpecError(ValueError):
    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def _text(errors, spec, key, *, required=False, limit=MAX_TEXT, default=""):
    value = spec.get(key, default)
    if value is None:
        value = default
    if not isinstance(value, str):
        errors[key] = "Must be text."
        return default
    if required and not value.strip():
        errors[key] = "Required."
    if len(value) > limit:
        errors[key] = f"At most {limit} characters."
    return value


def _template(errors, key, value, needs, directions=None):
    if key in errors:
        return
    missing = [p for p in needs if "{" + p + "}" not in value]
    if missing:
        errors[key] = "Needs " + ", ".join("{" + p + "}" for p in missing) + "."
        return
    try:
        patterns.compile_template(value, tuple(directions or ()))
    except patterns.TemplateError as exc:
        errors[key] = str(exc)


def _pattern(errors, key, value, groups: set[str] | None = None):
    if not isinstance(value, str) or not value:
        errors[key] = "Must be a pattern."
        return None
    if len(value) > MAX_PATTERN:
        errors[key] = f"At most {MAX_PATTERN} characters."
        return None
    try:
        compiled = patterns.compile_raw(value)
    except patterns.TemplateError as exc:
        errors[key] = str(exc)
        return None
    if groups is not None:
        extra = set(compiled.groupindex) - groups
        if extra:
            errors[key] = "Unknown named group(s): " + ", ".join(sorted(extra)) + "."
    return value


def _list(errors, spec, key) -> list:
    value = spec.get(key) or []
    if not isinstance(value, list):
        errors[key] = "Must be a list."
        return []
    if len(value) > MAX_LIST:
        errors[key] = f"At most {MAX_LIST} entries."
        return []
    return value


def clean(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise SpecError({"spec": "Must be an object."})
    errors: dict[str, str] = {}
    layout = spec.get("layout")
    if layout not in LAYOUTS:
        errors["layout"] = "Choose lines or blocks."
        raise SpecError(errors)
    out: dict = {"layout": layout}
    platform = spec.get("platform") or "other"
    if platform not in PLATFORMS:
        errors["platform"] = "Unknown app."
    out["platform"] = platform
    hint = spec.get("date_hint") or "dmy"
    if hint not in DATE_HINTS:
        errors["date_hint"] = "Choose dmy, mdy or ymd."
    out["date_hint"] = hint

    markers = []
    for i, mk in enumerate(_list(errors, spec, "markers")):
        if not isinstance(mk, dict) or mk.get("kind") not in MARKER_KINDS:
            errors[f"markers.{i}"] = "Each marker needs a pattern and a kind (" + ", ".join(MARKER_KINDS) + ")."
            continue
        if _pattern(errors, f"markers.{i}", mk.get("match"), {"name"}):
            markers.append({"match": mk["match"], "kind": mk["kind"]})
    out["markers"] = markers
    edited = _text(errors, spec, "edited_marker", limit=100)
    if edited:
        out["edited_marker"] = edited

    if layout == "lines":
        out["start"] = _text(errors, spec, "start", required=True, limit=MAX_PATTERN)
        day_line = _text(errors, spec, "day_line", limit=MAX_PATTERN)
        if day_line:
            out["day_line"] = day_line
            _template(errors, "day_line", day_line, ("year", "month", "day"))
        dated = ("time",) if day_line else ("date", "time")
        named = "{sender}" in out["start"]
        _template(errors, "start", out["start"], dated + (("sender", "body") if named else ("rest",)))
        if spec.get("title_line"):
            out["title_line"] = True
        preamble = []
        for i, p in enumerate(_list(errors, spec, "preamble")):
            if isinstance(p, dict) and _pattern(errors, f"preamble.{i}", p.get("match"), PREAMBLE_GROUPS):
                preamble.append({"match": p["match"]})
        if preamble:
            out["preamble"] = preamble
        out["sender_sep"] = _text(errors, spec, "sender_sep", required=True, limit=10, default=": ")
        out["strip_leading"] = _text(errors, spec, "strip_leading", limit=10)
        system = []
        for i, p in enumerate(_list(errors, spec, "system")):
            if _pattern(errors, f"system.{i}", p, set()):
                system.append(p)
        out["system"] = system
        divider = [p for i, p in enumerate(_list(errors, spec, "divider")) if _pattern(errors, f"divider.{i}", p, set())]
        if divider:
            out["divider"] = divider
        notice = [p for i, p in enumerate(_list(errors, spec, "notice")) if _pattern(errors, f"notice.{i}", p, set())]
        if notice:
            out["notice"] = notice
        names = [n for n in _list(errors, spec, "self_names") if isinstance(n, str) and 0 < len(n) <= MAX_TEXT]
        out["self_names"] = names
    else:
        directions = spec.get("directions")
        if not isinstance(directions, dict) or not 1 <= len(directions) <= 4 or any(
                not isinstance(w, str) or not w.strip() or len(w) > 60 or d not in DIRECTIONS
                for w, d in directions.items()):
            errors["directions"] = "One to four words, each meaning sent or received."
            directions = {}
        out["directions"] = directions
        out["header"] = _text(errors, spec, "header", required=True, limit=MAX_PATTERN)
        _template(errors, "header", out["header"], ("direction", "sender", "date", "time"), list(directions))
        out["body_after_blank"] = bool(spec.get("body_after_blank"))
        out["first_line_strip"] = _text(errors, spec, "first_line_strip", limit=10)
        out["separator"] = _pattern(errors, "separator", spec.get("separator"), set())
        if spec.get("section_rule"):
            out["section_rule"] = _pattern(errors, "section_rule", spec["section_rule"], set())
        preamble = []
        for i, p in enumerate(_list(errors, spec, "preamble")):
            if isinstance(p, dict) and _pattern(errors, f"preamble.{i}", p.get("match"), PREAMBLE_GROUPS):
                preamble.append({"match": p["match"]})
            elif not isinstance(p, dict):
                errors[f"preamble.{i}"] = "Must be a pattern."
        out["preamble"] = preamble
    if errors:
        raise SpecError(errors)
    return out
