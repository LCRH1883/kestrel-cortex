"""What moved between two readings (parse generations) of the same chat.

Both readings come from the same original bytes, so a message is identified by where it starts in the
file (``byte_start``). For every message start in either reading:

- ``same``: the message starts and ends at the same bytes and reads the same (sender, time, kind, text);
- ``changed``: it starts at the same byte but something differs (the fields are listed);
- ``gone``: the old reading had a message starting there and the new one does not (usually joined to
  the message above, or no longer recognised);
- ``new``: the new reading starts a message where the old one did not (usually split out of one).

Notes, tags, events and evidence stay on the reading they were made on. ``work`` lists the passages
carrying them in this proceeding, and whether the same messages are in the new reading unchanged.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable

from caseorg_core.cases.models import Proceeding
from caseorg_core.extraction.models import ExtractionRun

from ..models import ChatMessage, ChatSource
from . import anchors as chat_anchors

FIELDS = ("byte_end", "sender", "sent_local", "sent_at", "kind", "direction", "body_text", "edited")
MAX_ROWS = 300
_use_providers: dict[str, Callable[..., Iterable[dict]]] = {}


def register_use_provider(name: str, provider: Callable[..., Iterable[dict]]) -> None:
    """Register a lookup of scoped uses of anchors in a source's reading."""
    _use_providers[name] = provider


def _rows(run: ExtractionRun) -> dict[int, dict]:
    values = ChatMessage.objects.filter(run=run).order_by("seq").values("seq", "byte_start", *FIELDS)
    return {v["byte_start"]: v for v in values}


def _brief(v: dict | None) -> dict | None:
    if v is None:
        return None
    return {"seq": v["seq"], "sender": v["sender"], "sent_local": v["sent_local"], "kind": v["kind"],
            "sent_at": v["sent_at"], "body": v["body_text"][:300]}


def compare(*, proceeding: Proceeding, source: ChatSource, old: ExtractionRun, new: ExtractionRun,
            include: list[int] | None = None) -> dict:
    a, b = _rows(old), _rows(new)
    counts = {"same": 0, "changed": 0, "gone": 0, "new": 0}
    rows: list[dict] = []
    status_at: dict[int, str] = {}  # old seq -> status
    new_seq_at: dict[int, int] = {}  # old seq -> new seq, where the message is the same
    for start in sorted(a.keys() | b.keys()):
        va, vb = a.get(start), b.get(start)
        if va and vb:
            diff = [f for f in FIELDS if va[f] != vb[f]]
            status = "changed" if diff else "same"
        else:
            diff, status = [], ("gone" if va else "new")
        counts[status] += 1
        if va:
            status_at[va["seq"]] = status
            if status == "same":
                new_seq_at[va["seq"]] = vb["seq"]
        if status != "same" and len(rows) < MAX_ROWS:
            rows.append({"status": status, "fields": [f.replace("_text", "") for f in diff],
                         "old": _brief(va), "new": _brief(vb)})

    work = []
    uses: dict[int, list[dict]] = defaultdict(list)
    for provider in _use_providers.values():
        latest = {use["id"]: use for use in provider(proceeding=proceeding, version=source.version, run=old)}
        for use in latest.values():
            uses[use["anchor_id"]].append(use)
    included_anchors = set(include or ()) | uses.keys()
    for item in chat_anchors.annotations(
        proceeding=proceeding, source=source, run=old, include=sorted(included_anchors),
    ):
        seqs = range(item["from_seq"], item["to_seq"] + 1)
        statuses = {status_at.get(s, "gone") for s in seqs}
        unchanged = statuses == {"same"}
        work.append({
            "anchor_id": item["anchor_id"], "from_seq": item["from_seq"], "to_seq": item["to_seq"],
            "quote": item["quote"][:300], "notes": len(item["comments"]), "tags": len(item["tags"]),
            "events": len(item["events"]), "unchanged": unchanged,
            "statuses": sorted(statuses), "uses": uses.get(item["anchor_id"], []),
            "new_from_seq": new_seq_at.get(item["from_seq"]) if unchanged else None,
            "new_to_seq": new_seq_at.get(item["to_seq"]) if unchanged else None,
        })
    return {
        "old": {"generation": old.generation, "messages": len(a), "profile": _profile(old)},
        "new": {"generation": new.generation, "messages": len(b), "profile": _profile(new)},
        "counts": counts, "rows": rows, "truncated": sum(counts.values()) - counts["same"] > len(rows),
        "work": work,
    }


def _profile(run: ExtractionRun) -> dict | None:
    s = getattr(run, "chat_settings", None)
    if s is None:
        return None
    return {"key": s.profile_key, "version": s.profile_version.number if s.profile_version_id else None,
            "timezone": s.timezone, "date_order": s.date_order, "spec_sha256": s.spec_sha256}
