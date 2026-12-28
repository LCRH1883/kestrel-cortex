"""Boolean words in ordinary search: ``AND``, ``OR``, ``NOT``, brackets, phrases, ``word*`` and ``"a b"~N``.

``search.operators`` re-exports ``boolean`` and ``Boolean``; filters such as ``claim:`` are parsed there first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# ``AND``, ``OR``, ``NOT`` (uppercase only; lowercase words are plain words), brackets, ``"exact phrase"``, a
# suffix wildcard ``word*`` and proximity ``"a b"~N`` (the words within N words of each other, either order).
# Words next to each other are and-ed. Precedence: NOT, then AND, then OR. ``boolean(text)`` compiles the free text
# into a PostgreSQL ``to_tsquery('simple', ...)`` string (``<->`` phrase, ``<N>`` distance, ``:*`` prefix) and an
# evaluator for the small tables search matches in Python. Plain words, or a query that is one quoted phrase, are
# not boolean and keep ordinary search. Input that cannot be read falls back to plain words with a short note.

BOOL_TOKEN = re.compile(r"\s*(?:(?P<paren>[()])|(?P<phrase>\"[^\"]*\"|“[^”]*”)(?:~(?P<near>\d+))?"
                        r"|(?P<open>[\"“”])|(?P<word>[^\s()\"“”]+))")
WORD_PIECES = re.compile(r"[^\W_]+")
BOOL_OPS = ("AND", "OR", "NOT")
MAX_NEAR = 10


class QuerySyntaxError(ValueError):
    pass


@dataclass
class Boolean:
    ast: tuple
    tsquery: str
    terms: list[str]  # words looked for (not under NOT), for highlights and provider lookups

    def matches(self, text: str) -> bool:
        return _eval(self.ast, _positions(text))


def _pieces(raw: str) -> list[str]:
    from caseorg_core.extraction.pdf import normalize_for_search

    return WORD_PIECES.findall(normalize_for_search(raw))


def _lex(text: str) -> list[tuple]:
    out, pos = [], 0
    while pos < len(text):
        m = BOOL_TOKEN.match(text, pos)
        if m is None or m.end() == pos:
            raise QuerySyntaxError("part of the query is unreadable")
        pos = m.end()
        if m.group("paren"):
            out.append((m.group("paren"),))
        elif m.group("open"):
            raise QuerySyntaxError("a quote is not closed")
        elif m.group("phrase"):
            words = _pieces(m.group("phrase")[1:-1])
            star = m.group("phrase")[1:-1].rstrip().endswith("*")
            near = int(m.group("near")) if m.group("near") is not None else None
            if pos < len(text) and (text[pos] == "~" or (near is not None and not text[pos].isspace() and text[pos] != ")")):
                raise QuerySyntaxError("use a whole number after ~")
            if near is not None and near < 1:
                raise QuerySyntaxError("a distance after ~ must be 1 or more")
            if not words:
                raise QuerySyntaxError("a quoted phrase needs words")
            if near is not None and len(words) < 2:
                raise QuerySyntaxError("put at least two words in quotes before ~")
            out.append(("phrase", words, min(near, MAX_NEAR) if near else None, star))
        elif m.group("word") in BOOL_OPS:
            out.append((m.group("word"),))
        else:
            raw = m.group("word")
            words = _pieces(raw)
            if words:
                out.append(("phrase", words, None, raw.endswith("*")) if len(words) > 1
                           else ("term", words[0], raw.endswith("*")))
    return out


class _Parser:
    def __init__(self, tokens):
        self.t, self.i = tokens, 0

    def peek(self):
        return self.t[self.i][0] if self.i < len(self.t) else None

    def take(self):
        self.i += 1
        return self.t[self.i - 1]

    def parse(self):
        if not self.t:
            raise QuerySyntaxError("there are no words to search for")
        node = self.or_()
        if self.peek() is not None:
            raise QuerySyntaxError("a closing bracket has no opening bracket" if self.peek() == ")"
                                   else f"{self.peek()} is out of place")
        return node

    def or_(self):
        node = self.and_()
        while self.peek() == "OR":
            self.take()
            node = ("or", node, self.and_())
        return node

    def and_(self):
        node = self.not_()
        while self.peek() in ("AND", "NOT", "(", "term", "phrase"):
            if self.peek() == "AND":
                self.take()
            node = ("and", node, self.not_())
        return node

    def not_(self):
        if self.peek() == "NOT":
            self.take()
            return ("not", self.not_())
        return self.atom()

    def atom(self):
        kind = self.peek()
        if kind in ("term", "phrase"):
            return self.take()
        if kind == "(":
            self.take()
            node = self.or_()
            if self.peek() != ")":
                raise QuerySyntaxError("a bracket is not closed")
            self.take()
            return node
        if kind is None:
            raise QuerySyntaxError("the query ends with an operator")
        raise QuerySyntaxError(f"{kind} needs a word on each side" if kind in BOOL_OPS
                               else "a bracket is empty or out of place")


def _lexeme(word: str, prefix: bool) -> str:
    return f"{word}:*" if prefix else word


def _tsquery(node) -> str:
    kind = node[0]
    if kind == "term":
        return _lexeme(node[1], node[2])
    if kind == "phrase":
        _, words, near, star = node
        lex = [_lexeme(w, star and i == len(words) - 1) for i, w in enumerate(words)]
        if len(lex) == 1:
            return lex[0]
        if not near:
            return "(" + " <-> ".join(lex) + ")"
        pairs = []
        for a, b in zip(lex, lex[1:]):
            alts = [f"{x} <{d}> {y}" for d in range(1, near + 1) for x, y in ((a, b), (b, a))]
            pairs.append("(" + " | ".join(alts) + ")")
        return "(" + " & ".join(pairs) + ")"
    if kind == "not":
        return f"!{_tsquery(node[1])}"
    return f"({_tsquery(node[1])} {'&' if kind == 'and' else '|'} {_tsquery(node[2])})"


def _terms(node, out: list[str], negated=False) -> list[str]:
    if node[0] == "term" and not negated:
        out.append(node[1])
    elif node[0] == "phrase" and not negated:
        out.extend(node[1])
    elif node[0] == "not":
        _terms(node[1], out, not negated)
    elif node[0] in ("and", "or"):
        _terms(node[1], out, negated)
        _terms(node[2], out, negated)
    return out


def _positions(text: str) -> dict[str, list[int]]:
    pos: dict[str, list[int]] = {}
    for i, word in enumerate(_pieces(text or "")):
        pos.setdefault(word, []).append(i)
    return pos


def _where(pos: dict[str, list[int]], word: str, prefix: bool) -> list[int]:
    if not prefix:
        return pos.get(word, [])
    return sorted(i for w, at in pos.items() if w.startswith(word) for i in at)


def _eval(node, pos) -> bool:
    kind = node[0]
    if kind == "term":
        return bool(_where(pos, node[1], node[2]))
    if kind == "phrase":
        _, words, near, star = node
        at = [set(_where(pos, w, star and i == len(words) - 1)) for i, w in enumerate(words)]
        if not near:
            return any(all(s + k in at[k] for k in range(1, len(at))) for s in at[0])
        for a, b in zip(at, at[1:]):
            small, large = (a, b) if len(a) <= len(b) else (b, a)
            if not any(i + d in large or i - d in large for i in small for d in range(1, near + 1)):
                return False
        return True
    if kind == "not":
        return not _eval(node[1], pos)
    if kind == "and":
        return _eval(node[1], pos) and _eval(node[2], pos)
    return _eval(node[1], pos) or _eval(node[2], pos)


def _is_boolean(tokens: list[tuple]) -> bool:
    if any(t[0] in ("(", ")", *BOOL_OPS) for t in tokens):
        return True
    if any(t[0] == "term" and t[2] or t[0] == "phrase" and (t[2] or t[3]) for t in tokens):
        return True
    return any(t[0] == "phrase" for t in tokens) and len(tokens) > 1


def plain_words(text: str) -> str:
    """The query's words without operator syntax: what a query that cannot be read searches for."""
    text = re.sub(r"~\d*", " ", text)
    words = [w for w in re.sub(r"[()\"“”*]", " ", text).split() if w not in BOOL_OPS]
    return " ".join(words)


