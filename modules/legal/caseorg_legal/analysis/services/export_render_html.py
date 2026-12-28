"""The standalone HTML page of an analysis export, and the SVG file of each diagram."""

from __future__ import annotations

import html

from . import export_court
from . import export_svg as svgmod
from .export_render_text import (
    LANDSCAPE_KINDS,
    _dash,
    _diagram_specs,
    _diagram_title,
    _is_private,
    _kind_label,
    _matrix_rows,
    _meta_lines,
    _paper,
    _proof_rows,
    _refs,
    _source_cell,
    _stamp,
    _step_title,
)
from .export_svg import clean


def _h(text) -> str:
    return html.escape(clean(text), quote=True).replace("\n", "<br>")


def _html_table(headers: list[str], rows: list[list[str]], cls: str = "") -> str:
    if not rows:
        return ""
    head = "".join(f'<th scope="col">{_h(x)}</th>' for x in headers)
    body = "".join("<tr>" + "".join(f"<td>{_h(v)}</td>" for v in r) + "</tr>" for r in rows)
    c = f' class="{cls}"' if cls else ""
    return f"<table{c}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


HTML_CSS = """
*{box-sizing:border-box}
body{font-family:"DejaVu Sans",Verdana,Arial,sans-serif;font-size:13px;line-height:1.45;color:#111;background:#fff;margin:24px 32px}
.stamp{display:block;border:2px solid #111;padding:4px 10px;font-weight:700;letter-spacing:.06em;text-align:center;margin:0 0 12px}
.print-stamp{display:none}
h1{font-size:21px;margin:6px 0 2px}
h2{font-size:16px;margin:22px 0 8px;break-after:avoid}
h3{font-size:14px;margin:16px 0 6px;break-after:avoid}
.kind{color:#444;margin:0 0 10px}
dl.meta{display:grid;grid-template-columns:max-content 1fr;gap:2px 14px;margin:0 0 12px}
dl.meta dt{font-weight:700}dl.meta dd{margin:0;word-break:break-word}
.notice{border:1px solid #111;padding:8px 10px;margin:10px 0 16px}
table{border-collapse:collapse;width:100%;margin:6px 0 14px;font-size:12px}
th,td{border:1px solid #9aa5b1;padding:4px 6px;text-align:left;vertical-align:top}
thead th{background:#eceef2}
tr{break-inside:avoid}
figure{margin:8px 0 12px;overflow-x:auto}
figure svg{max-width:100%;height:auto}
figcaption{font-weight:700;margin:0 0 6px}
ol,ul{margin:4px 0 10px 22px;padding:0}
@media print{
  body{margin:0}
  .print-stamp{display:block;position:fixed;top:0;left:0;right:0;font-size:10px;font-weight:700;text-align:right}
  section.page{break-before:page}
}
"""


