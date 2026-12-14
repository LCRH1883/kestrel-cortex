"""Saved comparisons and the reviews of their rows (plan §9.1–9.2).

``save`` keeps what ``compare_load.run`` found: the reading of each chat, the settings, the summary and every row.
``detail`` shows a saved comparison from its stored rows and the readings it was made from, so reading a chat again
does not change it. ``add_review`` adds one review of a row; the newest review of a row is its current state.

Every read goes through the chats the case can see (``visible``): a comparison is found only in its own case, and
only while that case can still see both chats.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Count
from django.http import Http404

from caseorg_core.cases.models import Proceeding

from ..compare_models import ChatComparison, ChatComparisonRow, ChatMatchReview
from ..models import ChatMessage, ChatSource
from . import compare as engine
from . import compare_load, media_compare, people, visible

Decision = ChatMatchReview.Decision
MAX_PAGE = 2000


class ReviewError(ValueError):
    pass


def _visible(proceeding: Proceeding):
    versions = visible.chat_versions(proceeding)
    return (ChatComparison.objects.filter(proceeding=proceeding, source_a__version__in=versions,
                                          source_b__version__in=versions)
            .select_related("proceeding", "source_a__version__evidence_item", "source_b__version__evidence_item", "created_by"))


def get_or_404(proceeding: Proceeding, comparison_id: int) -> ChatComparison:
    found = _visible(proceeding).filter(pk=comparison_id).first()
    if found is None or not media_compare.available(
            found, media_compare.input_access(proceeding, [found.source_a_id, found.source_b_id])):
        raise Http404("No such comparison in this proceeding")
    return found


def _plain(side: dict) -> dict:
    return {**side, "first": side["first"].isoformat() if side["first"] else None,
            "last": side["last"].isoformat() if side["last"] else None}


@transaction.atomic
def save(proceeding: Proceeding, a: ChatSource, b: ChatSource, *, offset: int | None, tolerance: int, note: str = "",
         user=None, snapshot: str | None = None) -> ChatComparison:
    """Compare now and keep the result. ``a`` and ``b`` must already be resolved in ``proceeding``'s scope."""
    inputs = {"a": set(), "b": set()}
    result = compare_load.run(proceeding, a, b, offset=offset, tolerance=tolerance, capture=inputs)
    compare_load.check_snapshot(result, snapshot)
    s = result["settings"]
    attachments = {
        str(i): {k: row[k] for k in ("media", "file_hashes") if k in row}
        for i, row in enumerate(result["rows"]) if "media" in row
    }
    comparison = ChatComparison.objects.create(
        proceeding=proceeding, source_a=a, source_b=b, run_a_id=a.current_run_id, run_b_id=b.current_run_id,
        engine_version=result["version"], offset_seconds=s["offset_seconds"],
        tolerance_seconds=s["tolerance_seconds"], offset_from=s["offset_from"], estimate=result["estimate"],
        summary={**result["summary"], "attachments": attachments,
                 "media_inputs": {side: sorted(paths) for side, paths in inputs.items()}},
        row_count=len(result["rows"]),
        note=(note or "").strip()[:500], sides={"a": _plain(result["a"]), "b": _plain(result["b"])},
        created_by=user if getattr(user, "is_authenticated", False) else None)
    ChatComparisonRow.objects.bulk_create([
        ChatComparisonRow(
            comparison=comparison, position=n, status=r["status"],
            a_seq=r["a"]["seq"] if r["a"] else None, a_raw_sha256=r["a"]["sha256"] if r["a"] else "",
            b_seq=r["b"]["seq"] if r["b"] else None, b_raw_sha256=r["b"]["sha256"] if r["b"] else "",
            time_delta=r.get("time_delta"), similarity=r.get("similarity"), diff=r.get("diff"))
        for n, r in enumerate(result["rows"])], batch_size=2000)
    return comparison


def _name(user) -> str:
    return user.get_username() if user else ""


