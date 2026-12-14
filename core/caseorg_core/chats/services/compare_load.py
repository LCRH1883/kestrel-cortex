"""Compare two chats of a case on request (plan §9): load their current readings as comparison rows, run the
engine (``compare``) and shape the answer and the discrepancy report. Nothing is stored here; ``compare_store``
saves a result and its reviews.

Senders are compared through your names for them (``people.names_for``): a sender you linked to a person is that
person on both sides, so their "You" and your "Me" only line up once each is mapped to the person they are.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.csv_export import text_cell as _safe

from ..models import ChatMessage, ChatSource
from . import compare as engine
from . import media_compare, people

MAX_MESSAGES = 20_000


class CompareError(ValueError):
    pass


class ComparisonChanged(CompareError):
    """A live result was replaced before the reviewer could save or export it."""


def check_snapshot(result: dict, expected: str | None) -> None:
    if expected is not None and expected != result["snapshot"]:
        raise ComparisonChanged("The comparison changed. Reload and review it before saving or exporting.")


def _messages(source: ChatSource) -> list[ChatMessage]:
    if source.current_run_id is None:
        raise CompareError(f"{source.version.evidence_item.label} has not been read yet.")
    qs = ChatMessage.objects.filter(run_id=source.current_run_id).order_by("seq")
    if qs.count() > MAX_MESSAGES:
        raise CompareError(f"{source.version.evidence_item.label} has more than {MAX_MESSAGES:,} messages; comparing "
                           "chats this long on request is not supported yet.")
    return list(qs.only("seq", "sender", "phone", "sent_at", "sent_local", "precision", "body_text", "line_start",
                        "line_end", "raw_sha256", "kind"))


def _key(names, sender: str, phone: str) -> str:
    return people.shown(names, sender, phone).casefold() if sender else ""


def load(proceeding: Proceeding, a: ChatSource, b: ChatSource):
    ma, mb = _messages(a), _messages(b)
    names = people.names_for({a.id, b.id}, proceeding=proceeding)
    na, nb = names.get(a.id, {}), names.get(b.id, {})
    rows_a = [engine.Row(m.seq, _key(na, m.sender, m.phone), m.sent_at, m.body_text or "", m.precision == "second")
              for m in ma]
    rows_b = [engine.Row(m.seq, _key(nb, m.sender, m.phone), m.sent_at, m.body_text or "", m.precision == "second")
              for m in mb]
    return (ma, rows_a, na), (mb, rows_b, nb)


def side(source: ChatSource, msgs: list[ChatMessage]) -> dict:
    times = [m.sent_at for m in msgs if m.sent_at]
    v = source.version
    settings = getattr(source.current_run, "chat_settings", None)
    zone = settings.reading_timezone if settings else source.timezone
    return {"generation": source.current_run.generation, "label": v.evidence_item.label, "version": v.number,
            "title": source.title, "platform": source.platform,
            "messages": len(msgs), "first": min(times) if times else None, "last": max(times) if times else None,
            "file_sha256": v.blob.sha256, "timezone": zone}


def message(m: ChatMessage | None, names) -> dict | None:
    if m is None:
        return None
    return {"seq": m.seq, "sender": people.shown(names, m.sender, m.phone), "at": m.sent_at, "local": m.sent_local,
            "text": m.body_text, "lines": [m.line_start, m.line_end], "sha256": m.raw_sha256}


def run(proceeding: Proceeding, a: ChatSource, b: ChatSource, *, offset: int | None, tolerance: int,
        capture=None) -> dict:
    (ma, rows_a, na), (mb, rows_b, nb) = load(proceeding, a, b)
    estimate = engine.estimate_offset(rows_a, rows_b)
    settings = engine.Settings(offset_seconds=estimate["offset_seconds"] if offset is None else offset,
                               tolerance_seconds=tolerance)
    rows = engine.compare(rows_a, rows_b, settings)
    by_a, by_b = {m.seq: m for m in ma}, {m.seq: m for m in mb}
    out_rows = [{**r, "label": engine.LABELS[r["status"]], "a": message(by_a.get(r["a"]), na),
                 "b": message(by_b.get(r["b"]), nb)} for r in rows]
    media_compare.annotate(proceeding, out_rows, a, b, a.current_run_id, b.current_run_id, capture=capture)
    # Summaries refer to sequence numbers, while the response carries the complete messages.
    for row, display in zip(rows, out_rows):
        row["status"] = display["status"]
    result = {
        "version": engine.VERSION, "a": side(a, ma), "b": side(b, mb), "estimate": estimate,
        "settings": {"offset_seconds": settings.offset_seconds, "tolerance_seconds": settings.tolerance_seconds,
                     "offset_from": "estimate" if offset is None else "given"},
        "summary": engine.summarise(rows), "rows": out_rows,
        "statuses": [{"value": k, "label": v} for k, v in engine.LABELS.items()],
    }
    # Hash one row at a time to avoid materializing a second copy of a large comparison.
    digest = hashlib.sha256()
    for part in (result["version"], result["a"], result["b"], result["settings"], estimate):
        digest.update(json.dumps(part, sort_keys=True, default=str).encode())
    for row in out_rows:
        digest.update(json.dumps(row, sort_keys=True, default=str).encode())
    result["snapshot"] = digest.hexdigest()
    return result


def report_csv(result: dict) -> str:
    """Every row that is not identical, with message numbers, original line numbers and hashes on both sides.
    A saved comparison (``result["saved"]``) also gets its rows' current review, and every reviewed row is listed."""
    out = io.StringIO()
    w = csv.writer(out)
    a, b, s = result["a"], result["b"], result["settings"]
    saved = result.get("saved")
    w.writerow(["# Comparison", result["version"], "offset seconds", s["offset_seconds"], "tolerance seconds",
                s["tolerance_seconds"], *(["saved comparison", saved["id"], "saved at", saved["created_at"].isoformat()]
                                          if saved else [])])
    for tag, source in (("# A", a), ("# B", b)):
        w.writerow([tag, _safe(source["label"]), f"version {source['version']}", "file sha256", source["file_sha256"],
                    "reading", source.get("generation", ""), "timezone", _safe(source.get("timezone", ""))])
    w.writerow(["status", "a_message", "a_lines", "a_time_utc", "a_sender", "a_text", "a_message_sha256",
                "b_message", "b_lines", "b_time_utc", "b_sender", "b_text", "b_message_sha256", "time_delta_seconds",
                "similarity", "a_attachment_sha256", "b_attachment_sha256", *(REVIEW_COLUMNS if saved else [])])
    for r in result["rows"]:
        if r["status"] == engine.IDENTICAL and not r.get("review"):
            continue
        cells = [r["label"]]
        for side in ("a", "b"):
            m = r[side]
            cells += ([m["seq"], f"{m['lines'][0]}-{m['lines'][1]}", m["at"].isoformat() if m["at"] else "",
                       _safe(m["sender"]), _safe(m["text"]), m["sha256"]] if m else ["", "", "", "", "", ""])
        cells += [r.get("time_delta") if r.get("time_delta") is not None else "", r.get("similarity") or ""]
        hashes = r.get("file_hashes", {})
        cells.extend(", ".join(hashes.get(side, [])) for side in ("a", "b"))
        w.writerow(cells + (_review_cells(r.get("review")) if saved else []))
    return out.getvalue()


REVIEW_COLUMNS = ["review", "review_note", "reviewed_by", "reviewed_at", "matched_by_hand_to"]


def _review_cells(review: dict | None) -> list:
    if not review:
        return ["Not reviewed", "", "", "", ""]
    t = review.get("target")
    return [review["label"], _safe(review["note"]), _safe(review["by"]), review["at"].isoformat(),
            f"{t['side'].upper()} message {t['seq']} sha256 {t['sha256']}" if t else ""]
