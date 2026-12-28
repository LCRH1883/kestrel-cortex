"""Wording, labels and table rows shared by the PDF and the HTML page of a frozen analysis export."""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone

from caseorg_legal.binders.export import STAMP_PRIVATE, STAMP_SHAREABLE

from . import export_svg as svgmod
from .export_svg import clean

LANDSCAPE_KINDS = {"matrix", "relationship", "proof"}

KIND_LABELS = {
    "chronology": "Chronology",
    "matrix": "Claim-element matrix",
    "relationship": "Incident relationship diagrams",
    "proof": "Proof chart",
    "key_events": "Key-event checklist",
    "worksheet": "Argument worksheet",
}


def _stamp(data: dict) -> str:
    return STAMP_SHAREABLE if data.get("audience") == "shareable" else STAMP_PRIVATE


def _is_private(data: dict) -> bool:
    return data.get("audience") != "shareable"


def _frozen(data: dict) -> datetime:
    raw = str(data.get("frozen_at") or "")
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=dt_timezone.utc)
        return dt.astimezone(dt_timezone.utc).replace(microsecond=0)
    except ValueError:
        return datetime(2026, 1, 1, tzinfo=dt_timezone.utc)


def _frozen_text(data: dict) -> str:
    return _frozen(data).strftime("%Y-%m-%d %H:%M UTC")


def _kind_label(data: dict) -> str:
    return KIND_LABELS.get(data.get("kind", ""), clean(data.get("kind", "")).capitalize())


def _refs(refs) -> str:
    return ", ".join(clean(r) for r in (refs or []) if r)


def _dash(text) -> str:
    t = clean(text).strip()
    return t if t else "—"


def _version_location(src: dict) -> str:
    parts = [f"v{src.get('version')}"] if src.get("version") is not None else []
    a, b = src.get("page_start"), src.get("page_end")
    if src.get("locator_label"):
        parts.append(clean(src["locator_label"]))
    elif a is not None and b is not None and b != a:
        parts.append(f"pp. {a}–{b}")
    elif a is not None:
        parts.append(f"p. {a}")
    return " · ".join(parts) or "—"


def _paper(src: dict, data: dict) -> str:
    rows = src.get("paper") or []
    if rows and not src.get("paper_missing"):
        return "\n".join(
            f"{clean(p.get('edition'))} · vol {clean(p.get('volume'))} · tab {clean(p.get('tab'))} · "
            f"leaf {clean(p.get('leaf'))}"
            for p in rows
        )
    if not data.get("binder_edition"):
        return "No binder edition chosen for this export"
    return "No binder placement in this edition"


def _source_cell(src: dict) -> str:
    lines = [clean(src.get("evidence_label"))]
    labels = _refs(src.get("case_labels"))
    if labels:
        lines.append(f"Case labels: {labels}")
    if src.get("title"):
        lines.append(clean(src.get("title")))
    lines.append(_version_location(src))
    return "\n".join(x for x in lines if x)


def _meta_lines(data: dict) -> list[tuple[str, str]]:
    proc = data.get("proceeding") or {}
    rows = [
        ("Proceeding", " — ".join(x for x in (clean(proc.get("code")), clean(proc.get("title"))) if x)),
        ("Scope", clean(data.get("scope"))),
    ]
    filters = [clean(f) for f in data.get("filters") or [] if f]
    if filters:
        rows.append(("Filters", "; ".join(filters)))
    rows.append(("Frozen", _frozen_text(data)))
    ed = data.get("binder_edition")
    if ed:
        ed_frozen = clean(ed.get("frozen_at"))[:10]
        sha = clean(ed.get("manifest_sha256"))[:16]
        rows.append(("Binder edition", f"{clean(ed.get('label'))} (frozen {ed_frozen}; manifest {sha})"))
    else:
        rows.append(("Binder edition", "None chosen: no paper locations"))
    inputs = clean((data.get("revisions") or {}).get("inputs_sha256"))
    if inputs:
        rows.append(("Inputs SHA-256", inputs))
    return rows


def _diagram_title(diagram: dict) -> str:
    return f"Diagram {diagram.get('n')}: {clean(diagram.get('title'))}"


def _step_title(step: dict) -> str:
    return f"{clean(step.get('local_id'))}: {clean(step.get('conclusion'))}"


def _diagram_specs(data: dict) -> list[dict]:
    """[{name, title, layout, caption}] for every diagram file, in a fixed order."""
    specs = []
    kind = data.get("kind")
    if kind == "relationship":
        for d in (data.get("relationship") or {}).get("diagrams") or []:
            lay = svgmod.relationship_layout(d)
            specs.append({
                "name": f"diagram-{d.get('n')}.svg",
                "n": d.get("n"),
                "title": _diagram_title(d),
                "layout": lay,
                "caption": ["Edge labels give the register number (R…) and the relation; the register lists the "
                            "explanation and sources for each."],
            })
    elif kind == "proof":
        for k, step in enumerate((data.get("proof") or {}).get("steps") or [], start=1):
            specs.append({
                "name": f"diagram-{k}.svg",
                "n": k,
                "title": _step_title(step),
                "layout": svgmod.proof_step_layout(step),
                "caption": ["Premises feed their group; each group supports the conclusion; challenges point at "
                            "the conclusion with a dashed line."],
            })
    return specs


def _matrix_rows(claim: dict, private: bool):
    show_gaps = private and any(el.get("gaps") for el in claim.get("elements") or [])
    headers = ["Element", "Proposition", "Supporting", "Contrary", "Qualifying", "Positions", "Authorities"]
    widths = [40, 84, 22, 22, 22, 40, 22]
    if show_gaps:
        headers.append("Gaps (private)")
        widths = [36, 70, 20, 20, 20, 36, 20, 40]
    rows = []
    for el in claim.get("elements") or []:
        props = el.get("propositions") or [{}]
        for k, p in enumerate(props):
            row = [
                _dash(el.get("label")) if k == 0 else "",
                _dash(f"{clean(p.get('local_id'))}: {clean(p.get('text'))}" if p else ""),
                _dash(_refs(p.get("supporting"))),
                _dash(_refs(p.get("contrary"))),
                _dash(_refs(p.get("qualifying"))),
                _dash("\n".join(f"{clean(x.get('party'))}: {clean(x.get('stance'))}" for x in p.get("positions") or [])),
                _dash(_refs(el.get("authorities"))) if k == 0 else "",
            ]
            if show_gaps:
                row.append(_dash("\n".join(f"• {clean(g)}" for g in el.get("gaps") or [])) if k == 0 else "")
            rows.append(row)
    return headers, widths, rows


def _proof_rows(step: dict):
    groups = []
    for g in step.get("groups") or []:
        for k, p in enumerate(g.get("premises") or []):
            groups.append([_dash(g.get("label")) if k == 0 else "", _dash(g.get("kind_label")) if k == 0 else "",
                           _dash(p.get("label")), _dash(_refs(p.get("sources")))])
    challenges = [[_dash(c.get("kind_label")), _dash(c.get("by")), _dash(c.get("reasoning")),
                   _dash(_refs(c.get("sources")))] for c in step.get("challenges") or []]
    return groups, challenges
