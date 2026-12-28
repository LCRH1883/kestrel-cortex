"""Argdown export: the visible proof projection written as text."""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field

from django.utils import timezone

from caseorg_legal.authorities.models import PinpointUse
from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.roles import show_kept

from ..models import InferenceChallenge
from . import court, court_rows
from . import proof as proof_services
from . import reasoning_flags as rf
from .argdown_text import GROUP_JOIN, GROUP_WORDS, NOTICE, SCOPE_WORDS, _one_line, esc, esc_title, meta


def _natural(local_id: str):
    m = re.match(r"^(\D*)(\d+)(.*)$", local_id or "")
    return (m.group(1), int(m.group(2)), m.group(3)) if m else (local_id or "", 0, "")


# ================================================================== export


@dataclass
class _Statements:
    """Statement title -> (sort key, definition line), defined once each."""

    rows: dict[str, tuple[tuple, str]] = field(default_factory=dict)

    def add(self, title: str, key: tuple, line: str) -> str:
        if title not in self.rows:
            self.rows[title] = (key, line)
        return title


def _claim_stmt(st: _Statements, claim) -> str:
    title = esc_title(claim.local_id)
    return st.add(title, (0, _natural(claim.local_id)),
                  f"[{title}]: {esc(claim.title)} {meta(kind='claim')}".rstrip())


def _element_stmt(st: _Statements, el) -> str:
    title = esc_title(f"{el.claim.local_id} · {el.label}")
    text = el.description or el.label
    return st.add(title, (1, _natural(el.claim.local_id), el.order, el.id),
                  f"[{title}]: {esc(text)} {meta(kind='element', review=el.review_status)}".rstrip())


def _prop_stmt(st: _Statements, p) -> str:
    title = esc_title(p.local_id)
    party = rf.party_name(p.advanced_by) if p.advanced_by_id else None
    return st.add(title, (2, _natural(p.local_id)),
                  f"[{title}]: {esc(p.text)} "
                  f"{meta(kind='proposition', advanced_by=party, dispute=p.dispute_state, review=p.review_status)}")


def _use_stmt(st: _Statements, u, proceeding) -> str:
    a = u.anchor
    locator = rf.anchor_label(a)
    title = esc_title(f"Use {u.id} · {locator}")
    direction = u.get_direction_display().lower()
    words = f"Evidence use {u.id}: {locator}, v{a.version.number}, {direction} {u.target_label}."
    if u.proceeding_id == proceeding.id and u.explanation:
        words += f" {u.explanation}"
    return st.add(title, (3, u.id),
                  f"[{title}]: {esc(words)} {meta(kind='evidence use', passage=locator)}")


def _conclusion_stmt(st: _Statements, step) -> str:
    if step.conclusion_proposition_id:
        return _prop_stmt(st, step.conclusion_proposition)
    if step.conclusion_element_id:
        return _element_stmt(st, step.conclusion_element)
    return _claim_stmt(st, step.conclusion_claim)


def _source_words(rs) -> str:
    if rs.evidence_use_id:
        where = rf.anchor_label(rs.evidence_use.anchor)
    else:
        where = rf.anchor_label(rs.anchor)
    out = f"{where} ({rs.get_direction_display().lower()})"
    return out + (f": {_one_line(rs.explanation)}" if rs.explanation else "")


def _scope_slug(kind: str, value) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", f"{kind}-{value}").strip("-")


