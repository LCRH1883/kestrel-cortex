"""Find the case's people named in chat message text (plan §10.3 stage 2: local, no AI).

The names looked for are the recorded ones of the case's parties: the party's name and short name, and every
name, alias, chat name and KakaoTalk name identifier. Nothing else is guessed: a first name alone, or another
romanisation (Kim / Gim, Seoyeon / Seo-yeon), is found only once it is recorded as an alias.

How a recorded name is compared with text (honorifics, titles, Hangul boundaries, minimum length) is in
``caseorg_core.cases.name_forms``, shared with the document mention matcher.

A name recorded for two people is still found, but with no person chosen: the review list asks which one.
Every hit is a ``ChatMention`` candidate; one already found (or already rejected) is not added again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.db import transaction

from caseorg_core.cases import case_people
from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding
from caseorg_core.cases.name_forms import TITLES, compared, term_pattern  # noqa: F401  (TITLES: used by name_ai)
from caseorg_core.cases.name_forms import long_enough as _long_enough

from ..models import ChatMention, ChatMessage, ChatSource
from .handles import SELF_WORDS
from .visible import sources as visible_sources

NAME_KINDS = case_people.NAME_KINDS


@dataclass
class Terms:
    parties: dict[str, set[int]] = field(default_factory=dict)  # compared term -> party ids
    names: dict[int, str] = field(default_factory=dict)  # party id -> name

    def add(self, party: Party, value: str) -> None:
        term = compared(value)
        if term and term not in SELF_WORDS and _long_enough(term):
            self.parties.setdefault(term, set()).add(party.id)
            self.names[party.id] = party.name

    def pattern(self) -> re.Pattern | None:
        return term_pattern(self.parties)


def terms(proceeding: Proceeding) -> Terms:
    out = Terms()
    parties = {p.id: p for p in Party.objects.filter(id__in=case_people.party_ids(proceeding))}
    for p in parties.values():
        out.add(p, p.name)
        if p.short_name:
            out.add(p, p.short_name)
    for i in PartyIdentifier.objects.filter(party_id__in=parties, kind__in=NAME_KINDS):
        out.add(parties[i.party_id], i.value)
    return out


def find(text: str, pattern: re.Pattern) -> list[tuple[int, int, str, str]]:
    """(start, end, as written, compared term) for each name in a message text."""
    hits = []
    for m in pattern.finditer(text or ""):
        written = m.group(0)
        hits.append((m.start(), m.end(), written, " ".join(written.casefold().split())))
    return hits


@transaction.atomic
def scan(proceeding: Proceeding) -> dict:
    """Look for the case's people in the current reading of every chat the case can see."""
    found = terms(proceeding)
    pattern = found.pattern()
    chats = [s for s in visible_sources(proceeding) if s.current_run_id]
    result = {"chats": len(chats), "names": len(found.parties), "found": 0, "new": 0}
    if pattern is None:
        return result
    for source in chats:
        result["found"] += _scan_source(proceeding, source, pattern, found, result)
    return result


def _scan_source(proceeding: Proceeding, source: ChatSource, pattern: re.Pattern, found: Terms, result: dict) -> int:
    rows = []
    messages = (ChatMessage.objects.filter(run_id=source.current_run_id).exclude(body_text="")
                .only("seq", "raw_sha256", "body_text").order_by("seq"))
    for m in messages.iterator(chunk_size=2000):
        for start, end, written, term in find(m.body_text, pattern):
            ids = sorted(found.parties.get(term, ()))
            if not ids:
                continue
            rows.append(ChatMention(
                proceeding=proceeding, source=source, seq=m.seq, raw_sha256=m.raw_sha256, start=start, end=end,
                raw_name=written[:200], term=term[:200], party_id=ids[0] if len(ids) == 1 else None, possible=ids,
            ))
    before = ChatMention.objects.filter(proceeding=proceeding, source=source).count()
    ChatMention.objects.bulk_create(rows, ignore_conflicts=True, batch_size=1000)
    result["new"] += ChatMention.objects.filter(proceeding=proceeding, source=source).count() - before
    return len(rows)
