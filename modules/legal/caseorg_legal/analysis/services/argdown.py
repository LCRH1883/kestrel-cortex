"""Argdown exchange: export reasoning as text, import only as suggestions.

The database stays the one authority for accepted reasoning. An export is a read-only snapshot of the visible proof
projection; an import never writes a reasoning step or a proposition: every parsed argument becomes a *proposed*
``GraphSuggestion`` (origin ``import``) that the user reviews in the suggestion queue like any other candidate.

Export (``export(proceeding, scope_kind, scope_value)``)
-------------------------------------------------------
Only what ``proof.build`` shows for the scope (which itself reads ``reasoning_flags.load``): a hidden step, source,
challenge or passage can never be written out. Layout, deterministic for the same records and export time::

    ===
    title: ...            # frontmatter: proceeding, scope, export time and the notice
    ===
    # Statements          # every statement the arguments use, defined once
    [A12]: <claim title>                      {kind: "claim"}
    [A12 · <element label>]: <description>    {kind: "element"}
    [P3]: <proposition text>                  {kind: "proposition", ...}
    [Use 12 · EV-0042 p. 5]: <passage locator, direction, explanation>  {kind: "evidence use"}
    # Reasoning steps     # one Argdown argument per InferenceStep
    // I1 cites: ...      # cited sources and authority pinpoints as comment lines
    <I1>: <reasoning> {...}

    (1) [P1] {group: "A", group_kind: "joint"}
    (2) [P2] {group: "A", group_kind: "joint"}
    --
    Group A jointly required: (1) and (2) {uses: [1, 2]}
    --
    (3) [A12 · <element label>]
    # Challenges          # one argument per challenge, with its attack relation
    <Challenge 7>: Contrary premise: <reasoning> {...}
      -> [P2]             # premise / conclusion challenges attack the statement
      _> <I2>             # undercutting and competing-cause challenges undercut the step's inference

Premise groups. Argdown has no construct for "any one of these premises is enough". Rather than splitting a step
into one argument per alternative (which multiplies with every alternative group and would make several arguments
out of one recorded step), each step stays ONE Argdown argument; every premise carries ``{group, group_kind}``
metadata (``joint`` = jointly required, ``alternative`` = any one of, ``context`` = background, never needed) and the
inference rule line says the same in words. Groups combine with AND. A chained step appears as a premise that
references the earlier step's conclusion statement, with ``{inference: "I1"}`` metadata.

Import (``import_text(proceeding, user, text, dry_run=False)``)
--------------------------------------------------------------
A documented subset is understood; every other line is reported as "not understood" and nothing is guessed:

- frontmatter (``===`` block on the first line), blank lines, headings (``# ...``), ``//`` comment lines,
  ``/* ... */`` and ``<!-- ... -->`` comment blocks: skipped;
- statement definitions and references at the start of a line: ``[Title]: text {metadata}``, ``[Title]``;
- argument definitions and references: ``<Title>: description {metadata}``, ``<Title>``;
- premise-conclusion structures directly under an argument line (or on their own): numbered lines ``(1) ...``
  and inference lines (``----``, an ``--`` / ``--`` block, or ``-- text --``), each inference line followed by
  exactly one numbered conclusion. Several inference lines make a chain with intermediate conclusions; the
  structure ends with its final conclusion. An inference line may carry ``{uses: [1, 3]}`` (statement numbers
  above it); without it an inference uses the statements since the previous inference line, including the previous
  inference's conclusion (for the first inference: every statement above it);
- support / attack / undercut relations on indented lines: ``+ - _ <+ <- <_ +> -> _>`` followed by
  ``[Title]`` or ``<Title>`` (optionally ``: text``).

Mapping: every inference line -> one ``inference`` candidate, so an argument with one inference line is one
candidate and a chain of N inference lines is N candidates, proposed in order:

- a statement titled ``P3`` -> ``prop:P3``; ``I1`` (premise) or ``{inference: "I1"}`` metadata -> ``inference:I1``;
  a claim's local id (``A12``) -> ``claim:A12``; ``<claim> · <element label>`` matching exactly -> that element;
  ``Use 12 ...`` (premise) -> ``use:12``. References are resolved by ``suggestions.propose`` against what is
  visible now; an unknown or hidden one becomes a stored problem with the same generic message;
- any other statement is NEW: a separate ``proposition`` candidate is proposed for its text (one per distinct
  text, intermediate conclusions included), and the step refers to it with the placeholder ``prop:<its SG id>``;
- chains: a premise that is the conclusion of an earlier inference of the same argument refers to that inference's
  own candidate with the placeholder ``inference:<its SG id>`` (a premise of kind ``inference``, the payload's
  existing form for chained steps: "relies on that step's conclusion"). The earlier step concludes the
  intermediate statement itself (``prop:P3``, an element or claim, or ``prop:<SG id>`` when it is new). A later
  step whose earlier step could not be proposed is not proposed either and is reported;
- a placeholder is a stored problem (so the step cannot be accepted) until the suggestion it names is accepted:
  ``suggestions.review`` then replaces it in every open suggestion of the proceeding by the created record's
  reference (``prop:P9`` / ``inference:I7``), re-validates that suggestion and records the replacement in its
  history; nothing is accepted automatically. In a dry run, steps and statements not yet proposed read
  ``SG-new-...``;
- premise groups come from ``{group, group_kind}`` metadata when present, else one jointly required group "A";
- attack, undercut and support relations touching an imported argument (or one of its statements) become plain
  notes in the ``unresolved_questions`` of the argument's final step (no challenge candidate kind exists); a
  relation touching no imported argument is reported as not understood; a numbered statement no inference uses is
  noted there too;
- idempotency key ``argdown:arg:<sha256 of the argument's text>`` for an argument with one inference line,
  ``argdown:arg:<sha256>:<n>`` for the n-th inference of a chain (and ``argdown:stmt:<sha256 of the text>`` for
  new propositions): importing the same text twice proposes nothing new.

Limits: 200 KB of text, 100 arguments and 100 reasoning steps (each inference line of a chain counts) per import.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from django.db import transaction

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.review import policy

from ..models import GraphSuggestion, LegalElement, PremiseGroup
from . import suggestions as svc
from .common import AnalysisError

# Moved to modules of their own; still imported from here.
from .argdown_text import (  # noqa: F401
    _ESCAPE,
    GROUP_JOIN,
    GROUP_WORDS,
    NOTICE,
    SCOPE_WORDS,
    _one_line,
    esc,
    esc_title,
    meta,
    unesc,
)
from .argdown_export import (  # noqa: F401
    _Statements,
    _claim_stmt,
    _conclusion_stmt,
    _court_sections,
    _element_stmt,
    _natural,
    _prop_stmt,
    _scope_slug,
    _source_words,
    _use_stmt,
    export,
)
from .argdown_parse import (  # noqa: F401
    _ATITLE,
    _TITLE,
    OUTGOING,
    RE_ARG,
    RE_COLLAPSED,
    RE_HEADING,
    RE_INLINE_RULE,
    RE_ITEM,
    RE_META,
    RE_PAIR,
    RE_REL,
    RE_STMT,
    REL_KIND,
    Arg,
    Parsed,
    Rule,
    Stmt,
    _indent,
    _node,
    _split_meta,
    _strip_trailing_comment,
    parse,
    parse_meta,
)

MAX_BYTES = 200 * 1024
MAX_ARGUMENTS = 100
MAX_NEW_STATEMENTS = 300


# ================================================================== import: mapping

RE_PROP = re.compile(r"^P\d+$")
RE_STEP = re.compile(r"^I\d+$")
RE_USE = re.compile(r"^Use (\d+)\b")


@dataclass
class _Ref:
    kind: str  # prop | inference | claim | element | use | new | step (an earlier inference of the same chain)
    id: str = ""
    text: str = ""
    title: str = ""


class _Matcher:
    def __init__(self, proceeding: Proceeding, parsed: Parsed):
        self.claims = {c.local_id: c for c in ClaimIssue.objects.filter(proceeding=proceeding)}
        self.elements: dict[tuple[str, str], LegalElement] = {}
        for e in LegalElement.objects.filter(claim__proceeding=proceeding).select_related("claim").order_by("id"):
            self.elements.setdefault((e.claim.local_id, _one_line(e.label)), e)
        self.parsed = parsed
        # Statement title -> local id of an imported argument named like a step (I3) that concludes it.
        self.concluded_by: dict[str, str] = {}
        for a in parsed.arguments:
            if a.conclusion is not None and a.conclusion.title and RE_STEP.match(a.title):
                self.concluded_by.setdefault(a.conclusion.title, a.title)

    def statement(self, st: Stmt) -> _Ref:
        text = st.text or (self.parsed.statements.get(st.title, "") if st.title else "")
        inf = st.meta.get("inference")
        if isinstance(inf, str) and RE_STEP.match(inf.strip()):
            return _Ref("inference", inf.strip(), title=st.title or "")
        t = st.title
        if t is None:
            return _Ref("new", text=text)
        if RE_PROP.match(t):
            return _Ref("prop", t, title=t)
        if RE_STEP.match(t):
            return _Ref("inference", t, title=t)
        if t in self.claims:
            return _Ref("claim", t, title=t)
        if " · " in t:
            claim, _, label = t.partition(" · ")
            el = self.elements.get((claim.strip(), _one_line(label)))
            if el is not None:
                return _Ref("element", str(el.id), title=t)
        m = RE_USE.match(t)
        if m:
            return _Ref("use", m.group(1), title=t)
        return _Ref("new", text=text or t, title=t)


def _hash(parts: list[str]) -> str:
    return hashlib.sha256("\n".join(_one_line(x) for x in parts).encode()).hexdigest()[:40]


def _clip(text: str, n: int) -> str:
    text = _one_line(text)
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _label(st: Stmt) -> str:
    return f"[{st.title}]" if st.title else f'"{_clip(st.text, 60)}"'


def _attach_relations(parsed: Parsed) -> None:
    by_title = {a.title: a for a in parsed.arguments}
    uses: dict[str, list[Arg]] = {}
    for a in parsed.arguments:
        for st in a.items:
            if st.title:
                if a not in uses.setdefault(st.title, []):
                    uses[st.title].append(a)

    def name(node):
        kind, title = node
        return f"[{title}]" if kind == "stmt" else f"<{title}>"

    def described(node) -> str:
        kind, title = node
        text = (parsed.statements if kind == "stmt" else parsed.arg_desc).get(title, "")
        return f"{name(node)} ({_clip(text, 200)})" if text else name(node)

    verbs = {"support": "supports", "attack": "attacks", "undercut": "undercuts the reasoning of"}
    for kind, src, dst, line, raw in parsed.relations:
        note = f"Imported note (line {line}): {described(src)} {verbs[kind]} {name(dst)}."
        targets: list[Arg] = []
        for node in (dst, src):
            k, title = node
            if k == "arg":
                found = [by_title[title]] if title in by_title else []
            else:
                found = uses.get(title, [])
            for a in found:
                if a not in targets:
                    targets.append(a)
        if not targets:
            parsed.bad(line, raw, "This relation touches no imported argument, so nothing was proposed for it. "
                                  "Write it as an argument with premises and a conclusion.")
            continue
        for a in targets:
            if note not in a.notes:
                a.notes.append(note)


@dataclass
class _Step:
    """One inference of an argument: becomes one ``inference`` candidate."""

    arg: Arg
    k: int  # 0-based position in the chain
    n: int  # inferences in the argument
    concl: _Ref
    concl_st: Stmt
    groups: dict[str, tuple[str, list[tuple[_Ref, Stmt]]]]
    questions: list[str]

    @property
    def chained(self) -> bool:
        return self.n > 1

    @property
    def rule(self) -> Rule:
        return self.arg.rules[self.k]

    @property
    def line(self) -> int:
        return self.rule.line if self.chained else self.arg.line

    @property
    def title(self) -> str:
        where = f" (inference {self.k + 1} of {self.n})" if self.chained else ""
        return f"Reasoning step <{_clip(self.arg.title, 80)}>{where} → {_label(self.concl_st)}"


def _premise_items(a: Arg, k: int) -> list[int]:
    """Indexes (into ``a.items``) of the statements inference ``k`` uses: its ``uses`` list, else the statements
    since the previous inference's conclusion (that conclusion included)."""
    rule = a.rules[k]
    if rule.uses is not None:
        return [i for i, st in enumerate(a.items[: rule.at]) if st.num in rule.uses]
    start = a.rules[k - 1].at if k > 0 else 0
    return list(range(start, rule.at))