def _summary(c: ChatComparison) -> dict:
    if "attachments" in c.summary:
        return {k: v for k, v in c.summary.items() if k not in ("attachments", "media_inputs")}
    # Earlier comparisons have no frozen file checks. Use the same confirmed links as the
    # detail view, counting across all pages without changing the saved record.
    counts = dict(c.summary["counts"])
    a = media_compare.files(c.proceeding, c.source_a, c.run_a_id)
    b = media_compare.files(c.proceeding, c.source_b, c.run_b_id) if a else {}
    if b:
        pairs = c.rows.filter(status=engine.IDENTICAL, a_seq__in={seq for seq, _ in a}).values_list(
            "a_seq", "a_raw_sha256", "b_seq", "b_raw_sha256")
        for i, left, j, right in pairs.iterator():
            status = media_compare.discrepancy(a.get((i, left)), b.get((j, right)))
            if status:
                counts[engine.IDENTICAL] -= 1
                counts[status] = counts.get(status, 0) + 1
    return {**c.summary, "counts": counts}


def _head(c: ChatComparison) -> dict:
    return {"id": c.id, "version": c.engine_version, "a": c.sides["a"], "b": c.sides["b"], "estimate": c.estimate,
            "settings": {"offset_seconds": c.offset_seconds, "tolerance_seconds": c.tolerance_seconds,
                         "offset_from": c.offset_from},
            "summary": _summary(c), "total": c.row_count, "note": c.note, "created_at": c.created_at,
            "created_by": _name(c.created_by)}


def listing(proceeding: Proceeding) -> list[dict]:
    found = (_visible(proceeding).annotate(reviewed=Count("rows__reviews__row", distinct=True))
             .order_by("-created_at", "-id"))
    paths = media_compare.input_access(proceeding, {s for c in found for s in (c.source_a_id, c.source_b_id)})
    return [{**_head(c), "reviewed": c.reviewed} for c in found if media_compare.available(c, paths)]


def listing_one(c: ChatComparison) -> dict:
    return {**_head(c), "reviewed": 0}


def _messages(run_id: int, seqs: set[int]) -> dict[int, ChatMessage]:
    seqs.discard(None)
    if not seqs:
        return {}
    return {m.seq: m for m in ChatMessage.objects.filter(run_id=run_id, seq__in=seqs)}


def _stored(m: ChatMessage | None, names, seq: int | None, sha: str) -> dict | None:
    """The message as the compared reading has it. One that reading no longer has, or has with other bytes, is
    shown by its number and hash only."""
    if seq is None:
        return None
    if m is None or m.raw_sha256 != sha:
        return {"seq": seq, "sender": "", "at": None, "local": "", "text": "", "lines": [0, 0], "sha256": sha,
                "missing": True}
    return compare_load.message(m, names)


def _review(r: ChatMatchReview, target: dict | None) -> dict:
    return {"id": r.id, "decision": r.decision, "label": r.get_decision_display(), "note": r.note,
            "by": _name(r.decided_by), "at": r.created_at,
            "target": {"side": r.target_side, **target} if target else None}


