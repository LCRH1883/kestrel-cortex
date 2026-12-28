"""Find passages that show a fact only together, and present each one with what it adds.

The wording of the fact finds a few groups of passages (``link_combination_windows``), and the on-device model reads
them in the background (``link_combination_reading``). A search shows what has been read so far and asks the worker for
the rest, so no screen waits for the model.

Passages of one reading are cited together in one link proposal. Passages of different documents are only a search
result: nothing is stored, so losing one passage withdraws the whole combination at the next search.

Off unless the fact's language is named in CASEORG_COMBINED_PASSAGES_LANGUAGES.
"""

from dataclasses import dataclass, replace

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django_q.tasks import async_task

from caseorg_core.ai.services import embedded, local_settings
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import (
    AnchorError, Segment, anchor_locator, chat_seqs, create_text_anchor, locator_label,
)
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.platform import document_intelligence as rollout
from caseorg_core.search.service import chat_url, reader_url

from . import link_combination_reading as reading
from . import link_combination_search as search
from .language_switch import languages_of, switched_on
from .link_combination_bridge import bridge, complementary_pair, focused_pairs
from .link_combination_cover import covers, labels
from .link_combination_fact import Fact, Turn, search_fact
from .link_combination_sources import Place, load_turns
from .link_combination_windows import WINDOWS, windows
from .link_literal_direction import instruction_content

SWITCH = "CASEORG_COMBINED_PASSAGES_LANGUAGES"
TASK = "caseorg_legal.analysis.services.link_combination.work_out"
WAIT_S = 5 * 60  # A job lost with its worker may be asked for again after this.


@dataclass(frozen=True)
class Combination:
    turns: tuple[Turn, ...]
    adds: tuple[str, ...]  # what each passage adds, in the same order


@dataclass(frozen=True)
class Groups:
    """The passages worth reading together for one fact, as far as local AI may read them."""

    text: str
    fact: Fact | None = None
    windows: tuple[tuple[Turn, ...], ...] = ()
    search_key: str | None = None

    @property
    def unread(self) -> list[tuple[Turn, ...]]:
        return [window for window in self.windows if reading.known(self.text, window) is None]


def enabled(text: str) -> bool:
    """The language switch, the shared linking switch, this machine's opt-in to the local model, and the model itself."""
    return (languages_of(text) <= switched_on(SWITCH) and rollout.enabled(rollout.Feature.EVIDENCE_LINKING)
            and local_settings.enabled("facts") and embedded.available())


def find_groups(text: str | None, current, reading_run_id, excluded, *, permitted_blocks,
                scope=None, prepared=None) -> Groups:
    """``text`` is the fact when local AI may read it. ``permitted_blocks`` gives what local AI and the user may read."""
    text = (text or "").strip()
    fact = search_fact(text) if text and current and enabled(text) else None
    if fact is None or not search.safe(text):
        return Groups(text)
    turns = load_turns(fact, current, reading_run_id, excluded, permitted_blocks=permitted_blocks)
    # Keep a gap so the next reply cannot attach to a question before the excluded message.
    turns = [replace(turn, text="", source=None) if instruction_content(turn.text) else turn for turn in turns]
    # Only the languages that passed their check, in the fact and in what is read.
    found = [window for window in windows(fact, turns)
             if languages_of(text, *(turn.text for turn in window)) <= switched_on(SWITCH)]
    if reading_run_id is None and len(found) < WINDOWS and (not found or len(current) > 2):
        # A distractor can create a group before the related document has
        # been found. Preserve the original ordering and bound the extra work.
        seen = {frozenset(window) for window in found}
        limit = min(WINDOWS, len(found) + 1) if found else 3
        for pair in bridge(fact, turns, current, excluded, permitted_blocks, supplement=bool(found)):
            if frozenset(pair) in seen or not languages_of(text, *(turn.text for turn in pair)) <= switched_on(SWITCH):
                continue
            found.append(pair)
            if len(found) == limit:
                break
        if len(current) > 2 and len(found) < WINDOWS:
            # Preserve every existing group and its rank. Try at most one
            # extra pair containing a subject or reference from the claim.
            for pair in focused_pairs(fact, turns):
                if any(set(pair).issubset(group) for group in found):
                    continue
                if languages_of(text, *(turn.text for turn in pair)) <= switched_on(SWITCH):
                    found.append(pair)
                    break
    key = None
    if (scope is not None and reading_run_id is None and len(current) > 1 and len(found) < WINDOWS
            and {"en", "ko"} <= switched_on(SWITCH)
            and not any(reading.known(text, group) for group in found)):
        extra, key = search.supplement(text, current, excluded, scope, permitted_blocks, prepared=prepared)
        previous = [{t.source for t in group} for group in found if len(group) == 2]
        for pair in extra:
            if {t.source for t in pair} not in previous:
                found.append(pair)
                if len(found) == WINDOWS:
                    break
        if extra and len(current) > 2 and len(found) < WINDOWS:
            if pair := complementary_pair(fact, found, extra):
                found.append(pair)
    return Groups(text, fact, tuple(found), key)


def combinations(groups: Groups) -> list[Combination]:
    """At most one for a fact: the first that was found, from the most promising group down."""
    for window in groups.windows:
        needed = reading.known(groups.text, window)
        if needed:
            chosen = tuple(window[position] for position in needed)
            return [Combination(chosen, tuple(_adds(groups.fact, turn) for turn in chosen))]
    return []