def _court_sections(proceeding: Proceeding, built: dict) -> list[str]:
    """Relief and court rulings as statements, with what they are linked to in comment lines (an import skips those)."""
    relief, rulings = court_rows.export_rows(proceeding, built)
    out: list[str] = []

    def linked(item: dict) -> str:
        note = f": {_one_line(item['note'])}" if item["note"] else ""
        return f"{_one_line(item['target']['label'])} (link {item['review_status']}){note}"

    if relief:
        out += ["", "# Relief sought", ""]
        for r in relief:
            row = r["row"]
            out.append(f"[{esc_title(row.local_id)}]: {esc(row.wording)} "
                       f"{meta(kind='relief sought', type=row.get_kind_display(), amount=court.amount_text(row), outcome=court.RELIEF_STATUS_WORDS[row.status])}")
            out += [f"// {row.local_id} is sought on: {_one_line(c)}" for c in r["claims"]]
            out += [f"// {row.local_id} {b['kind']} basis: {linked(b)}" for b in r["bases"]]
            if row.calculation.strip():
                out.append(f"// {row.local_id} is worked out as: {_one_line(row.calculation)}")
            out.append("")
    if rulings:
        out += ["", "# Findings and rulings made by the court", "",
                "// The statements below quote an order or reasons. Their links were made in this app, not by the court.",
                ""]
        for r in rulings:
            t = r["row"]
            name = f"Court ruling {t.id}"
            out.append(f"[{name}]: {esc(t.exact_text)} "
                       f"{meta(kind=court.RULING_WORDS[t.kind], source=court.where_text(t), scope=t.scope, context=court.context_text(t))}")
            out += [f"// {name} is linked to: {linked(x)}" for x in r["links"]]
            out.append("")
    return out


