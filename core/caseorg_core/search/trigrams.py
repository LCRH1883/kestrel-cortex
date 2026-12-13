"""Optional PostgreSQL word-similarity search, separate from the full-text index."""

import re
from contextlib import contextmanager
from dataclasses import dataclass
from difflib import SequenceMatcher

from django.db import connection, transaction
from django.db.models import BooleanField, FloatField
from django.db.models.expressions import RawSQL
from psycopg import sql

from caseorg_core.cases import case_people
from caseorg_core.cases.models import Party
from caseorg_core.extraction.pdf import normalize_for_search

MAX_PASSAGE = 32_768
WORD = re.compile(r"[^\W\d_]+")
PASSAGE_EXPR = f"left(search_text, {MAX_PASSAGE})"
NAME_EXPR = "lower(name)"
SHORT_NAME_EXPR = "lower(short_name)"
ALIAS_EXPR = "normalized"
INDEXES = (
    ("search_passage_trgm", "extraction_sourceblock", PASSAGE_EXPR),
    ("search_person_name_trgm", "cases_party", NAME_EXPR),
    ("search_person_short_trgm", "cases_party", SHORT_NAME_EXPR),
    ("search_person_alias_trgm", "cases_partyidentifier", ALIAS_EXPR),
)


@dataclass(frozen=True)
class Capability:
    available: str | None = None
    installed: str | None = None
    schema: str | None = None
    can_install: bool = False
    indexed: bool = False

    @property
    def ready(self) -> bool:
        return bool(self.schema and self.indexed)

    @property
    def detail(self) -> str:
        if self.ready:
            return f"pg_trgm {self.installed} enabled and indexed"
        if self.installed:
            return "pg_trgm installed; similar-spelling indexes or schema access are missing"
        if self.available:
            return "pg_trgm available but not enabled"
        return "pg_trgm unavailable"


def capability() -> Capability:
    if connection.vendor != "postgresql":
        return Capability()
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT a.default_version, e.extversion,
                   CASE WHEN has_schema_privilege(n.oid, 'USAGE') THEN n.nspname END,
                   has_database_privilege(current_database(), 'CREATE')
            FROM pg_available_extensions a
            LEFT JOIN pg_extension e ON e.extname = a.name
            LEFT JOIN pg_namespace n ON n.oid = e.extnamespace
            WHERE a.name = 'pg_trgm'
        """)
        row = cursor.fetchone()
        if row is None:
            return Capability()
        indexes = _index_states(cursor) if row[2] else {}
        return Capability(*row, indexed=all(indexes.get(name) for name, _, _ in INDEXES))


def _index_states(cursor) -> dict[str, bool]:
    out = {}
    for name, table, _ in INDEXES:
        cursor.execute("""
            SELECT i.indisvalid FROM pg_index i
            JOIN pg_class ix ON ix.oid = i.indexrelid
            JOIN pg_class rel ON rel.oid = i.indrelid
            WHERE ix.relname = %s AND rel.oid = to_regclass(%s)
        """, [name, table])
        row = cursor.fetchone()
        if row is not None:
            out[name] = row[0]
    return out


def provision() -> Capability:
    """Operator-only. Run on the owning database role and outside migrations."""
    cap = capability()
    if not cap.available:
        raise ValueError(cap.detail)
    if not connection.get_autocommit():
        raise ValueError("Similar-spelling indexes must be configured outside a transaction.")
    with connection.cursor() as cursor:
        if not cap.installed:
            if not cap.can_install:
                raise ValueError("The database role needs CREATE privilege to install pg_trgm.")
            cursor.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            cap = capability()
        if not cap.schema:
            raise ValueError("The database role has no access to the installed pg_trgm schema.")
        states = _index_states(cursor)
        for name, table, expression in INDEXES:
            if states.get(name):
                continue
            if name in states:
                cursor.execute("SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                               "WHERE c.oid = to_regclass(%s)", [table])
                namespace = cursor.fetchone()[0]
                cursor.execute(sql.SQL("DROP INDEX CONCURRENTLY {}").format(sql.Identifier(namespace, name)))
            cursor.execute(sql.SQL("CREATE INDEX CONCURRENTLY IF NOT EXISTS {} ON {} USING gin (({}) {})")
                           .format(sql.Identifier(name), sql.Identifier(table), sql.SQL(expression),
                                   sql.Identifier(cap.schema, "gin_trgm_ops")))
    return capability()


def terms_for(query: str) -> list[str]:
    terms = list(dict.fromkeys(normalize_for_search(query).split()))
    if len(terms) > 8 or not terms or any(not term.isalpha() or len(term) > 60 for term in terms):
        return []
    return terms if any(_tolerant(term) for term in terms) else []


def _tolerant(term: str) -> bool:
    return len(term) >= (3 if any("\uac00" <= ch <= "\ud7a3" for ch in term) else 4)


@contextmanager
def scoring():
    """Give OCR typos a chance at the index stage; verify against the source below."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('pg_trgm.word_similarity_threshold', true)")
        previous = cursor.fetchone()[0] or "0.6"
        cursor.execute("SELECT set_config('pg_trgm.word_similarity_threshold', '0.30', true)")
        yield
        cursor.execute("SELECT set_config('pg_trgm.word_similarity_threshold', %s, true)", [previous])


