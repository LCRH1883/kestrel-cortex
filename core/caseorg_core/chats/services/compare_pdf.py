"""The discrepancy report of a saved comparison as a PDF (plan §9.2), beside the CSV (``compare_load.report_csv``).

``render(result, case_label=..., notes=True, made_at=...)`` takes ``compare_store.detail`` for a saved comparison
and returns the PDF bytes. A4 landscape:

1. What was compared: each chat's evidence label and version, title, platform, message count, first and last time,
   timezone, reading and the sha256 of its original file; the clock offset and tolerance used and the proposal;
   the count of each status, the reviews, and the runs of messages missing from one side.
2. Every row that is not identical, and every reviewed row, with message numbers, line numbers in the originals,
   times (UTC), senders, text, the word difference, the review and the sha256 of each message's original bytes. Table
   headings repeat on every page.
3. The review history of every reviewed row, oldest first.

Statuses are what the comparison found, worded as places to check against the originals, not conclusions. Your
review notes are your own: ``notes=False`` leaves every note out (the review decisions stay). Text the fonts can't
show (emoji, for instance) prints as an empty box, and the report says so; the CSV and the originals keep it. Korean,
Chinese and Japanese print through the bundled Noto Sans CJK KR font.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fpdf.fonts import FontFace

from ..models import Platform
from . import compare as engine
from .pdf_base import ChatPdf

MAX_ROWS = 10_000  # listed rows; about a minute to draw. Beyond it the CSV has them all.
MAX_TEXT = 700  # characters of one message printed in a cell; the rest is said, not dropped silently
HEAD = FontFace(emphasis="BOLD", fill_color=(235, 235, 235))
OFFSET_FROM = {"estimate": "the proposal", "given": "set by hand"}


class _Report(ChatPdf):
    def __init__(self, footer: str):
        super().__init__(orientation="L")
        self.footer_text = footer

    def footer(self):
        self.set_y(-10)
        self.set_font(self.body, "", 7)
        self.set_text_color(110, 110, 110)
        self.cell(0, 5, self.clean(f"{self.footer_text}  ·  page {self.page_no()} of {{nb}}"), align="C")
        self.set_text_color(0, 0, 0)

    def heading(self, words: str, size=11):
        self.set_font(self.body, "B", size)
        self.multi_cell(0, 6, self.clean(words), align="L", new_x="LMARGIN", new_y="NEXT")
        self.set_font(self.body, "", 8.5)

    def para(self, words: str, size=8.5):
        self.set_font(self.body, "", size)
        self.multi_cell(0, 4.4, self.clean(words), align="L", new_x="LMARGIN", new_y="NEXT")


def _utc(value) -> str:
    if not value:
        return "no time"
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _platform(value) -> str:
    try:
        return Platform(value).label
    except ValueError:
        return value or ""


def offset_text(seconds: int) -> str:
    """'B is 16 h 00 m behind A' in words: the offset is B's clock minus A's."""
    if not seconds:
        return "no offset (the same clock)"
    s = abs(seconds)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    parts = [f"{d} d" if d else "", f"{h} h" if h or d else "", f"{m:02d} m" if h or d else f"{m} m",
             f"{s} s" if s else ""]
    return f"{' '.join(p for p in parts if p)} {'ahead of' if seconds > 0 else 'behind'} A"


def _message(m: dict | None) -> str:
    if not m:
        return "Not in this copy."
    if m.get("missing"):
        return (f"Message {m['seq']}: the compared reading no longer has it with these bytes.\n"
                f"sha256 {m['sha256']}")
    lines = m["lines"]
    where = f"line {lines[0]}" if lines[0] == lines[1] else f"lines {lines[0]}–{lines[1]}"
    text = m["text"] or "(no text)"
    if len(text) > MAX_TEXT:
        text = f"{text[:MAX_TEXT]}… ({len(text) - MAX_TEXT:,} more characters; full text at {where} of the original)"
    return (f"Message {m['seq']} · {where} · {_utc(m['at'])}\n{m['sender'] or '(system)'}\n{text}\n"
            f"sha256 {m['sha256']}")


def _difference(row: dict) -> str:
    out = []
    if hashes := row.get("file_hashes"):
        out.extend(f"File {side.upper()} sha256 " + ", ".join(values) for side, values in hashes.items())
    if row.get("time_delta") is not None:
        out.append(f"{row['time_delta']} s apart after the offset")
    if row.get("similarity") is not None and row["status"] != engine.IDENTICAL:
        out.append(f"text similarity {round(row['similarity'] * 100)}%")
    if row.get("diff"):
        changed = [(op, t) for op, t in row["diff"] if op != "equal"]
        if changed:
            out.append("Words: " + " ".join(f"[−{t}]" if op == "delete" else f"[+{t}]" for op, t in changed[:40]))
    return "\n".join(out)


def _review(review: dict | None, notes: bool) -> str:
    if not review:
        return "Not reviewed"
    words = f"{review['label']} by {review['by'] or 'unknown'}\n{_utc(review['at'])}"
    t = review.get("target")
    if t:
        words += f"\nto {t['side'].upper()} message {t['seq']}"
    if notes and review.get("note"):
        words += f"\n“{review['note']}”"
    return words


def _facts(pdf: _Report, result: dict, case_label: str, notes: bool, made_at) -> None:
    a, b, s, e = result["a"], result["b"], result["settings"], result["estimate"]
    pdf.heading("Chat comparison: discrepancy report", 14)
    pdf.para(f"Case: {case_label}. Saved comparison {result['id']}, saved {_utc(result['created_at'])} by "
             f"{result['created_by'] or 'unknown'}. Comparison method {result['version']}. "
             f"Report made {_utc(made_at)}{'' if notes else ', without review notes'}.")
    if notes and result.get("note"):
        pdf.para(f"Note when saved: “{result['note']}”")
    pdf.ln(2)
    pdf.heading("What was compared")
    with pdf.table(col_widths=(14, 263 * 0.45, 263 * 0.55), headings_style=HEAD, line_height=4.4,
                   text_align="LEFT") as t:
        t.row(["", "Chat", "Original file"])
        for side, x in (("A: your export", a), ("B: their copy", b)):
            first = _utc(x.get("first")) if x.get("first") else "no time"
            last = _utc(x.get("last")) if x.get("last") else "no time"
            t.row([side.split(":")[0], pdf.clean(
                f"{x['label']} version {x['version']} ({side.split(': ')[1]})\n{x.get('title') or ''} · "
                f"{_platform(x.get('platform'))}\n{x['messages']:,} messages, {first} to {last}\n"
                f"Times read in {x.get('timezone') or 'the export'}; reading {x.get('generation', '')}"),
                pdf.clean(f"sha256 {x['file_sha256']}")])
    pdf.ln(2)
    proposal = ("no message was long and unique enough on both sides to propose one" if not e.get("pairs") else
                f"{offset_text(e['offset_seconds'])} ({e['support']} of {e['pairs']} unique messages agree"
                f"{'' if e.get('confident') else '; not a clear answer'})")
    used = f"B is {offset_text(s['offset_seconds'])}" if s["offset_seconds"] else "none, the two clocks are read alike"
    pdf.para(f"Clock offset used: {used} "
             f"({OFFSET_FROM.get(s['offset_from'], s['offset_from'])}). Proposed: {proposal}. "
             f"Messages count as sent at the same time within {s['tolerance_seconds']} seconds.")


def _summary(pdf: _Report, result: dict) -> None:
    counts = result["summary"]["counts"]
    rows = result["rows"]
    decided = [r["review"]["label"] for r in rows if r.get("review")]
    pdf.ln(2)
    pdf.heading("What was found")
    parts = [f"{label}: {counts.get(k, 0):,}" for k, label in engine.LABELS.items() if counts.get(k)]
    pdf.para(f"{len(rows):,} rows. " + "; ".join(parts) + ".")
    reviewed = {x: decided.count(x) for x in dict.fromkeys(decided)}
    # Reviews can also be attached to identical rows and inconclusive file checks.
    pdf.para(f"{len(decided):,} of {len(rows):,} rows reviewed"
             + (" (" + ", ".join(f"{k.lower()} {v}" for k, v in reviewed.items()) + ")" if reviewed else "") + ".")
    gaps = [r for r in result["summary"]["runs"] if r["status"] in (engine.ONLY_A, engine.ONLY_B)]
    if gaps:
        pdf.para("Messages missing from one side, in runs:")
        for r in gaps:
            span = f"message {r['from']}" if r["from"] == r["to"] else f"messages {r['from']}–{r['to']}"
            where = "between matched messages" if r["middle"] else "at the start or end"
            side = "A" if r["status"] == engine.ONLY_A else "B"
            pdf.para(f"    {r['count']:,} only in {side} ({span} of {side}), {where}")
    pdf.ln(1)
    pdf.para("How to read this report: each status is what a fixed, repeatable comparison found. It is a place to "
             "check against the originals, not a conclusion; a difference can have an ordinary cause (a different "
             "export setting, a clock or time zone, a message edited or deleted on one phone). Every message is "
             "given with its line numbers in the original file and the sha256 of its original bytes, so each row "
             "can be checked. Identical rows that nobody reviewed are counted above and not listed. Characters "
             "the report's fonts can't show (emoji, for instance) print as empty boxes; the CSV report and the "
             "originals keep them." + ("" if pdf.cjk else " This computer has no font for Korean, Chinese or "
                                       "Japanese, so such text prints as empty boxes; use the CSV report."), 7.5)


def _rows(pdf: _Report, result: dict, notes: bool) -> None:
    listed = [r for r in result["rows"] if r["status"] != engine.IDENTICAL or r.get("review")]
    pdf.add_page()
    heading = ("Differences, unchecked attachments and reviewed rows"
               if result["summary"]["counts"].get(engine.MEDIA_UNAVAILABLE) else "Differences and reviewed rows")
    pdf.heading(f"{heading} ({len(listed):,})")
    if not listed:
        pdf.para("Every row is identical and none was reviewed.")
        return
    a, b = result["a"]["label"], result["b"]["label"]
    pdf.set_font(pdf.body, "", 7)
    with pdf.table(col_widths=(10, 26, 82, 82, 36, 37), headings_style=HEAD, line_height=3.4, text_align="LEFT",
                   repeat_headings=1) as t:
        t.row(["Row", "Status", f"A · {a}", f"B · {b}", "Difference", "Review"])
        for r in listed:
            cells = [r["label"], _message(r["a"]), _message(r["b"]), _difference(r), _review(r["review"], notes)]
            t.row([str(r["position"] + 1), *(pdf.clean(c) for c in cells)])


def _history(pdf: _Report, result: dict, notes: bool) -> None:
    reviewed = [r for r in result["rows"] if r.get("reviews")]
    if not reviewed:
        return
    pdf.ln(4)
    pdf.heading("Review history")
    pdf.set_font(pdf.body, "", 7.5)
    widths = (14, 60, 50, 50, 99) if notes else (14, 90, 80, 89)
    with pdf.table(col_widths=widths, headings_style=HEAD, line_height=3.8, text_align="LEFT",
                   repeat_headings=1) as t:
        t.row(["Row", "Decision", "By", "When", "Note"][:len(widths)])
        for r in reviewed:
            for v in r["reviews"]:
                target = v.get("target")
                decision = v["label"] + (f" to {target['side'].upper()} message {target['seq']}" if target else "")
                cells = [str(r["position"] + 1), pdf.clean(decision), pdf.clean(v["by"] or "unknown"), _utc(v["at"])]
                t.row(cells + ([pdf.clean(v["note"])] if notes else []))


class TooLong(ValueError):
    pass


def listed(result: dict) -> int:
    return sum(1 for r in result["rows"] if r["status"] != engine.IDENTICAL or r.get("review"))


def render(result: dict, *, case_label: str, notes: bool = True, made_at) -> bytes:
    """The PDF of ``compare_store.detail(...)`` for a saved comparison (all rows)."""
    if listed(result) > MAX_ROWS:
        raise TooLong(f"This comparison lists {listed(result):,} rows, more than a PDF report takes "
                      f"({MAX_ROWS:,}). The CSV report has every row.")
    footer = (f"Discrepancy report · saved comparison {result['id']} · {result['a']['label']} and "
              f"{result['b']['label']} · {result['version']}")
    pdf = _Report(footer)
    pdf.alias_nb_pages()
    pdf.set_creation_date(made_at)
    pdf.set_title(f"Discrepancy report: {result['a']['label']} and {result['b']['label']}")
    pdf.set_creator("Cortex Case")
    pdf.add_page()
    _facts(pdf, result, case_label, notes, made_at)
    _summary(pdf, result)
    _rows(pdf, result, notes)
    _history(pdf, result, notes)
    return bytes(pdf.output())