def _adds(fact: Fact, turn: Turn) -> str:
    held = covers(fact.needs, turn)
    return f"About: {labels(held)}" if held else "Answers or completes the others"


def ask_worker(user, proceeding, groups: Groups, *, claim_local_id, proposition_local_id) -> bool:
    """True while something is still unread. The worker is asked once, not at every look."""
    if not groups.search_key and not groups.unread:
        return False
    key = f"link-combination-asked:{user.pk}:{proceeding.pk}:{claim_local_id}:{proposition_local_id}"
    if cache.add(key, True, WAIT_S):
        async_task(TASK, user.pk, proceeding.pk, claim_local_id, proposition_local_id)
    return True


def work_out(user_id, proceeding_id, claim_local_id, proposition_local_id):
    """Worker entry point. Finds the groups again, since access may have changed, and reads those not read yet."""
    from .evidence_matching import groups_for

    def current(prepared=None):
        user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
        case = Proceeding.objects.filter(pk=proceeding_id, trashed_at__isnull=True).first()
        if user is None or case is None:
            return Groups("")
        return groups_for(user, case, claim_local_id=claim_local_id, proposition_local_id=proposition_local_id,
                          prepared=prepared)

    try:
        groups = current()
        for window in groups.unread:
            if reading.read_and_remember(groups.text, window) is None:
                return
        if groups.search_key and not combinations(groups):
            try:
                words = search.generate(groups.text)
            except embedded.EmbeddedInferenceError:
                words = ()  # Briefly back off. Never retry during a screen request.
            # Reopen the target and each candidate under current permissions.
            groups = current((groups.search_key, words))
            for window in groups.unread:
                if reading.read_and_remember(groups.text, window) is None:
                    return
    finally:
        cache.delete(f"link-combination-asked:{user_id}:{proceeding_id}:{claim_local_id}:{proposition_local_id}")


def same_reading(combination: Combination) -> bool:
    return len({turn.source.run.pk for turn in combination.turns}) == 1


def _segment(place: Place) -> Segment:
    block = place.block
    return Segment(page=block.page, start=place.start, end=place.end, block=None if block.page is not None else block.block_key)


def _ordered(combination):
    return sorted(zip(combination.turns, combination.adds, strict=True), key=lambda row: row[0].source.block.order)


def as_hit(combination: Combination) -> dict | None:
    """The single-reading shape that the link proposal code publishes as one citation."""
    rows = _ordered(combination)
    blocks = [turn.source.block for turn, _ in rows]
    if len({block.pk for block in blocks}) != len(blocks):
        return None  # One page already shows them together.
    return {
        "run": rows[0][0].source.run, "blocks": blocks, "segments": [_segment(turn.source) for turn, _ in rows],
        "combined_text": "\n".join(turn.text for turn, _ in rows), "match": "multi_passage",
        "reason": reason(combination), "combination": combination,
    }


def reason(combination: Combination) -> str:
    parts = []
    for number, (turn, adds) in enumerate(zip(combination.turns, combination.adds, strict=True), 1):
        who = ", ".join(part for part in (turn.author, turn.on.isoformat() if turn.on else "") if part)
        parts.append(f"{number}. {who + ': ' if who else ''}{adds}.")
    return (f"AI suggestion, check it. These {len(parts)} passages may show the fact together. No single one does. "
            f"{' '.join(parts)} Check each passage and how they connect before accepting.")


def passages(user, proceeding, combination: Combination) -> list[dict] | None:
    """Each passage on its own, with its own citation. None when any of them can no longer be cited."""
    rows = []
    for turn, adds in zip(combination.turns, combination.adds, strict=True):
        run, version = turn.source.run, turn.source.run.version
        try:
            anchor = create_text_anchor(version=version, segments=[_segment(turn.source)], user=user, run=run, reuse=True)
        except AnchorError:
            return None
        item, locator = version.evidence_item, anchor_locator(anchor)
        seqs = chat_seqs(anchor) if version.kind == DocumentVersion.Kind.CHAT else None
        url = (chat_url(proceeding.code, item.label, version.number, seqs[0], run.generation) if seqs else
               reader_url(proceeding.code, item.label, version.number, anchor.page_start) + f"&anchor={anchor.pk}")
        rows.append({
            "anchor_id": anchor.pk, "quote": anchor.quote, "adds": adds, "author": turn.author,
            "date": turn.on.isoformat() if turn.on else None, "label": item.label, "version": version.number,
            "locator_label": locator_label(version, anchor, locator), "reader_url": url,
            "needs_evidence_copy": bool(item.area),
        })
    return rows


def still_readable(combination: Combination, runs: dict, permitted_blocks) -> bool:
    """True when every passage is still the current reading and still permitted. One loss withdraws them all."""
    for turn in combination.turns:
        run, block = turn.source.run, turn.source.block
        if runs.get(run.version_id) != run.pk or not permitted_blocks(run).filter(pk=block.pk, text=block.text).exists():
            return False
    return True


def across_documents(user, proceeding, combinations, runs, permitted_blocks) -> list[dict]:
    """Combinations from more than one document, for reading only."""
    found = []
    for combination in combinations:
        if same_reading(combination) or not still_readable(combination, runs, permitted_blocks):
            continue
        rows = passages(user, proceeding, combination)
        if rows:
            found.append({"match_method": "multi_passage", "status": "related", "reason": reason(combination), "passages": rows})
    return found
