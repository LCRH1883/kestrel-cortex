"""One Teams message held in several files (Purview exports overlap: a chat split by time frame, a folder copied
twice). Each file stays its own evidence item and chat; a shared id is only a duplicate when the account, time, text and
available thread identifiers agree.

Nothing here writes and no parse row is changed: a duplicate is worked out when it is shown.
"""

from __future__ import annotations

from collections import defaultdict

from django.db.models import Count, Exists, OuterRef, Value
from django.db.models.functions import Coalesce, NullIf

from caseorg_core.cases.models import Proceeding
from caseorg_core.extraction.models import ExtractionRun

from ..models import ChatMessage, ChatSource, Platform
from . import visible


def thread(source):
    return (source.stats or {}).get("purview", {}).get("thread_id")


def identity():
    return Coalesce(NullIf("participant__handle", Value("")), "sender")


def mark(columns, rows) -> dict[tuple[int, int], dict]:
    """{(col, seq): {"col", "seq"}} for the rows whose message is also in an earlier column of this view.

    ``columns`` are timeline columns and ``rows`` their ``((at, col, seq), message)`` pairs. Only Teams columns
    take part, and only a copy that has a time (so it has a place in the timeline) is pointed at. Of several
    earlier copies the leftmost column wins.
    """
    teams = [c for c in columns if c.source is not None and c.source.platform == Platform.TEAMS and c.run_id is not None]
    if len(teams) < 2:
        return {}
    col_of = {c.run_id: c.col for c in teams}
    wanted: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for (_at, col, seq), m in rows:
        if m.external_id and m.run_id in col_of and col > teams[0].col:
            wanted[m.external_id].append((col, seq))
    if not wanted:
        return {}
    found = (ChatMessage.objects.filter(run_id__in=col_of, external_id__in=list(wanted),
                                        sent_at__isnull=False).annotate(account=identity())
             .values_list("external_id", "run_id", "seq", "account", "sent_at", "body_text"))
    copies = defaultdict(list)
    for ext, run_id, seq, account, at, body in found:
        copies[ext].append((col_of[run_id], seq, (account, at, body)))
    out = {}
    for ext, places in wanted.items():
        versions = {(c, n): signature for c, n, signature in copies[ext]}
        for col, seq in places:
            earlier = [(c, n) for c, n in versions if c < col]
            current = thread(columns[col].source)
            matches = [p for p in earlier if versions[p] == versions[(col, seq)] and
                       (not current or thread(columns[p[0]].source) in (None, "", current))]
            if matches and len(matches) == len(earlier):
                first = min(matches)
                out[col, seq] = {"col": first[0], "seq": first[1]}
            elif earlier:
                out[col, seq] = {"conflict": True}
    return out


def also_in(proceeding: Proceeding, source: ChatSource, run: ExtractionRun | None) -> dict:
    """How many of this reading's messages are also in other chats visible in ``proceeding``, and which chats.

    {"count": messages of this chat found elsewhere, "chats": [{label, title, count}]}; the other chats are read
    at their current parse.
    """
    empty = {"count": 0, "chats": []}
    if run is None or source.platform != Platform.TEAMS:
        return empty
    item_id = source.version.evidence_item_id
    others = {s.current_run_id: s for s in visible.sources(proceeding)
              if s.platform == Platform.TEAMS and s.current_run_id and s.version.evidence_item_id != item_id}
    if thread(source):
        others = {i: s for i, s in others.items() if not thread(s) or thread(s) == thread(source)}
    if not others:
        return empty
    mine = ChatMessage.objects.filter(run=run).exclude(external_id="")
    theirs = ChatMessage.objects.filter(run_id__in=list(others)).exclude(external_id="")
    def matching(rows, candidates):
        return rows.annotate(account=identity()).filter(Exists(candidates.annotate(account=identity()).filter(
            external_id=OuterRef("external_id"), body_text=OuterRef("body_text"),
            account=OuterRef("account"), sent_at=OuterRef("sent_at"))))

    per_run = (matching(theirs, mine).order_by().values("run_id")
               .annotate(n=Count("external_id", distinct=True)).values_list("run_id", "n"))
    chats = [{"label": others[run_id].version.evidence_item.label, "title": others[run_id].title, "count": n}
             for run_id, n in per_run]
    if not chats:
        return empty
    chats.sort(key=lambda c: (-c["count"], c["label"]))
    return {"count": matching(mine, theirs).count(), "chats": chats}