def _plan(a: Arg, matcher: _Matcher) -> list[_Step] | tuple[int, str, str]:
    """The steps of one argument, or ``(line, text, reason)`` when the argument cannot be imported."""
    concluded = {r.at: k for k, r in enumerate(a.rules)}  # item index -> inference whose conclusion it is
    used: set[int] = set()
    steps: list[_Step] = []
    n = len(a.rules)
    for k, rule in enumerate(a.rules):
        questions: list[str] = []
        concl_st = a.items[rule.at]
        where = f"<{a.title}>" + (f", inference {k + 1} of {n}" if n > 1 else "")
        concl = matcher.statement(concl_st)
        if concl.kind in ("use", "inference"):
            return (concl_st.line, f"{_label(concl_st)} in {where}",
                    "A conclusion must be a proposition, a legal element or a claim.")
        groups: dict[str, tuple[str, list]] = {}
        for idx in _premise_items(a, k):
            used.add(idx)
            st = a.items[idx]
            if idx in concluded:
                ref = _Ref("step", str(concluded[idx]), title=st.title or "")
            else:
                ref = matcher.statement(st)
                if ref.kind in ("claim", "element"):
                    step = matcher.concluded_by.get(st.title or "")
                    if step and step != a.title:
                        ref = _Ref("inference", step, title=st.title or "")
                    else:
                        questions.append(f"Premise {_label(st)} is a claim or legal element, which cannot be a "
                                         "premise; it was left out. Name the reasoning step or proposition it "
                                         "stands for.")
                        continue
            label = str(st.meta.get("group") or "A").strip()[:40] or "A"
            kind = str(st.meta.get("group_kind") or "joint").strip()
            if kind not in PremiseGroup.Kind.values:
                questions.append(f"Premise {_label(st)}: group kind '{_clip(kind, 40)}' is not understood; "
                                 "it was treated as jointly required.")
                kind = "joint"
            groups.setdefault(label, (kind, []))[1].append((ref, st))
        if not groups:
            return (rule.line if n > 1 else a.line, where,
                    "No premise of this argument can be used in a reasoning step.")
        if len(groups) > svc.MAX_GROUPS or any(len(g[1]) > svc.MAX_PREMISES for g in groups.values()):
            return (rule.line if n > 1 else a.line, where,
                    f"A reasoning step takes at most {svc.MAX_GROUPS} premise groups of {svc.MAX_PREMISES} premises.")
        refs = [r for g in groups.values() for r, _ in g[1]]
        if concl.kind == "prop" and any(r.kind == "prop" and r.id == concl.id for r in refs):
            return (rule.line if n > 1 else a.line, where, "The conclusion is also one of the premises.")
        if concl.kind == "new" and any(r.kind == "new" and _one_line(r.text) == _one_line(concl.text) for r in refs):
            return (rule.line if n > 1 else a.line, where, "The conclusion is also one of the premises.")
        steps.append(_Step(a, k, n, concl, concl_st, groups, questions))
    unused = [st for i, st in enumerate(a.items[:-1]) if i not in used]
    for st in unused:
        steps[-1].questions.append(f"Statement ({st.num}) {_label(st)} is not used by any inference of <{a.title}>; "
                                   "it was left out.")
    return steps