def detail(proceeding: Proceeding, c: ChatComparison, *, start: int = 0, limit: int | None = None) -> dict:
    """The saved comparison with rows ``start`` … ``start + limit`` (all of them when ``limit`` is None), each with
    its reviews oldest first and the newest as ``review``."""
    qs = ChatComparisonRow.objects.filter(comparison=c, position__gte=start).order_by("position")
    rows = list(qs if limit is None else qs[:limit])
    reviews: dict[int, list[ChatMatchReview]] = {}
    for rv in (ChatMatchReview.objects.filter(row__in=[r.id for r in rows]).select_related("decided_by")
               .order_by("id")):
        reviews.setdefault(rv.row_id, []).append(rv)
    flat = [rv for group in reviews.values() for rv in group]
    by = {"a": _messages(c.run_a_id, {r.a_seq for r in rows} | {v.target_seq for v in flat if v.target_side == "a"}),
          "b": _messages(c.run_b_id, {r.b_seq for r in rows} | {v.target_seq for v in flat if v.target_side == "b"})}
    found = people.names_for({c.source_a_id, c.source_b_id}, proceeding=proceeding)
    names = {"a": found.get(c.source_a_id, {}), "b": found.get(c.source_b_id, {})}

    def target(v: ChatMatchReview) -> dict | None:
        if v.decision != Decision.REMATCHED:
            return None
        return _stored(by[v.target_side].get(v.target_seq), names[v.target_side], v.target_seq, v.target_raw_sha256)

    out = []
    for r in rows:
        history = [_review(v, target(v)) for v in reviews.get(r.id, [])]
        row = {"id": r.id, "position": r.position, "status": r.status, "label": engine.LABELS.get(r.status, r.status),
               "a": _stored(by["a"].get(r.a_seq), names["a"], r.a_seq, r.a_raw_sha256),
               "b": _stored(by["b"].get(r.b_seq), names["b"], r.b_seq, r.b_raw_sha256),
               "review": history[-1] if history else None, "reviews": history}
        if r.a_seq is not None and r.b_seq is not None:
            row.update(similarity=r.similarity, time_delta=r.time_delta)
        if r.diff:
            row["diff"] = r.diff
        out.append(row)
    if "attachments" in c.summary:
        for row in out:
            row.update(c.summary["attachments"].get(str(row["position"]), {}))
    else:
        media_compare.annotate(proceeding, out, c.source_a, c.source_b, c.run_a_id, c.run_b_id)
    return {**_head(c), "saved": {"id": c.id, "created_at": c.created_at}, "start": start, "rows": out,
            "statuses": [{"value": k, "label": v} for k, v in engine.LABELS.items()],
            "decisions": [{"value": v, "label": label} for v, label in Decision.choices]}


def add_review(proceeding: Proceeding, c: ChatComparison, row_id: int, *, decision: str, note: str = "",
               target_side: str = "", target_seq: int | None = None, target_sha256: str = "", user=None) -> dict:
    """Add one review to a row and give the row back with its reviews. Nothing earlier is changed."""
    row = ChatComparisonRow.objects.filter(comparison=c, pk=row_id).first()
    if row is None:
        raise Http404("No such row in this comparison")
    if decision not in Decision.values:
        raise ReviewError("Choose confirm, reject or match by hand.")
    fields = {"target_side": "", "target_seq": None, "target_raw_sha256": ""}
    if decision == Decision.REMATCHED:
        if target_side not in ("a", "b") or target_seq is None:
            raise ReviewError("Say which message on the other side this one matches.")
        keep = "b" if target_side == "a" else "a"
        if getattr(row, f"{keep}_seq") is None:
            raise ReviewError(f"This row has no message on side {keep.upper()} to match from.")
        if getattr(row, f"{target_side}_seq") == target_seq:
            raise ReviewError("That is the message this row already has; confirm the row instead.")
        m = ChatMessage.objects.filter(run_id=c.run_a_id if target_side == "a" else c.run_b_id,
                                       seq=target_seq).first()
        if m is None:
            raise ReviewError(f"There is no message {target_seq} on side {target_side.upper()} of this comparison.")
        if target_sha256 and target_sha256 != m.raw_sha256:
            raise ReviewError(f"Message {target_seq} on side {target_side.upper()} is not the one you chose.")
        fields = {"target_side": target_side, "target_seq": m.seq, "target_raw_sha256": m.raw_sha256}
    ChatMatchReview.objects.create(row=row, decision=decision, note=(note or "").strip()[:1000],
                                   decided_by=user if getattr(user, "is_authenticated", False) else None, **fields)
    return detail(proceeding, c, start=row.position, limit=1)["rows"][0]