def export(proceeding: Proceeding, scope_kind: str, scope_value, *, now: dt.datetime | None = None) -> tuple[str, str]:
    """``(text, filename)`` for one proof scope; ``AnalysisError`` 404 for unknown, foreign or hidden scopes."""
    built = proof_services.build(proceeding, scope_kind, scope_value, challenges=True, depth=proof_services.MAX_DEPTH)
    r = rf.load(proceeding)
    expanded = sorted(
        (r.steps[n["record"]["id"]] for n in built["nodes"]
         if n["kind"] == "inference" and n["record"]["id"] in r.steps and not n["detail"].get("collapsed")),
        key=lambda s: _natural(s.local_id),
    )
    challenge_ids = sorted(n["record"]["id"] for n in built["nodes"] if n["kind"] == "challenge")
    challenges = [r.challenges[c] for c in challenge_ids if c in r.challenges]
    facts = [x for s in expanded for x in (s.conclusion_proposition, *(p.proposition for _g, p in r.premises(s)))]
    show_kept(([f for f in [*facts, *(c.by_proposition for c in challenges)] if f is not None], "advanced_by"))
    exported_ids = {s.id for s in expanded}
    pins: dict[int, list[PinpointUse]] = {}
    for pu in (PinpointUse.objects.filter(proceeding=proceeding, inference_id__in=exported_ids)
               .select_related("pinpoint__authority").order_by("id")):
        pins.setdefault(pu.inference_id, []).append(pu)

    st = _Statements()
    premise_titles: dict[int, str] = {}  # InferencePremise id -> statement title

    def premise_stmt(p) -> str:
        if p.proposition_id:
            return _prop_stmt(st, p.proposition)
        if p.evidence_use_id:
            return _use_stmt(st, p.evidence_use, proceeding)
        return _conclusion_stmt(st, r.steps[p.inference_id])

    args_out: list[str] = []
    for s in expanded:
        conclusion = _conclusion_stmt(st, s)
        lines = []
        for rs in s.sources.all():
            lines.append(f"// {s.local_id} cites: {_source_words(rs)}")
        for pu in pins.get(s.id, []):
            pin = pu.pinpoint
            auth = pin.authority
            name = _one_line(auth.citation or auth.style_of_cause)
            if auth.style_of_cause and auth.style_of_cause not in name:
                name = f"{_one_line(auth.style_of_cause)}, {name}"
            lines.append(f"// {s.local_id} authority: {name} {pin.label} ({pu.get_role_display().lower()})"
                         + (f": {_one_line(pin.proposition)}" if pin.proposition else ""))
        proponent = rf.party_name(s.proponent) if s.proponent_id else "Working step (analyst)"
        argument = _one_line(s.argument.title) if s.argument_id else None
        lines.append(f"<{s.local_id}>: {esc(s.reasoning)} "
                     f"{meta(proponent=proponent, argument=argument, review=s.review_status)}")
        lines.append("")
        n = 0
        rule = []
        for g in r.groups(s):
            nums = []
            for p in g.premises.all():
                n += 1
                nums.append(n)
                title = premise_stmt(p)
                premise_titles[p.id] = title
                extra = {"inference": r.steps[p.inference_id].local_id} if p.inference_id else {}
                lines.append(f"({n}) [{title}] "
                             f"{meta(group=g.label, group_kind=g.kind, note=p.note or None, **extra)}")
            rule.append(f"Group {esc_title(g.label)} {GROUP_WORDS.get(g.kind, g.kind)}: "
                        + GROUP_JOIN.get(g.kind, ", ").join(f"({x})" for x in nums))
        uses = [i for i in range(1, n + 1)]
        lines.append("--")
        lines.append(esc("; ".join(rule)) + f" {meta(uses=uses)}")
        lines.append("--")
        lines.append(f"({n + 1}) [{conclusion}]")
        args_out.append("\n".join(lines))

    chal_out: list[str] = []
    for c in challenges:
        target = r.steps[c.target_id]
        target_premise = None
        lines = [f"// Challenge {c.id} cites: {_source_words(rs)}" for rs in c.sources.all()]
        if c.target_premise_id:
            tp = next((p for _g, p in r.premises(target) if p.id == c.target_premise_id), None)
            if tp is not None:
                target_premise = premise_titles.get(tp.id) or premise_stmt(tp)
        name = rf.challenger_name(c)
        md = meta(kind=c.kind, target=target.local_id, target_premise=target_premise,
                  by=None if name == "a challenge" else name, review=c.review_status)
        lines.append(f"<Challenge {c.id}>: {esc(c.get_kind_display() + ': ' + c.reasoning)} {md}")
        if target_premise:
            lines.append(f"  -> [{target_premise}]")
        elif c.kind == InferenceChallenge.Kind.REBUTTAL:
            lines.append(f"  -> [{_conclusion_stmt(st, target)}]")
        else:
            lines.append(f"  _> <{target.local_id}>")
        chal_out.append("\n".join(lines))

    court_out = _court_sections(proceeding, built)

    scope = built["scope"]
    scope_label = f"{SCOPE_WORDS[scope['kind']]} {scope['local_id'] or scope['id']}"
    when = (now or timezone.now()).astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()
    head = [
        "===",
        f"title: {json.dumps(_one_line(proceeding.code + ' · ' + scope['label']), ensure_ascii=False)}",
        f"proceeding: {json.dumps(proceeding.code)}",
        f"scope: {json.dumps(scope_label)}",
        f"exported: {json.dumps(when)}",
        f"notice: {json.dumps(NOTICE)}",
        f"truncated: {'true' if built['truncated'] else 'false'}",
        "===",
        "",
        f"// {NOTICE}",
        "// Only reasoning visible in this proceeding at export time is included.",
        "// Premise groups: every premise carries {group, group_kind}. joint = jointly required (every premise of the",
        "// group is needed); alternative = any one of (one premise of the group is enough; Argdown has no construct",
        "// for this, so it is stated in the inference rule and the metadata instead of splitting the step);",
        "// context = background only, never needed. Groups combine with AND. A premise with {inference: ...}",
        "// relies on that reasoning step's conclusion. Importing this text only proposes suggestions for review.",
    ]
    body = ["", "# Statements", ""]
    body += ["\n\n".join(line for _t, (_k, line) in sorted(st.rows.items(), key=lambda kv: (kv[1][0], kv[0])))]
    body += ["", "# Reasoning steps", ""]
    body += ["\n\n".join(args_out)] if args_out else ["// No reasoning steps in this scope."]
    if chal_out:
        body += ["", "# Challenges", "", "\n\n".join(chal_out)]
    body += court_out
    text = "\n".join(head + body).rstrip() + "\n"
    filename = f"{proceeding.code}-{_scope_slug(scope_kind, scope_value)}.argdown"
    return text, filename