def boolean(text: str) -> tuple[Boolean | None, str, str | None]:
    """``(compiled query or None, text to search, notice)``. None means ordinary search of the returned text."""
    raw = (text or "").strip()
    if not raw or not re.search(r"[()\"“”*~]|\b(?:AND|OR|NOT)\b", raw):
        return None, raw, None
    try:
        tokens = _lex(raw)
        if not _is_boolean(tokens):
            return None, raw, None
        ast = _Parser(tokens).parse()
        terms = list(dict.fromkeys(_terms(ast, [])))
        if not terms:
            raise QuerySyntaxError("there is nothing to look for outside NOT")
    except QuerySyntaxError as exc:
        plain = plain_words(raw)
        return None, plain, f"Search operators could not be read ({exc}), so this searched the plain words."
    return Boolean(ast=ast, tsquery=_tsquery(ast), terms=terms), raw, None


def only_exclusions(text: str) -> str | None:
    """For a text that only says what to leave out (``NOT draft NOT "old copy"``), the same words as an ``OR`` query.

    None for any other text. Used when filters select records and the words only remove some of them.
    """
    try:
        tokens = _lex(text or "")
        ast = _Parser(tokens).parse()
    except QuerySyntaxError:
        return None

    def parts(node) -> list | None:
        if node[0] == "not":
            return [node[1]] if node[1][0] in ("term", "phrase") else None
        if node[0] == "and":
            left, right = parts(node[1]), parts(node[2])
            return left + right if left is not None and right is not None else None
        return None

    found = parts(ast)
    return " OR ".join(_written(node) for node in found) if found else None


def _written(node) -> str:
    if node[0] == "term":
        return node[1] + ("*" if node[2] else "")
    _, words, near, star = node
    return f'"{" ".join(words)}{"*" if star else ""}"' + (f"~{near}" if near else "")