def import_text(proceeding: Proceeding, user, text, *, dry_run: bool = False) -> dict:
    """Parse Argdown and propose suggestions (or, with ``dry_run``, only say what would be proposed)."""
    if not isinstance(text, str) or not text.strip():
        raise AnalysisError("Paste Argdown text or choose a file.", 400, "invalid")
    if re.search(r"[\x00\ud800-\udfff]", text):
        raise AnalysisError("The text contains unreadable characters. Save a copy as UTF-8.", 400, "invalid")
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise AnalysisError("Argdown imports are limited to 200 KB of text.", 400, "too_large")
    parsed = parse(text)
    defined_args = len(parsed.arguments)
    if defined_args > MAX_ARGUMENTS:
        raise AnalysisError(f"Argdown imports are limited to {MAX_ARGUMENTS} arguments; this text has "
                            f"{defined_args}.", 400, "too_many")
    inferences = sum(len(a.rules) for a in parsed.arguments)
    if inferences > MAX_ARGUMENTS:
        raise AnalysisError(f"Argdown imports are limited to {MAX_ARGUMENTS} reasoning steps (each inference line "
                            f"of a chain counts as one); this text has {inferences}.", 400, "too_many")
    _attach_relations(parsed)
    matcher = _Matcher(proceeding, parsed)

    plans: list[_Step] = []
    new_texts: list[str] = []
    first_line: dict[str, int] = {}
    for a in parsed.arguments:
        steps = _plan(a, matcher)
        if isinstance(steps, tuple):
            parsed.bad(*steps)
            continue
        steps[-1].questions.extend(a.notes)
        for step in steps:
            for ref, st in [(step.concl, step.concl_st), *(x for g in step.groups.values() for x in g[1])]:
                if ref.kind == "new":
                    t = _one_line(ref.text)
                    if t not in new_texts:
                        new_texts.append(t)
                    first_line.setdefault(t, st.line)
        plans.extend(steps)

    new_texts.sort(key=lambda t: first_line[t])  # in the order they appear in the text
    if len(new_texts) > MAX_NEW_STATEMENTS:
        raise AnalysisError(f"This text introduces more than {MAX_NEW_STATEMENTS} new statements; import it in parts.",
                            400, "too_many")

    proposed: list[dict] = []
    placeholder: dict[str, str] = {}
    step_sg: dict[tuple[int, int], str | None] = {}  # (id(arg), k) -> SG id of that step's suggestion

    def submit(candidate: dict, title: str, line: int) -> str | None:
        """Propose (or validate) one candidate; returns its SG id (None in a dry run or when refused)."""
        try:
            if dry_run:
                v = svc.validate(proceeding, user, candidate, destination=policy.UI)
                existing = GraphSuggestion.objects.filter(
                    proceeding=proceeding, idempotency_key=candidate["idempotency_key"]).first()
                proposed.append({"local_id": existing.local_id if existing else None, "kind": candidate["kind"],
                                 "title": title, "citations_ok": v.citations_ok, "problems": v.problems,
                                 "created": False, "exists": existing is not None, "line": line})
                return existing.local_id if existing else None
            s, created = svc.propose(proceeding, user, candidate, origin=GraphSuggestion.Origin.IMPORT,
                                     destination=policy.UI)
        except AnalysisError as exc:
            parsed.bad(line, title, str(exc))
            return None
        proposed.append({"local_id": s.local_id, "kind": s.kind, "title": title, "citations_ok": s.citations_ok,
                         "problems": s.problems, "created": created, "exists": not created, "line": line})
        return s.local_id

    class _Skip(Exception):
        pass

    with transaction.atomic():
        for i, t in enumerate(new_texts):
            sg = submit({
                "kind": "proposition", "payload": {"text": t[: svc.CAP_TEXT]},
                "rationale": f"New statement in an Argdown import. {NOTICE.replace('Exported from', 'From')}",
                "idempotency_key": f"argdown:stmt:{_hash([t])}",
            }, f"New proposition: {_clip(t, 120)}", first_line.get(t, 0))
            placeholder[t] = f"SG-new-{i + 1}" if sg is None else sg

        def ref_obj(step: _Step, ref: _Ref, questions: list[str], label: str, note: str = "") -> dict:
            if ref.kind == "new":
                ph = placeholder[_one_line(ref.text)]
                if ph.startswith("SG-new"):
                    q = (f"{label} is a new statement, proposed separately as a new proposition. Accept that "
                         "proposition, then choose it here.")
                else:
                    q = (f"{label} is a new statement, proposed separately as {ph}. This step refers to it as "
                         f"prop:{ph} until {ph} is accepted; the reference is then replaced by the new "
                         "proposition's.")
                out = {"kind": "prop", "id": ph}
            elif ref.kind == "step":
                j = int(ref.id)
                ph = step_sg.get((id(step.arg), j))
                if ph is None:
                    if not dry_run:
                        raise _Skip(f"It uses the conclusion of inference {j + 1} of this argument, which was not "
                                    "proposed.")
                    ph = f"SG-new-step-{j + 1}"
                    q = (f"{label} is the conclusion of inference {j + 1} of this argument, proposed as its own "
                         "reasoning step. Accept that step, then choose it here.")
                else:
                    q = (f"{label} is the conclusion of inference {j + 1} of this argument, proposed as {ph}. This "
                         f"step refers to it as inference:{ph} until {ph} is accepted; the reference is then "
                         "replaced by the new reasoning step's.")
                out = {"kind": "inference", "id": ph}
            else:
                q = ""
                out = {"kind": ref.kind, "id": ref.id}
            if q and q not in questions:
                questions.append(q)
            if note:
                out["note"] = note[:500]
            return out

        for step in plans:
            a = step.arg
            qs = list(step.questions)
            try:
                conclusion = ref_obj(step, step.concl, qs, f"Conclusion {_label(step.concl_st)}")
                payload_groups = []
                for label, (kind, rows) in step.groups.items():
                    premises = []
                    for ref, st in rows:
                        note = st.meta.get("note") if isinstance(st.meta.get("note"), str) else ""
                        premises.append(ref_obj(step, ref, qs, f"Premise {_label(st)}", note))
                    payload_groups.append({"label": label, "kind": kind, "premises": premises})
            except _Skip as exc:
                step_sg[(id(a), step.k)] = None
                parsed.bad(step.line, step.title, str(exc))
                continue
            key = f"argdown:arg:{_hash(a.source)}"
            if step.chained:
                n_of = f"inference {step.k + 1} of {step.n}"
                reasoning = (step.rule.text or (f"{a.description} ({n_of})" if a.description else "")
                             or f"Imported from Argdown argument <{a.title}>, {n_of}.")
                rationale = (f"Imported from Argdown argument <{_clip(a.title, 120)}> (line {a.line}), {n_of} "
                             f"(line {step.rule.line}).")
                key += f":{step.k + 1}"
            else:
                reasoning = a.description or step.rule.text or f"Imported from Argdown argument <{a.title}>."
                rationale = f"Imported from Argdown argument <{_clip(a.title, 120)}> (line {a.line})."
            if step.rule.text:
                rationale += f" Inference rule as written: {_clip(step.rule.text, 500)}"
            candidate = {
                "kind": "inference",
                "payload": {"conclusion": conclusion, "groups": payload_groups,
                            "reasoning": reasoning[: svc.CAP_TEXT]},
                "rationale": rationale,
                "unresolved_questions": [_clip(q, svc.CAP_QUESTION) for q in qs][: svc.MAX_QUESTIONS],
                "idempotency_key": key,
            }
            step_sg[(id(a), step.k)] = submit(candidate, step.title, step.line)
        if dry_run:
            transaction.set_rollback(True)

    return {
        "dry_run": bool(dry_run),
        "proposed": proposed,
        "not_understood": sorted(parsed.not_understood, key=lambda x: x["line"]),
        "notice": "Imported Argdown only proposes suggestions for review. Nothing is added to the working analysis "
                  "until you accept it.",
    }
