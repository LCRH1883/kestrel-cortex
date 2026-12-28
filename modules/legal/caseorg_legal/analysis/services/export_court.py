"""Relief sought and court rulings in the PDF and HTML of a proof export (rows from ``court_rows.snapshot_rows``)."""

from __future__ import annotations

from .export_svg import clean

RELIEF_TITLE = "Relief sought"
RULING_TITLE = "Findings and rulings made by the court"
RULING_NOTE = ("Each row quotes an order or reasons. The last column is somebody's link to the analysis, not part of "
               "what the court decided.")
RELIEF_HEAD = ["Relief", "Result sought", "Claims", "Legal basis", "Factual basis"]
RELIEF_WIDTHS = [22, 62, 36, 38, 42]
RULING_HEAD = ["Kind", "The court's words", "Where", "Scope and context", "Linked to"]
RULING_WIDTHS = [24, 62, 34, 42, 38]


def _cell(*lines: str) -> str:
    return "\n".join(clean(x) for x in lines if x and x.strip()) or "—"


def _linked(rows: list[dict]) -> str:
    out = []
    for r in rows:
        extra = " · ".join(x for x in (r.get("review"), r.get("note")) if x)
        out.append(f"{r['label']} ({extra})" if extra else r["label"])
    return _cell(*out)


def relief_rows(proof: dict) -> list[list[str]]:
    return [[_cell(r["local_id"], r["kind_label"], r.get("status", "")), _cell(r["wording"], r["amount"]),
             _cell(*r["claims"]), _linked(r["legal"]), _linked(r["factual"])] for r in proof.get("relief") or []]


def calculations(proof: dict) -> list[tuple[str, str]]:
    return [(f"How {r['local_id']} is worked out", clean(r["calculation"])) for r in proof.get("relief") or []
            if (r.get("calculation") or "").strip()]


def ruling_rows(proof: dict) -> list[list[str]]:
    return [[_cell(r["kind_label"]), _cell(r["text"]), _cell(r["where"]), _cell(f"Scope: {r['scope']}", r["context"]),
             _linked(r["links"])] for r in proof.get("rulings") or []]


def pdf(doc, proof: dict) -> None:
    relief, rulings = relief_rows(proof), ruling_rows(proof)
    if relief or rulings:
        doc.add_page()
    if relief:
        doc.heading(RELIEF_TITLE)
        doc.table(RELIEF_HEAD, relief, RELIEF_WIDTHS)
        for title, text in calculations(proof):
            doc.heading(title, size=10)
            doc.para(text)
    if rulings:
        doc.heading(RULING_TITLE)
        doc.para(RULING_NOTE)
        doc.table(RULING_HEAD, rulings, RULING_WIDTHS)


def html(proof: dict, table, escape) -> list[str]:
    relief, rulings = relief_rows(proof), ruling_rows(proof)
    parts = []
    if relief:
        parts.append(f'<section class="page"><h2>{RELIEF_TITLE}</h2>' + table(RELIEF_HEAD, relief))
        parts += [f"<h3>{escape(title)}</h3><p>{escape(text)}</p>" for title, text in calculations(proof)]
        parts.append("</section>")
    if rulings:
        parts.append(f'<section class="page"><h2>{RULING_TITLE}</h2><p>{escape(RULING_NOTE)}</p>'
                     + table(RULING_HEAD, rulings) + "</section>")
    return parts
