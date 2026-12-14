"""The names and dates of one scan job as a reviewer reads them: groups, filtered pages and the next one to decide.

Status and group depend on today's people, merges and ruled-out names, so they are worked out in Python
(``mention_reviews.seen``) while rows are read a page at a time. Everything a page shows (blocks, people's names,
decisions) is loaded in bulk, so the number of queries does not grow with the number of rows. Nothing here writes.
"""

from dataclasses import dataclass

from caseorg_core.cases import case_people
from caseorg_core.cases.models import Party
from caseorg_core.extraction.models import SourceBlock

from ..mention_models import MentionRow
from . import mention_reviews as reviews

PAGE = 50
CONTEXT = 70  # code points of text shown on each side of a found name or date
CUT = "…"
GROUP_ORDER = {"s": 1, "x": 2, "d": 3, "da": 4, "u": 5}
# What a status filter keeps. "all" keeps everything.
STATUS_FILTERS = {
    "pending": set(reviews.PENDING), "decided": {"decided"}, "changed": {"changed"}, "open": {"open"},
    "excluded": {"excluded"}, "unread": {"unread"}, "all": None,
}
KIND_FOR_GROUP = {"d": MentionRow.Kind.DATE, "da": MentionRow.Kind.DATE, "u": MentionRow.Kind.UNREAD}


@dataclass(frozen=True)
class Filters:
    group: str | None = None
    status: str = "pending"
    kind: str | None = None
    source: int | None = None
    cursor: int = 0


class Listing:
    """One job's rows read against today's people of its case. ``items`` are the job's items from ``_job``."""

    def __init__(self, job, items):
        self.job = job
        self.items = {item.pk: item for item in items}
        self.now = reviews.people(job.proceeding)

    def _attach(self, rows):
        # The items were loaded once with their versions; reusing them saves a join per row.
        for row in rows:
            row.item = self.items[row.item_id]
        return rows

    def _pages(self, query):
        for page in reviews.walk(query):
            yield self._attach(page), reviews.decisions_for(page)

    # Groups

    def groups(self) -> list[dict]:
        found: dict[str, dict] = {}
        for page, decisions in self._pages(reviews.job_rows(self.job)):
            for row in page:
                view = reviews.seen(row, decisions, self.now)
                group = found.setdefault(view.group, {"key": view.group, "people": []})
                group["total"] = group.get("total", 0) + 1
                group["pending"] = group.get("pending", 0) + (view.status in reviews.PENDING)
                if view.group[0] in "ps":
                    group["people"].extend(p for p in view.offered if p not in group["people"])
        roles = case_people.members(self.job.proceeding)
        names = _names({p for g in found.values() for p in g["people"]})
        out = [{"key": g["key"], "kind": _group_kind(g["key"]),
                "people": [{"id": p, "name": names.get(p, ""), "role_label": roles.get(p, "")} for p in g["people"]],
                "total": g["total"], "pending": g["pending"]} for g in found.values()]
        return sorted(out, key=_group_sort)

    # Rows

    def page(self, filters: Filters) -> tuple[list[dict], int | None]:
        """Up to PAGE rows matching ``filters`` after the cursor, in id order, and the cursor of the next page."""
        query = reviews.job_rows(self.job).filter(pk__gt=filters.cursor)
        kind = filters.kind or KIND_FOR_GROUP.get(filters.group or "")
        if filters.kind and filters.group in KIND_FOR_GROUP and KIND_FOR_GROUP[filters.group] != filters.kind:
            return [], None
        if filters.status == "unread":
            if kind not in (None, MentionRow.Kind.UNREAD):
                return [], None
            kind = MentionRow.Kind.UNREAD
        if kind:
            query = query.filter(kind=kind)
        elif filters.group:
            query = query.filter(kind=MentionRow.Kind.NAME)  # p, s and x groups hold names only
        if filters.source is not None:
            query = query.filter(item_id=filters.source)
        wanted = STATUS_FILTERS[filters.status]
        matches = []
        for page, found in self._pages(query):
            for row in page:
                view = reviews.seen(row, found, self.now)
                if (wanted is None or view.status in wanted) and (not filters.group or view.group == filters.group):
                    matches.append((row, view))
                    if len(matches) > PAGE:
                        break
            if len(matches) > PAGE:
                break
        more = len(matches) > PAGE
        shown = matches[:PAGE]
        return self.render(shown), shown[-1][0].pk if more else None

    def next_pending(self, *, after=0, group=None, source=None) -> dict | None:
        found = reviews.next_pending(self.job, after=after, group=group, source=source, now=self.now)
        if found is None:
            return None
        row, view = found
        self._attach([row])
        return {"group": view.group, "mention": self.render([(row, view)])[0]}

    def render(self, pairs) -> list[dict]:
        """Row JSON for (row, Seen) pairs: blocks and names are read in one query each."""
        blocks = SourceBlock.objects.only("id", "text", "page", "block_key").in_bulk(
            {row.block_id for row, _ in pairs})
        people = {p for _, view in pairs for p in (*view.offered, *view.excluded)}
        people |= {d.party_id for _, view in pairs for d in (view.decision, view.opened) if d and d.party_id}
        names = _names(people)
        return [_row(row, view, blocks[row.block_id], names) for row, view in pairs]


def _names(ids) -> dict[int, str]:
    return dict(Party.objects.filter(pk__in=ids).values_list("id", "name")) if ids else {}


def _group_kind(key: str) -> str:
    if key[0] == "p":
        return "person"
    if key[0] == "s":
        return "shared"
    return {"x": "excluded", "d": "date", "da": "ambiguous_date", "u": "unread"}[key]


def _group_sort(group):
    if group["kind"] == "person":
        name = group["people"][0]["name"] if group["people"] else ""
        return (0, name.casefold(), group["key"])
    return (GROUP_ORDER[group["key"][0] if group["kind"] == "shared" else group["key"]], "", group["key"])


def snippet(text: str, start: int, end: int) -> dict:
    """The found text with up to CONTEXT code points either side, marked with "…" only where the text was cut."""
    left = max(0, start - CONTEXT)
    right = min(len(text), end + CONTEXT)
    return {"before": (CUT if left > 0 else "") + text[left:start], "text": text[start:end],
            "after": text[end:right] + (CUT if right < len(text) else "")}


def _person(pid, names):
    return {"id": pid, "name": names.get(pid, "")}


def _row(row, view, block, names) -> dict:
    version = row.item.version
    return {
        "id": row.pk, "kind": row.kind, "group": view.group, "status": view.status, "segment": row.segment,
        "role": "mentioned",
        "source": {"item": row.item_id, "label": version.evidence_item.label, "version": version.number,
                   "page": block.page, "block_key": block.block_key, "locator": row.locator},
        "start": row.start, "end": row.end, "written": row.written, "snippet": snippet(block.text, row.start, row.end),
        "candidates": [_person(p, names) for p in view.offered],
        "excluded": [_person(p, names) for p in view.excluded],
        "readings": list(row.readings), "precision": row.precision, "reason": row.reason,
        "decision": reviews.decision_json(view.decision, names),
        "open": reviews.decision_json(view.opened, names),
        "seen_before": bool(row.seen_before),
    }
