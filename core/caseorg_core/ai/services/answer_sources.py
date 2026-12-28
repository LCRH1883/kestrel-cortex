"""Keep permission dependencies separate from the excerpts an answer explicitly cites."""

import re
from contextlib import contextmanager
from contextvars import ContextVar

from caseorg_core.ai.models import SnippetAnchor

_tool_sources: ContextVar[list | None] = ContextVar("question_tool_sources", default=None)


@contextmanager
def collecting():
    """Only a question collects tool results. Agent, MCP and preset jobs have their own scopes."""
    sources = []
    token = _tool_sources.set(sources)
    try:
        yield sources
    finally:
        _tool_sources.reset(token)


def record(result):
    sources = _tool_sources.get()
    if sources is None:
        return
    if isinstance(result, list):
        for child in result:
            record(child)
    elif isinstance(result, dict):
        # Read tools return passages directly or nested in case briefs, uses and binder locations.
        label, version = result.get("label"), result.get("version")
        if isinstance(label, str) and label and type(version) is int:
            anchor = result.get("anchor_id")
            ref = re.fullmatch(r"anchor:(\d+)", str(result.get("anchor", "")))
            page = result.get("page") or result.get("source_page")
            pages = re.match(r"pp?\.\s*(\d+)", str(result.get("pages", "")))
            sources.append({
                "label": label, "version": version,
                "anchor_id": int(ref[1]) if ref else anchor,
                "page": int(pages[1]) if pages else page,
                "quote": result.get("quote") or result.get("text") or "",
                "snippet_id": result.get("snippet_id"),
            })
        for child in result.values():
            record(child)


# Some models repeat the numbered header shown above the excerpt instead of the requested inline form.
_INLINE = re.compile(r"\[([^\[\]\s]+)\s+v(\d+)\s+p\.\s*(\d+)(?:\s+#(\d+))?\]", re.I)
_HEADER = re.compile(r"\[(\d+)\]\s+([^\[\]\s]+)\s+v(\d+)\s+p\.\s*(\d+)(?!\d)(?:\s+#(\d+))?", re.I)
_PLACEHOLDER = re.compile(r"\[LABEL vN p\.P(?: #(?:N|\d+))?\]", re.I)


def clean_answer(text, *, strip_references=False):
    text = _PLACEHOLDER.sub("", text).strip()
    body = _INLINE.sub("", _HEADER.sub("", text))
    if not re.search(r"\w", re.sub(r"\[\d+\]", "", body)):
        return ""
    return body.strip() if strip_references else text


def citations(answer, passages, *, numbered_count=None, matched=None):
    """Keep every source for revocation. Only the original prompt has numbered passages."""
    if numbered_count is None:
        numbered_count = len(passages)
    refs = []
    if matched is None:
        refs.extend(_INLINE.findall(answer))
        refs.extend((label, version, page, number)
                    for number, label, version, page, suffix in _HEADER.findall(answer)
                    if not suffix or suffix == number)
    entries = []
    by_page = {}
    snippets = set()
    for index, p in enumerate(passages):
        page = p.get("page")
        if p.get("snippet_id"):
            snippets.add(p["snippet_id"])
        entries.append({
            "label": p["label"], "version": p["version"], "page": page, "anchor_id": p.get("anchor_id"),
            "quote": (p.get("quote") or "")[:1200], "sources_complete": True,
            "cited": matched is not None and index in matched,
        })
        key = (p["label"].casefold(), str(p["version"]), str(page))
        by_page.setdefault(key, []).append(len(entries) - 1)

    for label, version, page, number in refs:
        indexes = by_page.get((label.casefold(), version, page), [])
        if not indexes:
            continue
        if number:
            indexes = [i for i in indexes if i < numbered_count and str(i + 1) == number]
        elif len({entries[i]["quote"] for i in indexes}) > 1:
            # Older providers cite just a page. A verbatim excerpt can disambiguate it.
            matches = [i for i in indexes if entries[i]["quote"].strip() and entries[i]["quote"].strip() in answer]
            if len(matches) == 1:
                indexes = matches
            else:
                entries.append(dict(entries[indexes[0]], anchor_id=None, quote="", cited=True))
                continue
        if indexes:
            entries[indexes[0]]["cited"] = True

    # An approved passage may join several anchors. Its display label names only the first.
    for anchor in SnippetAnchor.objects.filter(snippet_id__in=snippets).values_list("anchor_id", flat=True):
        entries.append({"anchor_id": anchor, "cited": False, "sources_complete": True})
    unique = {}
    for entry in entries:
        if not entry["cited"]:
            entry.pop("quote", None)
        key = (entry.get("label"), entry.get("version"), entry.get("page"), entry["anchor_id"], entry.get("quote"))
        unique[key] = entry
    return list(unique.values())
