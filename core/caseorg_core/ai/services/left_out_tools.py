"""The case look-ups of an AI, without text that gives orders to an AI: the app's own agents and suggestion runs, and
outside agents over MCP.

A look-up keeps its rows, labels and pages, so an AI is told that something exists which it was not given; only the
words are replaced by ``left_out.NOTE``. A suggestion that quotes or cites such text is refused.
"""

from __future__ import annotations

import re
from typing import Any

from caseorg_core.cases import extensions
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import current_run
from caseorg_core.documents import scope as doc_scope

from . import left_out
from . import tools as tool_service
from .left_out_text import anchors_left

REFUSED = ("This suggestion quotes or cites text that is addressed to an AI, so it was not saved. Leave that text out "
           "and use other passages.")
OTHER = "Other text the AI looked up, such as a note or a decision"
EVENT = "Some text was left out of a look-up, because it is addressed to an AI"
_REF = re.compile(r"(anchor|use):(\d{1,18})")
MOST_QUOTES = 25


def call(name: str, arguments: dict[str, Any] | None, *, proceeding, **kwargs) -> dict[str, Any]:
    """``tools.dispatch_tool`` for an AI. What is left out is noted in ``left_out.collecting()`` around the call."""
    if name.startswith("propose_") and _uses_left_out(arguments or {}, proceeding):
        return {"error": REFUSED, "status": 400}
    return left_out.clean(tool_service.dispatch_tool(name, arguments, proceeding=proceeding, **kwargs))


def _uses_left_out(arguments: dict, proceeding) -> bool:
    texts: list[str] = []
    anchors: set[int] = set()
    uses: set[int] = set()
    quoted: list[tuple[str, Any, str]] = []

    def number(value):
        """Some local models write numbers as text."""
        if isinstance(value, str) and re.fullmatch(r"[0-9]{1,18}", value.strip()):
            return int(value)
        return value if type(value) is int else None

    def gather(value, key=""):
        if isinstance(value, dict):
            kind, pk = value.get("kind"), number(value.get("id"))
            if pk is not None and kind in ("anchor", "use"):
                (anchors if kind == "anchor" else uses).add(pk)
            if isinstance(value.get("label"), str) and isinstance(value.get("quote"), str):
                quoted.append((value["label"].strip(), number(value.get("version")), value["quote"].strip()))
            for child_key, child in value.items():
                gather(child, child_key)
        elif isinstance(value, list):
            for child in value:
                gather(child, key)
        elif key in ("anchor_id", "anchor_ids") and (pk := number(value)) is not None:
            anchors.add(pk)
        elif isinstance(value, str):
            if ref := _REF.fullmatch(value.strip()):
                (anchors if ref[1] == "anchor" else uses).add(int(ref[2]))
            else:
                texts.append(value)

    gather(arguments)
    if any(left_out.NOTE in text or left_out.spans(text) for text in texts):
        return True
    if uses:
        anchors |= {u.anchor_id for u in extensions.visible_uses(proceeding, pk__in=uses)}
    if anchors and anchors_left(dict(Anchor.objects.filter(pk__in=anchors).values_list("pk", "quote"))):
        return True
    return any(_quote_left_out(proceeding, *row) for row in quoted[:MOST_QUOTES])


def _quote_left_out(proceeding, label: str, number: int | None, quote: str) -> bool:
    """Whether words cited by label are the rest of an order that starts before them in the document."""
    item = doc_scope.named_item(proceeding, label) if label and quote else None
    if item is None:
        return False
    versions = doc_scope.visible_versions(proceeding, item)
    version = (versions.filter(number=number) if number else versions.order_by("-number")).first()
    run = current_run(version) if version is not None else None
    if run is None:
        return False
    rows = run.blocks.filter(text__contains=quote).values_list("pk", "text")[:5]
    passages = [{"label": label, "version": version.number, "quote": quote, "block_id": pk, "offset": text.index(quote)}
                for pk, text in rows]
    return bool(left_out.split(passages)[1])


def noted(left: list[dict]) -> dict[str, list]:
    """What ``collecting()`` found, as stored with a result: pages, and that other text was left out. {} for nothing."""
    pages = left_out.places([p for p in left if p])
    return ({"left_out": pages} if pages else {}) | ({"left_out_text": [OTHER]} if any(not p for p in left) else {})


def shown(user, proceeding, stored: dict) -> dict:
    """The same for whoever looks now: pages they may see, and that something was left out even when they may see none."""
    pages, other = left_out.listed(stored.get("left_out")), stored.get("left_out_text")
    if not pages and not other:
        return {}
    return {"left_out": left_out.shown(user, proceeding, pages), "left_out_text": [OTHER] if other else [],
            "some_left_out": True}


def record(run, left: list[dict]) -> None:
    """Add what one look-up of an agent run left out to the run's own list of steps."""
    from .agent_runner import append_event
    from caseorg_core.ai.models import AgentEvent

    if found := noted(left):
        append_event(run, AgentEvent.Kind.STATUS, EVENT, found)


def of_run(user, run) -> dict:
    """What an agent run was not given, for whoever looks now. Only the app's own steps count, not the agent's output."""
    from caseorg_core.ai.models import AgentEvent

    rows = [e.payload for e in run.events.all() if e.kind == AgentEvent.Kind.STATUS and e.summary == EVENT]
    return shown(user, run.proceeding, {
        "left_out": [p for row in rows for p in left_out.listed(row.get("left_out"))],
        "left_out_text": any(row.get("left_out_text") for row in rows),
    })
