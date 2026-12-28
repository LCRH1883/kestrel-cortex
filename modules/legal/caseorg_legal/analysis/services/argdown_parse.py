"""Argdown import, first half: reading the text into statements, arguments and relations."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .argdown_text import unesc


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
RE_META = re.compile(r"(?<!\\)\{([^{}]*)\}\s*$")
RE_PAIR = re.compile(r"([A-Za-z_][\w-]*)\s*:\s*(\"(?:\\.|[^\"\\])*\"|'[^']*'|\[[^\]]*\]|[^,]+)")
RE_HEADING = re.compile(r"^#{1,6}\s")
RE_COLLAPSED = re.compile(r"^-{4,}\s*$")
RE_INLINE_RULE = re.compile(r"^--\s*(.+?)\s*--\s*$")
_USES = re.compile(r"\[\s*[0-9]{1,9}(?:\s*,\s*[0-9]{1,9})*\s*\]")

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


def _rule_meta(text: str) -> tuple[str, list[int] | None]:
    """None means implicit premises. An invalid explicit selection must never become implicit."""
    match = RE_META.search(text)
    if not match:
        return text, [] if re.search(r"(?<!\\)\{\s*uses\b", text) else None
    body, fields = text[:match.start()].strip(), match[1]
    uses = None
    pos = 0
    for pair in RE_PAIR.finditer(fields):
        if fields[pos:pair.start()].strip() != ("," if pos else ""):
            return body, []
        pos = pair.end()
        if pair[1] == "uses":
            value = pair[2].strip()
            if uses is not None or not _USES.fullmatch(value):
                return body, []
            uses = [int(n) for n in value[1:-1].split(",")]
            if len(set(uses)) != len(uses):
                return body, []
    if fields[pos:].strip() or re.search(r"(?<!\\)\{\s*uses\b", body):
        return body, []
    return body, uses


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
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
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
    numbers: set[int] = set()
    conflicts: set[tuple[str, str]] = set()

    def define(kind: str, title: str, words: str, line: int, raw: str) -> None:
        table = out.statements if kind == "stmt" else out.arg_desc
        if words and table.setdefault(title, words) != words:
            conflicts.add((kind, title))
            out.bad(line, raw, "The same title has two different definitions. Give each one a unique title.")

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
        numbers.clear()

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
                    if i == n:
                        out.bad(lineno, s, f"The comment needs a closing {end}.")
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
                    rule.text, rule.uses = _rule_meta(" ".join(block))
                elif not RE_COLLAPSED.match(s):
                    rule.text, rule.uses = _rule_meta(RE_INLINE_RULE.match(s).group(1))
                if rule.uses is not None:
                    if not rule.uses or any(u not in numbers for u in rule.uses):
                        pcs_bad = True
                        out.bad(lineno, s, "'uses' must list numbers of statements above this inference line.")
                        continue
                pcs.rules.append(rule)
                continue
            body = item.group(2).strip()
            text, md = _split_meta(body)
            m = RE_STMT.match(text)
            if m and m.group(1).strip():
                st = Stmt(unesc(m.group(1)).strip(), unesc(m.group(2) or "").strip(), md, lineno)
            elif text and not text.startswith(("<", "[")):
                st = Stmt(None, unesc(text), md, lineno)
            else:
                pcs_bad = True
                out.bad(lineno, s, "A premise or conclusion must be a statement: [Title], [Title]: text or plain text.")
                continue
            if len(item[1]) > 9 or int(item[1]) == 0:
                pcs_bad = True
                out.bad(lineno, s, "A statement needs a positive number of up to nine digits.")
                continue
            st.num = int(item[1])
            if st.num in numbers:
                pcs_bad = True
                out.bad(lineno, s, f"Statement number ({st.num}) is used twice in this premise-conclusion structure.")
                continue
            numbers.add(st.num)
            if st.title:
                define("stmt", st.title, st.text, lineno, s)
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
            if target is None or not target[1] or not stack:
                out.bad(lineno, s, "A relation needs a statement or argument above it and [Title] or <Title> after "
                                   "the relation symbol.")
                continue
            kind, title, ttext = target
            define(kind, title, ttext, lineno, s)
            parent = stack[-1][1]
            sym = rel.group(1)
            src, dst = ((parent, (kind, title)) if sym in OUTGOING else ((kind, title), parent))
            out.relations.append((REL_KIND[sym], src, dst, lineno, s))
            stack.append((ind, (kind, title)))
            continue

        node = _node(s)
        if node is not None and node[1] and ind == 0:
            kind, title, ttext = node
            define(kind, title, ttext, lineno, s)
            if kind == "stmt":
                last_arg = None
            else:
                last_arg = (title, lineno, ttext, [s])
            stack = [(0, (kind, title))]
            continue
        last_arg = None
        out.bad(lineno, s, "Not part of the imported Argdown subset (statements, arguments, premise-conclusion "
                           "structures, support and attack relations).")
    close_pcs()
    if conflicts:
        accepted = []
        for a in out.arguments:
            if ("arg", a.title) in conflicts or any(("stmt", st.title) in conflicts for st in a.items):
                out.bad(a.line, a.title, "This argument uses a title with conflicting definitions.")
            else:
                accepted.append(a)
        out.arguments = accepted
        out.relations = [r for r in out.relations if r[1] not in conflicts and r[2] not in conflicts]
    for a in out.arguments:
        if not a.description:
            a.description = out.arg_desc.get(a.title, "")
    return out
