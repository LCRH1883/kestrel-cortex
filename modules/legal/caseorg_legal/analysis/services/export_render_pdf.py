"""The PDF of an analysis export: the content of each kind, then the legend and the indexes."""

from __future__ import annotations

from . import export_court
from . import export_svg as svgmod
from .export_render_diagram import _pdf_diagram
from .export_render_page import _ExportPDF, _pdf_cover
from .export_render_text import (
    LANDSCAPE_KINDS,
    _dash,
    _diagram_specs,
    _diagram_title,
    _frozen,
    _frozen_text,
    _is_private,
    _kind_label,
    _matrix_rows,
    _paper,
    _proof_rows,
    _refs,
    _source_cell,
    _stamp,
    _step_title,
)
from .export_svg import clean


def _pdf_body(pdf: _ExportPDF, data: dict, specs: list[dict]):
    kind = data.get("kind")
    private = _is_private(data)
    if kind == "chronology":
        rows = [
            [str(r.get("n", "")), _dash(r.get("date_label")), _dash(r.get("precision")), _dash(r.get("description")),
             _dash(r.get("dispute")), _dash(_refs(r.get("sources")))]
            for r in (data.get("chronology") or {}).get("rows") or []
        ]
        pdf.heading("Chronology")
        pdf.table(["No.", "Date", "Precision", "What happened", "Dispute", "Sources"], rows, [9, 26, 20, 75, 20, 22])
    elif kind == "matrix":
        for claim in (data.get("matrix") or {}).get("claims") or []:
            pdf.heading(f"{clean(claim.get('local_id'))}: {clean(claim.get('title'))}")
            headers, widths, rows = _matrix_rows(claim, private)
            pdf.table(headers, rows, widths, size=7.8)
    elif kind == "relationship":
        rel = data.get("relationship") or {}
        by_name = {sp["title"]: sp for sp in specs}
        for d in rel.get("diagrams") or []:
            sp = by_name.get(_diagram_title(d))
            if sp:
                _pdf_diagram(pdf, lay=sp["layout"], title=_diagram_title(d), number=sp["n"], intro=[])
            else:
                pdf.add_page()
                pdf.heading(_diagram_title(d))
            pdf.heading("Nodes in this diagram", size=10)
            pdf.table(["Node", "Kind", "Label"],
                      [[clean(n.get("id")), svgmod.kind_style(n.get("kind", ""))[1], _dash(n.get("label"))]
                       for n in d.get("nodes") or []], [12, 22, 140])
        pdf.add_page()
        pdf.heading("Edge register")
        pdf.table(["Ref", "Relation", "From", "To", "Explanation", "Sources"],
                  [[clean(r.get("ref")), _dash(r.get("relation")), _dash(r.get("from")), _dash(r.get("to")),
                    _dash(r.get("explanation")), _dash(_refs(r.get("sources")))]
                   for r in rel.get("register") or []], [10, 26, 36, 36, 70, 18])
    elif kind == "proof":
        proof = data.get("proof") or {}
        for step, sp in zip(proof.get("steps") or [], specs):
            intro = [f"Reasoning: {clean(step['reasoning'])}"] if step.get("reasoning") else []
            _pdf_diagram(pdf, lay=sp["layout"], title=_step_title(step), number=sp["n"], intro=intro)
            _proof_tables_pdf(pdf, step, private)
        export_court.pdf(pdf, proof)
        if proof.get("key"):
            pdf.add_page()
            pdf.heading("Key to the proof chart")
            pdf.table(["Term", "Meaning"], [[_dash(k.get("term")), _dash(k.get("meaning"))] for k in proof["key"]],
                      [40, 160])
    elif kind == "key_events" and private:
        pdf.heading("Key-event checklist")
        pdf.table(["Date", "What happened", "Priority", "Why it may matter", "Indicators"],
                  [[_dash(r.get("date_label")), _dash(r.get("description")), _dash(r.get("priority")),
                    _dash(r.get("explanation")), _dash(r.get("indicators"))]
                   for r in (data.get("key_events") or {}).get("rows") or []], [22, 60, 18, 50, 36])
    elif kind == "worksheet" and private:
        for arg in (data.get("worksheet") or {}).get("arguments") or []:
            side = clean(arg.get("side"))
            pdf.heading(clean(arg.get("title")) + (f" ({side})" if side else ""))
            for k, step in enumerate(arg.get("steps") or [], start=1):
                pdf.para(f"{k}. {clean(step)}")
            gaps = arg.get("gaps") or []
            if gaps:
                pdf.ln(1)
                pdf.para("Gaps to address", bold=True)
                for g in gaps:
                    pdf.para(f"• {clean(g)}")


def _proof_tables_pdf(pdf: _ExportPDF, step: dict, private: bool):
    groups, challenges = _proof_rows(step)
    if groups:
        pdf.heading("Premises", size=10)
        pdf.table(["Group", "How they combine", "Premise", "Sources"], groups, [24, 30, 120, 26])
    if challenges:
        pdf.heading("Challenges", size=10)
        pdf.table(["Kind", "By", "Reasoning", "Sources"], challenges, [28, 30, 116, 26])
    if step.get("authorities"):
        pdf.para(f"Authorities: {_refs(step.get('authorities'))}")
    if private and step.get("prompts"):
        pdf.para("Review prompts (private)", bold=True)
        for p in step["prompts"]:
            pdf.para(f"• {clean(p)}")


def _pdf_indexes(pdf: _ExportPDF, data: dict, specs: list[dict]):
    legend = data.get("legend") or []
    shapes: dict[str, str] = {}
    for sp in specs:
        for k, v in sp["layout"].shapes_used():
            shapes.setdefault(k, v)
    if legend or shapes:
        pdf.heading("Legend")
        rows = [[_dash(x.get("label")), _dash(x.get("description"))] for x in legend]
        rows += [[k, f"Drawn as a box with {v}; the kind is also written inside the box."] for k, v in shapes.items()]
        pdf.table(["Term", "Meaning"], rows, [45, 155])
    pdf.heading("Source index")
    srcs = data.get("sources") or []
    if srcs:
        pdf.table(["Ref", "Source", "Paper location", "Quote"],
                  [[clean(s.get("ref")), _source_cell(s), _paper(s, data), _dash(s.get("quote"))] for s in srcs],
                  [10, 62, 48, 80], size=7.8)
    else:
        pdf.para("No sources are cited in this export.")
    auths = data.get("authorities") or []
    if auths:
        pdf.heading("Authority index")
        pdf.table(["Ref", "Citation", "Pinpoint", "Role"],
                  [[clean(a.get("ref")), _dash(a.get("citation")), _dash(a.get("pinpoint")), _dash(a.get("role"))]
                   for a in auths], [10, 120, 40, 30])


def render_pdf(data: dict, specs: list[dict] | None = None) -> bytes:
    specs = _diagram_specs(data) if specs is None else specs
    proc = data.get("proceeding") or {}
    footer = f"{clean(proc.get('code'))} · {_kind_label(data)} · frozen {_frozen_text(data)}"
    pdf = _ExportPDF(
        orientation="L" if data.get("kind") in LANDSCAPE_KINDS else "P",
        stamp=_stamp(data),
        footer_line=footer,
        frozen=_frozen(data),
    )
    _pdf_cover(pdf, data)
    _pdf_body(pdf, data, specs)
    _pdf_indexes(pdf, data, specs)
    return bytes(pdf.output())
