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

import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from caseorg_legal.authorities.models import PinpointUse
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.review import policy

from ..models import GraphSuggestion, InferenceChallenge, LegalElement, PremiseGroup
from . import proof as proof_services
from . import reasoning_flags as rf
from . import suggestions as svc
from .common import AnalysisError

NOTICE = "Exported from the private working analysis; not evidence and not a finding."
MAX_BYTES = 200 * 1024
MAX_ARGUMENTS = 100
MAX_NEW_STATEMENTS = 300
GROUP_WORDS = {"joint": "jointly required", "alternative": "any one of", "context": "context only, not needed"}
GROUP_JOIN = {"joint": " and ", "alternative": " or ", "context": ", "}
SCOPE_WORDS = {"argument": "argument", "claim": "claim", "element": "element", "inference": "reasoning step"}


# ================================================================== text helpers

_ESCAPE = re.compile(r"([\\\[\]<>{}#@])")


def _one_line(text: str) -> str:
    return " ".join((text or "").split())


def esc(text: str) -> str:
    """Statement or argument text on one line, with Argdown's special characters backslash-escaped."""
    out = _ESCAPE.sub(r"\\\1", _one_line(text))
    return out.replace("//", "/\\/").replace("/*", "/\\*")


def esc_title(text: str) -> str:
    """A title inside [...] or <...>: one line, no brackets."""
    t = _one_line(text).translate(str.maketrans({"[": "(", "]": ")", "<": "(", ">": ")", "{": "(", "}": ")"}))
    return t.replace("\\", "/")