def render_html(data: dict, specs: list[dict] | None = None) -> bytes:
    specs = _diagram_specs(data) if specs is None else specs
    kind = data.get("kind")
    private = _is_private(data)
    stamp = _stamp(data)
    orient = "landscape" if kind in LANDSCAPE_KINDS else "portrait"
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_h(data.get('title') or _kind_label(data))}</title>",
        f"<style>@page{{size:A4 {orient};margin:14mm 12mm}}{HTML_CSS}</style>",
        "</head>",
        "<body>",
        f'<div class="print-stamp" aria-hidden="true">{_h(stamp)}</div>',
        f'<div class="stamp">{_h(stamp)}</div>',
        f"<h1>{_h(data.get('title') or _kind_label(data))}</h1>",
        f'<p class="kind">{_h(_kind_label(data))}</p>',
        '<dl class="meta">' + "".join(f"<dt>{_h(k)}</dt><dd>{_h(v)}</dd>" for k, v in _meta_lines(data)) + "</dl>",
    ]
    if data.get("notice"):
        parts.append(f'<p class="notice">{_h(data["notice"])}</p>')

    svg_by_title = {sp["title"]: sp for sp in specs}
    if kind == "chronology":
        parts.append("<h2>Chronology</h2>")
        parts.append(_html_table(
            ["No.", "Date", "Precision", "What happened", "Dispute", "Sources"],
            [[str(r.get("n", "")), _dash(r.get("date_label")), _dash(r.get("precision")), _dash(r.get("description")),
              _dash(r.get("dispute")), _dash(_refs(r.get("sources")))]
             for r in (data.get("chronology") or {}).get("rows") or []]))
    elif kind == "matrix":
        for claim in (data.get("matrix") or {}).get("claims") or []:
            parts.append(f"<h2>{_h(clean(claim.get('local_id')) + ': ' + clean(claim.get('title')))}</h2>")
            headers, _, rows = _matrix_rows(claim, private)
            parts.append(_html_table(headers, rows))
    elif kind == "relationship":
        rel = data.get("relationship") or {}
        for d in rel.get("diagrams") or []:
            t = _diagram_title(d)
            parts.append(f'<section class="page"><h2>{_h(t)}</h2>')
            sp = svg_by_title.get(t)
            if sp:
                parts.append(f"<figure>{_inline_svg(sp, stamp)}</figure>")
            parts.append("<h3>Nodes in this diagram</h3>")
            parts.append(_html_table(["Node", "Kind", "Label"],
                                     [[clean(n.get("id")), svgmod.kind_style(n.get("kind", ""))[1],
                                       _dash(n.get("label"))] for n in d.get("nodes") or []]))
            parts.append("</section>")
        parts.append('<section class="page"><h2>Edge register</h2>')
        parts.append(_html_table(["Ref", "Relation", "From", "To", "Explanation", "Sources"],
                                 [[clean(r.get("ref")), _dash(r.get("relation")), _dash(r.get("from")),
                                   _dash(r.get("to")), _dash(r.get("explanation")), _dash(_refs(r.get("sources")))]
                                  for r in rel.get("register") or []]))
        parts.append("</section>")
    elif kind == "proof":
        proof = data.get("proof") or {}
        for step, sp in zip(proof.get("steps") or [], specs):
            parts.append(f'<section class="page"><h2>{_h(_step_title(step))}</h2>')
            if step.get("reasoning"):
                parts.append(f"<p>Reasoning: {_h(step['reasoning'])}</p>")
            parts.append(f"<figure>{_inline_svg(sp, stamp)}</figure>")
            groups, challenges = _proof_rows(step)
            if groups:
                parts.append("<h3>Premises</h3>" + _html_table(["Group", "How they combine", "Premise", "Sources"], groups))
            if challenges:
                parts.append("<h3>Challenges</h3>" + _html_table(["Kind", "By", "Reasoning", "Sources"], challenges))
            if step.get("authorities"):
                parts.append(f"<p>Authorities: {_h(_refs(step['authorities']))}</p>")
            if private and step.get("prompts"):
                parts.append("<h3>Review prompts (private)</h3><ul>"
                             + "".join(f"<li>{_h(p)}</li>" for p in step["prompts"]) + "</ul>")
            parts.append("</section>")
        parts += export_court.html(proof, _html_table, _h)
        if proof.get("key"):
            parts.append('<section class="page"><h2>Key to the proof chart</h2>')
            parts.append(_html_table(["Term", "Meaning"],
                                     [[_dash(k.get("term")), _dash(k.get("meaning"))] for k in proof["key"]]))
            parts.append("</section>")
    elif kind == "key_events" and private:
        parts.append("<h2>Key-event checklist</h2>")
        parts.append(_html_table(["Date", "What happened", "Priority", "Why it may matter", "Indicators"],
                                 [[_dash(r.get("date_label")), _dash(r.get("description")), _dash(r.get("priority")),
                                   _dash(r.get("explanation")), _dash(r.get("indicators"))]
                                  for r in (data.get("key_events") or {}).get("rows") or []]))
    elif kind == "worksheet" and private:
        for arg in (data.get("worksheet") or {}).get("arguments") or []:
            side = clean(arg.get("side"))
            parts.append(f"<h2>{_h(clean(arg.get('title')) + (f' ({side})' if side else ''))}</h2>")
            if arg.get("steps"):
                parts.append("<ol>" + "".join(f"<li>{_h(s)}</li>" for s in arg["steps"]) + "</ol>")
            if arg.get("gaps"):
                parts.append("<h3>Gaps to address</h3><ul>"
                             + "".join(f"<li>{_h(g)}</li>" for g in arg["gaps"]) + "</ul>")

    legend = data.get("legend") or []
    shapes: dict[str, str] = {}
    for sp in specs:
        for k, v in sp["layout"].shapes_used():
            shapes.setdefault(k, v)
    if legend or shapes:
        parts.append('<section class="page"><h2>Legend</h2>')
        rows = [[_dash(x.get("label")), _dash(x.get("description"))] for x in legend]
        rows += [[k, f"Drawn as a box with {v}; the kind is also written inside the box."] for k, v in shapes.items()]
        parts.append(_html_table(["Term", "Meaning"], rows))
        parts.append("</section>")
    parts.append("<h2>Source index</h2>")
    srcs = data.get("sources") or []
    if srcs:
        parts.append(_html_table(["Ref", "Source", "Paper location", "Quote"],
                                 [[clean(s.get("ref")), _source_cell(s), _paper(s, data), _dash(s.get("quote"))]
                                  for s in srcs]))
    else:
        parts.append("<p>No sources are cited in this export.</p>")
    if data.get("authorities"):
        parts.append("<h2>Authority index</h2>")
        parts.append(_html_table(["Ref", "Citation", "Pinpoint", "Role"],
                                 [[clean(a.get("ref")), _dash(a.get("citation")), _dash(a.get("pinpoint")),
                                   _dash(a.get("role"))] for a in data["authorities"]]))
    parts.append(f'<p class="kind">{_h(stamp)}</p>')
    parts.append("</body>")
    parts.append("</html>")
    return ("\n".join(p for p in parts if p) + "\n").encode("utf-8")


def _inline_svg(spec: dict, stamp: str) -> str:
    frag = svgmod.svg_fragment(_svg_bytes(spec, stamp))
    # Inline SVG in HTML needs no namespace URL; leaving it out keeps the page free of any URL at all.
    return frag.replace(' xmlns="http://www.w3.org/2000/svg"', "", 1)


def _svg_bytes(spec: dict, stamp: str) -> bytes:
    return svgmod.svg_document(spec["layout"], title=spec["title"], stamp=stamp, caption_lines=spec["caption"])