def ranked(qs, expression: str, terms: list[str], schema: str):
    extension = sql.Identifier(schema).as_string()
    filters = " AND ".join(f"{expression} OPERATOR({extension}.%%>) %s" for _ in terms)
    score = " + ".join(f"{extension}.word_similarity(%s, {expression})" for _ in terms)
    return (qs.filter(RawSQL(filters, terms, output_field=BooleanField()))
            .annotate(similarity=RawSQL(f"({score})", terms, output_field=FloatField()))
            .order_by("-similarity", "pk"))


def source_spans(text: str, terms: list[str]) -> list[tuple[int, int]]:
    """Return complete source words, not query spellings or normalized offsets."""
    words: dict[str, tuple[int, int]] = {}
    for match in WORD.finditer(text, 0, min(len(text), MAX_PASSAGE)):
        word = normalize_for_search(match.group())
        if len(word) <= 80:
            words.setdefault(word, match.span())
    spans = []
    for term in terms:
        if term in words:
            spans.append(words[term])
            continue
        if not _tolerant(term):
            return []
        similarity, word = max((
            (SequenceMatcher(None, term, word, autojunk=False).ratio(), word)
            for word in words if abs(len(word) - len(term)) <= 2
        ), default=(0.0, ""))
        if similarity < (0.66 if len(term) == 3 else 0.75):
            return []
        spans.append(words[word])
    return sorted(set(spans))


def people(proceeding, terms: list[str], schema: str, limit: int, allowed: set[int] | None) -> list[dict]:
    ids = case_people.party_ids(proceeding)
    if allowed is not None:
        ids &= allowed
    if not ids:
        return []
    parties = Party.objects.filter(id__in=ids).only("name", "short_name")
    candidates = [(p.similarity, p.pk, p.name, p.name) for p in ranked(parties, NAME_EXPR, terms, schema)[:limit]]
    candidates += [(p.similarity, p.pk, p.name, p.short_name)
                   for p in ranked(parties, SHORT_NAME_EXPR, terms, schema)[:limit]]
    names = case_people.name_identifiers(ids).select_related("party").only("party__name", "value")
    candidates += [(n.similarity, n.party_id, n.party.name, n.value)
                   for n in ranked(names, ALIAS_EXPR, terms, schema)[:limit]]
    out = {}
    for score, pk, name, spelling in sorted(candidates, key=lambda row: (-row[0], row[1])):
        if pk in out or not (spans := source_spans(spelling, terms)):
            continue
        out[pk] = {
            "kind": "person", "key": f"person:{pk}", "title": name, "excerpt": spelling,
            "highlights": [list(span) for span in spans], "match": ["similar_spelling"],
            "url": f"/c/{proceeding.code}/people?person={pk}", "score": score,
        }
    return list(out.values())[:limit]