def unesc(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def meta(**pairs) -> str:
    """Inline YAML metadata ``{key: "value", ...}`` (JSON strings are valid YAML); empty values are left out."""
    parts = []
    for k, v in pairs.items():
        if v is None or v == "" or v == []:
            continue
        if isinstance(v, bool):
            val = "true" if v else "false"
        elif isinstance(v, (int, float)):
            val = str(v)
        elif isinstance(v, list):
            val = "[" + ", ".join(str(x) for x in v) + "]"
        else:
            clean = _one_line(str(v)).translate(str.maketrans({"{": "(", "}": ")"}))
            val = json.dumps(clean, ensure_ascii=False)
        parts.append(f"{k}: {val}")
    return "{" + ", ".join(parts) + "}" if parts else ""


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
    text = "\n".join(head + body).rstrip() + "\n"
    filename = f"{proceeding.code}-{_scope_slug(scope_kind, scope_value)}.argdown"
    return text, filename


# ================================================================== import: parsing


@dataclass
class Stmt:
    title: str | None
    text: str
    meta: dict
    line: int
    num: int = 0  # the number written in front of it, ``(3)``


@dataclass
class Rule:
    """One inference line of a premise-conclusion structure."""

    line: int
    text: str = ""
    uses: list[int] | None = None  # statement numbers from ``{uses: [...]}``, else None
    at: int = 0  # how many numbered statements come before it; the next one is its conclusion


@dataclass
class Arg:
    title: str
    line: int
    description: str = ""
    items: list[Stmt] = field(default_factory=list)  # every numbered statement, in order
    rules: list[Rule] = field(default_factory=list)
    source: list[str] = field(default_factory=list)  # raw lines for the idempotency hash
    notes: list[str] = field(default_factory=list)

    @property
    def premises(self) -> list[Stmt]:
        """The statements before the first inference line."""
        return self.items[: self.rules[0].at] if self.rules else list(self.items)

    @property
    def conclusion(self) -> Stmt | None:
        """The final conclusion (the statement after the last inference line)."""
        return self.items[-1] if self.rules and len(self.items) > self.rules[-1].at else None

    @property
    def rule(self) -> str:
        return self.rules[-1].text if self.rules else ""

    def conclusion_of(self, k: int) -> Stmt:
        return self.items[self.rules[k].at]


@dataclass
class Parsed:
    statements: dict[str, str] = field(default_factory=dict)  # title -> text (first definition)
    arg_desc: dict[str, str] = field(default_factory=dict)
    arguments: list[Arg] = field(default_factory=list)  # with a premise-conclusion structure
    relations: list[tuple[str, tuple[str, str], tuple[str, str], int, str]] = field(default_factory=list)
    not_understood: list[dict] = field(default_factory=list)

    def bad(self, line: int, text: str, reason: str) -> None:
        self.not_understood.append({"line": line, "text": text[:300], "reason": reason})


_TITLE = r"((?:\\.|[^\]\\])+)"
_ATITLE = r"((?:\\.|[^>\\])+)"
RE_STMT = re.compile(r"^\[" + _TITLE + r"\](?::\s*(.*))?$")
RE_ARG = re.compile(r"^<" + _ATITLE + r">(?::\s*(.*))?$")
RE_ITEM = re.compile(r"^\((\d+)\)\s*(.*)$")
RE_REL = re.compile(r"^(<\+|<-|<_|\+>|->|_>|\+|-|_)\s+(.+)$")
RE_META = re.compile(r"\s*(?<!\\)\{([^{}]*)\}\s*$")
RE_PAIR = re.compile(r"([A-Za-z_][\w-]*)\s*:\s*(\"(?:\\.|[^\"\\])*\"|'[^']*'|\[[^\]]*\]|[^,]+)")
RE_HEADING = re.compile(r"^#{1,6}\s")
RE_COLLAPSED = re.compile(r"^-{4,}\s*$")
RE_INLINE_RULE = re.compile(r"^--\s*(.+?)\s*--\s*$")

REL_KIND = {"+": "support", "<+": "support", "+>": "support", "-": "attack", "<-": "attack", "->": "attack",
            "_": "undercut", "<_": "undercut", "_>": "undercut"}
OUTGOING = {"+>", "->", "_>"}


def parse_meta(raw: str) -> dict:
    out = {}
    for k, v in RE_PAIR.findall(raw):
        v = v.strip()
        if v.startswith('"'):
            try:
                v = json.loads(v)
            except ValueError:
                v = v.strip('"')
        elif v.startswith("'"):
            v = v.strip("'")
        out[k] = v
    return out


def _split_meta(text: str) -> tuple[str, dict]:
    m = RE_META.search(text)
    if not m:
        return text.strip(), {}
    return text[: m.start()].strip(), parse_meta(m.group(1))


def _strip_trailing_comment(text: str) -> str:
    m = re.search(r"\s//\s.*$", text)
    return text[: m.start()] if m else text


def _node(text: str) -> tuple[str, str, str] | None:
    """``[Title]: text`` / ``<Title>: text`` -> (kind, title, text)."""
    body, _m = _split_meta(text)
    m = RE_STMT.match(body)
    if m:
        return "stmt", unesc(m.group(1)).strip(), unesc(m.group(2) or "").strip()
    m = RE_ARG.match(body)
    if m:
        return "arg", unesc(m.group(1)).strip(), unesc(m.group(2) or "").strip()
    return None


def _indent(raw: str) -> int:
    n = 0
    for ch in raw:
        if ch == " ":
            n += 1
        elif ch == "\t":
            n += 4
        else:
            break
    return n


def parse(text: str) -> Parsed:
    out = Parsed()
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    i = 0
    n = len(lines)
    # Frontmatter on the first line.
    if lines and lines[0].strip() == "===":
        j = 1
        while j < n and lines[j].strip() != "===":
            j += 1
        if j < n:
            i = j + 1
        else:
            out.bad(1, lines[0], "The frontmatter block is not closed with '==='.")
            i = n

    stack: list[tuple[int, tuple[str, str]]] = []  # (indent, (kind, title)) for relations
    last_arg: tuple[str, int, str, list[str]] | None = None  # (title, line, description, raw) just above
    pcs: Arg | None = None
    pcs_bad = False

    def close_pcs():
        nonlocal pcs, pcs_bad
        if pcs is None:
            return
        if pcs_bad:
            pass  # already reported line by line
        elif not pcs.rules or pcs.rules[0].at == 0 or pcs.conclusion is None or len(pcs.items) != pcs.rules[-1].at + 1:
            out.bad(pcs.line, "\n".join(pcs.source)[:300],
                    "A premise-conclusion structure needs numbered premises, an inference line before each "
                    "conclusion, and ends with its final conclusion.")
        else:
            out.arguments.append(pcs)
        pcs, pcs_bad = None, False

    def rule_meta(text: str) -> tuple[str, list[int] | None]:
        body, md = _split_meta(text)
        uses = md.get("uses")
        if uses is None:
            return body, None
        return body, [int(x) for x in re.findall(r"\d+", str(uses))]

    while i < n:
        raw = lines[i]
        lineno = i + 1
        i += 1
        s = raw.strip()
        if not s:
            continue
        # Comments.
        if s.startswith("//"):
            continue
        for start, end in (("/*", "*/"), ("<!--", "-->")):
            if s.startswith(start):
                if end in s[len(start):]:
                    s = ""
                else:
                    while i < n and end not in lines[i]:
                        i += 1
                    i += 1
                    s = ""
                break
        if not s:
            continue
        s = _strip_trailing_comment(s)
        ind = _indent(raw)

        # Premise-conclusion structure lines.
        item = RE_ITEM.match(s)
        is_rule = RE_COLLAPSED.match(s) or s == "--" or RE_INLINE_RULE.match(s)
        if item or (is_rule and pcs is not None):
            if pcs is None:
                if last_arg is not None:
                    title, aline, desc, raw_lines = last_arg
                    pcs = Arg(title=title, line=aline, description=desc, source=list(raw_lines))
                else:
                    pcs = Arg(title=f"Argument at line {lineno}", line=lineno)
            last_arg = None
            stack = []
            pcs.source.append(s)
            if pcs_bad:
                continue
            if is_rule:
                awaiting = bool(pcs.rules) and len(pcs.items) == pcs.rules[-1].at
                if not pcs.items or awaiting:
                    pcs_bad = True
                    out.bad(lineno, s, "An inference line must come after premises and be followed by its "
                                       "conclusion.")
                    continue
                rule = Rule(line=lineno, at=len(pcs.items))
                if s == "--":
                    block = []
                    while i < n and lines[i].strip() != "--":
                        block.append(lines[i].strip())
                        pcs.source.append(lines[i].strip())
                        i += 1
                    if i >= n:
                        pcs_bad = True
                        out.bad(lineno, s, "The inference block is not closed with '--'.")
                        continue
                    pcs.source.append("--")
                    i += 1
                    rule.text, rule.uses = rule_meta(" ".join(block))
                elif not RE_COLLAPSED.match(s):
                    rule.text, rule.uses = rule_meta(RE_INLINE_RULE.match(s).group(1))
                if rule.uses is not None:
                    known = {x.num for x in pcs.items}
                    if not rule.uses or any(u not in known for u in rule.uses):
                        pcs_bad = True
                        out.bad(lineno, s, "'uses' must list numbers of statements above this inference line.")
                        continue
                pcs.rules.append(rule)
                continue
            body = item.group(2).strip()
            text, md = _split_meta(body)
            m = RE_STMT.match(text)
            if m:
                st = Stmt(unesc(m.group(1)).strip(), unesc(m.group(2) or "").strip(), md, lineno)
                if st.text and st.title not in out.statements:
                    out.statements[st.title] = st.text
            elif text and not text.startswith("<"):
                st = Stmt(None, unesc(text), md, lineno)
            else:
                pcs_bad = True
                out.bad(lineno, s, "A premise or conclusion must be a statement: [Title], [Title]: text or plain text.")
                continue
            st.num = int(item.group(1))
            if any(x.num == st.num for x in pcs.items):
                pcs_bad = True
                out.bad(lineno, s, f"Statement number ({st.num}) is used twice in this premise-conclusion structure.")
                continue
            stack = [(ind, ("stmt", st.title))] if st.title else []
            pcs.items.append(st)
            continue
        rel = RE_REL.match(s)
        if not (rel and ind > 0):
            close_pcs()  # relations indented under a premise or conclusion keep the structure open
        if pcs is None and is_rule:
            out.bad(lineno, s, "An inference line outside a premise-conclusion structure.")
            continue

        if RE_HEADING.match(s) and ind == 0:
            stack, last_arg = [], None
            continue

        # Relations (indented).
        if rel and ind > 0:
            last_arg = None
            target = _node(rel.group(2).strip())
            while stack and stack[-1][0] >= ind:
                stack.pop()
            if target is None or not stack:
                out.bad(lineno, s, "A relation needs a statement or argument above it and [Title] or <Title> after "
                                   "the relation symbol.")
                continue
            kind, title, ttext = target
            if ttext:
                (out.statements if kind == "stmt" else out.arg_desc).setdefault(title, ttext)
            parent = stack[-1][1]
            sym = rel.group(1)
            src, dst = ((parent, (kind, title)) if sym in OUTGOING else ((kind, title), parent))
            out.relations.append((REL_KIND[sym], src, dst, lineno, s))
            stack.append((ind, (kind, title)))
            continue

        node = _node(s)
        if node is not None and ind == 0:
            kind, title, ttext = node
            if kind == "stmt":
                if ttext:
                    out.statements.setdefault(title, ttext)
                last_arg = None
            else:
                if ttext:
                    out.arg_desc.setdefault(title, ttext)
                last_arg = (title, lineno, ttext, [s])
            stack = [(0, (kind, title))]
            continue
        last_arg = None
        out.bad(lineno, s, "Not part of the imported Argdown subset (statements, arguments, premise-conclusion "
                           "structures, support and attack relations).")
    close_pcs()
    for a in out.arguments:
        if not a.description:
            a.description = out.arg_desc.get(a.title, "")
    return out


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
