"""Let the on-device model read a group of passages in the background, and remember what it found.

One group takes several seconds, so nothing here runs while a screen waits. The web process only looks up what is known
and asks the worker for the rest. What is remembered is a list of positions under a one-way key: no words are stored.
"""

from hashlib import sha256
from math import isfinite

from django.core.cache import cache

from caseorg_core.ai.services import embedded

from . import link_combination_bilingual as bilingual
from . import link_combination_confidence as connection
from . import link_combination_grounding as grounding
from . import link_combination_korean as records
from . import link_combination_question as question
from . import link_combination_semantic as semantic
from . import link_combination_recheck as recheck
from .language_switch import KOREAN, languages_of
from .link_ai_direction_question import sureness, valid_scores
from .link_combination_intervals import interrupted_comparison, interval
from .link_combination_reasoning import deadline, shared_detail, stated_due_date
from .link_combination_roles import handover, role_link
from .link_combination_order import event_order, named_roles, role_actor, shared_name, time_conflict
from .link_combination_temporal import calendar, ranking
from .link_combination_trigger import triggered_deadline
from .link_combination_review import comparable_records, reversed_route
from .link_combination_values import NOT_NAMES, people
from .link_combination_windows import reply_parents

RULE = "selected-claim-combined-reading-v1"
SURE_ENOUGH = 2.1  # average log-odds of yes for the chosen passages, set on the practice sets
SURE_OF_ALL = 0.5  # and for everything that was read, so that nothing in between speaks against it
STRONG_READING = 5.0  # each written assessment must strongly agree before trying reversed records
ALONE = 2.5  # a passage this sure on its own needs no company
MOST = 4
KEEP_S = 30 * 24 * 3600
_LAYOUTS = (0, 1)


def _rows(turns):
    return [(turn.author, turn.on, turn.text) for turn in turns]


def _questions(fact, turns):
    """Use record reasoning only for independent sources, never parts of the same conversation."""
    if len(turns) < 2 or len({turn.thread for turn in turns}) != len(turns):
        return question
    if languages_of(fact, *(turn.text for turn in turns)) != {"ko"}:
        return question
    runs = {getattr(getattr(turn.source, "run", None), "pk", None) for turn in turns}
    return records if None not in runs and len(runs) == len(turns) else question


class _IncompleteScores(Exception):
    """Even a check expected to be negative must receive valid scores."""


def _votes(choose, prompts, fact, rows):
    margins = []
    for layout in _LAYOUTS:
        result = choose(prompts.choice_messages(fact, rows, layout), question.ANSWERS)
        if not valid_scores(result, question.ANSWERS):
            raise _IncompleteScores
        margins.append(sureness(result, "Y"))
    return margins


def _sure(choose, prompts, fact: str, rows, *, unanimous=False) -> float:
    scores = _votes(choose, prompts, fact, rows)
    if unanimous and min(scores) <= 0:
        return min(scores)
    return sum(scores) / len(scores)


def _confirmed_connection(choose, fact, chosen, initial):
    """Require three favourable votes, including both orders of the focused question.

    A large negative vote can still outweigh the others. These are correlated
    model scores, not independent estimates of the probability of a match.
    """
    if len(chosen) != 2 or max(initial) < SURE_OF_ALL or connection.DURATION.search(fact):
        return False
    extra = _votes(choose, connection, fact, chosen)
    return (min(extra) > 0 and sum(extra) / len(extra) >= SURE_OF_ALL
            and sum(initial) + sum(extra) > 0)


def _two_quote_checks(fact, chosen, first, write):
    """Require agreement on the pair, not just two positive one-letter answers.

    Both prompts must return separate, literal extracts in reversed document
    order. The link explanation is never supplied to the other prompt.
    """
    total = first.sure
    for build, check in ((grounding.korean_messages, grounding.korean_checked),
                         (grounding.messages, grounding.checked)):
        text, scores = write(build(fact, chosen), question.ANSWERS, until=question.UNTIL)
        if not check(text, scores, chosen, max(4, 2 * STRONG_READING - first.sure)):
            return ()
        total += sureness(scores, "Y")
    return first.needed if total >= 3 * STRONG_READING else ()


def _grounded_review(fact, first, chosen, initial, prompts, write, choose):
    """An additional reading for an uncertain vote, never a substitute for missing evidence."""
    if (len(chosen) != 2 or first.needed != (0, 1) or first.sure < STRONG_READING
            or not all(isfinite(score) for score in (*initial, first.sure))
            or min(initial) <= 0 or max(initial) < SURE_OF_ALL or connection.DURATION.search(fact)):
        return ()
    if any(_sure(choose, prompts, fact, [row]) >= ALONE for row in chosen):
        return ()
    answer, scores = write(grounding.messages(fact, chosen), question.ANSWERS, until=question.UNTIL)
    # As for a focused Korean review, require at least twice the strong
    # margin over the two full readings, with a floor on the weaker one.
    enough = max(4.0, 2 * STRONG_READING - first.sure)
    if grounding.checked(answer, scores, chosen, enough):
        return first.needed
    # A strong bilingual reading can omit an intervening clause when copying.
    # Ask again from the originals only. A veto or a changed word stays final.
    if (prompts is question and KOREAN.search(fact) and first.sure >= STRONG_READING + 1
            and min(initial) >= SURE_OF_ALL and not grounding.needs_calculation(fact, chosen)
            and grounding.clipped_excerpt(answer, scores, chosen, STRONG_READING)):
        text, votes = write(grounding.korean_messages(fact, chosen), question.ANSWERS, until=question.UNTIL)
        if grounding.korean_checked(text, votes, chosen, STRONG_READING + 1):
            return first.needed
    return ()


def _split_review(fact, turns, first, chosen, initial, prompts, write, choose):
    """A split short vote on an otherwise complete Korean claim needs a stronger written check."""
    if (not KOREAN.search(fact) or first.needed != (0, 1) or first.sure < 4
            or not all(isfinite(score) for score in (*initial, first.sure))
            or not -3 <= min(initial) < 0 < max(initial)
            or not bilingual.plain_records(turns) or grounding.needs_calculation(fact, chosen)
            or connection.DURATION.search(fact) or any(connection.DURATION.search(row[2]) for row in chosen)
            or turns[0].thread == turns[1].thread):
        return ()
    # Mixed records with identifiers or competing times have their own checks.
    if prompts is question and not bilingual.unlinked_records(turns):
        return ()
    # A near-tie in the short questions is inconclusive. Only a strong
    # first selection can lead to the more expensive double quotation check.
    uncertain = min(initial) > -1 and first.sure >= STRONG_READING + 1
    double = max(initial) < SURE_OF_ALL
    if double and not uncertain:
        return ()
    if not double:
        extra = _votes(choose, connection, fact, chosen[::-1])
        if not all(isfinite(v) for v in extra) or max(extra) <= 0:
            return ()
        if sum(initial) + sum(extra) <= 0:
            if not uncertain or min(extra) < -SURE_ENOUGH:
                return ()
            double = True
    for row in chosen:
        alone = _votes(choose, prompts, fact, [row])
        if not all(isfinite(score) for score in alone) or max(alone) >= ALONE:
            return ()
    if double:
        return _two_quote_checks(fact, chosen, first, write)
    text, scores = write(grounding.korean_messages(fact, chosen), question.ANSWERS, until=question.UNTIL)
    return first.needed if grounding.korean_checked(text, scores, chosen, STRONG_READING + 1) else ()


def _bilingual_review(fact, turns, first, chosen, initial, write, choose):
    """Recheck a weak short vote only after both sources were selected without a gap."""
    if min(initial) < 0 and bilingual.unlinked_records(turns):
        return _split_review(fact, turns, first, chosen, initial, question, write, choose)
    if (first.sure < STRONG_READING or sum(initial) <= 0 or max(initial) < SURE_OF_ALL
            or min(initial) < -SURE_ENOUGH or len(turns) != 2):
        return ()
    shared = bilingual.linked(turns)
    if not shared and not bilingual.ambiguous_pairs(fact, turns):
        if bilingual.unlinked_records(turns):
            return _grounded_review(fact, first, chosen, initial, question, write, choose)
        return ()
    if any(_sure(choose, question, fact, [row]) >= ALONE for row in chosen):
        return ()
    # A time comparison needs a strong full reading with the documents reversed.
    # read() must also verify the exact event minute against both clock choices.
    checks = [question.reading_messages(fact, chosen if shared else chosen[::-1], 1)]
    if shared:
        checks.append(bilingual.review_messages(fact, chosen))
    for index, messages in enumerate(checks):
        text, votes = write(messages, question.ANSWERS, until=question.UNTIL)
        if index and not bilingual.grounded(text, chosen):
            return ()
        check = question.understood(text, votes)
        if not check or not check.shows or check.sure < STRONG_READING or check.needed != (0, 1):
            return ()
    return first.needed


def read(fact: str, turns, *, write=None, choose=None) -> tuple[int, ...]:
    """Positions of the passages that show the fact only together, or nothing.

    The model writes down what each passage says and picks the ones that are needed. It must then be sure of these in
    two layouts of a yes-or-no question, not be sure of any one alone, and pick exactly them again when it reads
    nothing else. For an uncertain pair of Korean records a second question can confirm their connection.
    """
    write, choose = write or embedded.write_then_choose, choose or embedded.choose
    if len(turns) == 2 and interrupted_comparison(fact, (t.text for t in turns)):
        return ()
    try:
        comparison = None
        if bilingual.plain_records(turns) and _questions(fact, turns) is records:
            rows = _rows(turns)
            comparison = (triggered_deadline(fact, rows, interpret=semantic.candidate)
                          or ranking(fact, [t.text for t in turns])
                          or calendar(fact, rows) or semantic.candidate(fact, rows))
            if comparison and not comparison.matches:
                return ()
            if semantic.conflicting_performance(fact, rows, trigger_only=not comparison):
                return ()
        selected = _select(fact, turns, write, choose, comparison)
    except _IncompleteScores:
        return ()
    if len(turns) > 2 and selected and interrupted_comparison(fact, (turns[i].text for i in selected)):
        return ()
    if selected and not (comparison and comparison.ranked) and time_conflict(fact, [turns[i].text for i in selected]):
        return ()
    if selected and selected in bilingual.ambiguous_pairs(fact, turns):
        a, b = (turns[i].text for i in selected)
        if not bilingual.confirm_time(fact, a, b, write, SURE_ENOUGH):
            return ()
    return selected


def _select(fact, turns, write, choose, comparison=None):
    rows = _rows(turns)
    prompts = _questions(fact, turns)

    due = deadline(fact, rows) if prompts is records else None
    if due and not due.within:
        return ()

    fresh = False

    def reading(part, layout):
        if comparison and comparison.semantic:
            return semantic.reading(fact, part, layout, comparison.detail, write, STRONG_READING, fresh=fresh)
        if comparison and comparison.completion:
            messages = records.completion_messages(fact, part, layout, comparison)
            return question.understood(*write(messages, question.ANSWERS, until=question.UNTIL))
        if due:
            # The calculation is a cross-check. Each reading must identify
            # the same duty and its actual completion in the two originals.
            note = due.note(bool(layout))
            messages = connection.review_messages(fact, part, note, layout=layout)
            return question.understood(*write(messages, question.ANSWERS, until=question.UNTIL))
        messages = prompts.reading_messages(fact, part, layout)
        if comparison and (layout or comparison.triggered):
            messages[-1]["content"] += "\n대조용 계산 (증거 아님, 원문 확인): " + comparison.detail
        return question.understood(*write(messages, question.ANSWERS, until=question.UNTIL))

    first = reading(rows, 0)
    # Only a positive but uncertain two-source decision can be retried.
    # Require an independent calendar check and a fresh reverse quotation.
    if (comparison and (comparison.semantic or comparison.completion) and first and first.shows
            and first.sure < STRONG_READING and first.needed == (0, 1)):
        review = comparison if comparison.semantic else semantic.candidate(fact, rows)
        if review and review.matches:
            first = recheck.initial(fact, rows, review.detail, first, write, STRONG_READING)
            comparison = review
            fresh = True
    if first is None or not first.shows or not 2 <= len(first.needed) <= MOST or not set(first.needed) <= set(range(len(rows))):
        return ()
    # When the source records which message a reply answers, the model
    # cannot substitute another question, even one with identical words.
    parents = tuple(reply_parents(turns))
    for position in first.needed[1:]:
        if parents[position] is not None and parents[position] not in first.needed:
            return ()
    chosen = [rows[position] for position in first.needed]
    order = roles = actor = transfer = None
    calendar_note = ""
    if prompts is records:
        if records.conflicting_share(fact, chosen) or reversed_route(fact, chosen):
            return ()
        order, roles = event_order(fact, chosen), named_roles(fact, chosen)
        actor = role_actor(fact, chosen)
        transfer = handover(fact, chosen)
        on_time, calendar_note = stated_due_date(fact, chosen)
        if False in (order, roles, actor, transfer, on_time):
            return ()
    distance, _ = interval(fact, chosen) if prompts is records else (None, "")
    if distance is False:
        return ()
    calculated = due or (comparison and comparison.triggered)
    initial = None if calculated else _votes(choose, prompts, fact, chosen)
    # Preserve the established checks for an already confident pair. A pair
    # the old time check would withhold always needs two strong full readings.
    if comparison and not calculated and min(initial) >= SURE_OF_ALL and not time_conflict(fact, [r[2] for r in chosen]):
        comparison = None
    if due or comparison:
        if first.sure < STRONG_READING or any(_sure(choose, prompts, fact, [row]) >= ALONE for row in chosen):
            return ()
        check = reading(chosen[::-1], 1)
        if not check or not check.shows or check.sure < STRONG_READING or check.needed != (0, 1):
            return ()
        return first.needed

    def review_pair():
        # Only an uncertain short answer can trigger this path. Never reopen
        # a failed passage selection, contradiction, context or reverse check.
        if prompts is not records or len(rows) != 2 or first.sure < 4 or min(initial) < -3:
            return ()
        backward = chosen[::-1]
        if calendar_note:
            note = calendar_note
        elif distance is True:
            _, note = interval(fact, backward)
        elif order and not connection.DURATION.search(fact) and first.sure >= STRONG_READING:
            note = "두 사건의 날짜 또는 시각을 각각 찾아 선후 관계를 확인하세요. 기록 순서와 사건 순서는 다를 수 있습니다."
        elif transfer and first.sure >= STRONG_READING:
            note = "역할표에서 주어와 상대방을 구분하세요. 받는 사람을 주는 사람으로 읽지 마세요."
        else:
            if connection.DURATION.search(fact):
                return ()
            note = role_link(fact, backward)
            # A full name in both records can justify one focused cross-check
            # despite a split short answer. Still require a positive vote and
            # strong written conclusions in both directions.
            linked = note and shared_name(chosen) and first.sure >= STRONG_READING
            if max(initial) <= 0 or (note and sum(initial) < (-2 if linked else -1)):
                return ()
            if not note and first.sure >= STRONG_READING and sum(initial) > 0:
                note = shared_detail(fact, backward)
        if not note:
            if min(initial) < 0:
                return _split_review(fact, turns, first, chosen, initial, prompts, write, choose)
            if bilingual.plain_records(turns):
                return _grounded_review(fact, first, chosen, initial, prompts, write, choose)
            return ()
        if any(_sure(choose, prompts, fact, [row]) >= ALONE for row in chosen):
            return ()
        messages = connection.review_messages(fact, backward, note)
        result = question.understood(*write(messages, question.ANSWERS, until=question.UNTIL))
        if not result or not result.shows or result.needed != (0, 1):
            return ()
        if result.sure < STRONG_READING or first.sure + result.sure < 2 * STRONG_READING:
            return ()
        return first.needed

    confidence = sum(initial) / len(initial)
    borderline = confidence < SURE_ENOUGH
    check_reverse = check_actor = False
    if borderline:
        if prompts is question:
            return _bilingual_review(fact, turns, first, chosen, initial, write, choose)
        # A separately verified sequence can compensate for a small shortfall
        # in the first written score, provided the second restores the margin.
        timed = order is True and confidence > 0
        floor = 4.0 if timed and confidence >= SURE_OF_ALL and not connection.DURATION.search(fact) else STRONG_READING
        if prompts is not records or first.sure < floor:
            return review_pair()
        check_reverse = not timed and confidence >= SURE_OF_ALL and (
            roles or comparable_records(chosen) or shared_name(chosen)
        )
        if not timed and not check_reverse and not _confirmed_connection(choose, fact, chosen, initial):
            # Only retry a borderline vote with a concrete person to verify.
            # Neither a repeated name nor a title alone establishes the claim.
            if len(chosen) != 2 or connection.DURATION.search(fact):
                return review_pair()
            named = (people(fact) - NOT_NAMES) & people(" ".join(r[2] for r in chosen))
            check_actor = (actor is True and max(initial) > 0 and confidence > -SURE_OF_ALL) or (
                bool(named) and confidence >= SURE_OF_ALL and min(initial) > -SURE_OF_ALL and first.sure >= 6
            )
            if not check_actor:
                return review_pair()
    if len(chosen) < len(rows) and _sure(choose, prompts, fact, rows) < SURE_OF_ALL:
        return ()
    if any(_sure(choose, prompts, fact, [row]) >= ALONE for row in chosen):
        return ()
    again = reading(chosen, 1)
    if not again or not again.shows or again.needed != tuple(range(len(chosen))):
        return ()
    # Borderline readings must jointly clear twice the strong margin.
    # The focused question already checked the reversed order. A shared name
    # or reference alone still requires the original reverse checks.
    if borderline:
        if again.sure < STRONG_READING or again.sure + first.sure < 2 * STRONG_READING:
            return ()
        if check_reverse and _sure(choose, prompts, fact, chosen[::-1], unanimous=True) < SURE_OF_ALL:
            return ()
        if check_actor:
            review = question.understood(*write(connection.role_messages(fact, chosen), question.ANSWERS,
                                                until=question.UNTIL))
            if not review or not review.shows or review.sure < STRONG_READING or review.needed != (0, 1):
                return ()
    return first.needed


def _key(fact: str, turns) -> str:
    parts = [RULE, "validated-decisions-v2", embedded.MODEL_ID, fact, *(str(value) for row in _rows(turns) for value in row)]
    if KOREAN.search(fact):
        parts.append("ko-time-check-v10")
    if interrupted_comparison(fact, (turn.text for turn in turns)):
        parts.append("interrupted-duration-v1")
    parents = tuple(reply_parents(turns))
    if _questions(fact, turns) is records:
        parts.append("ko-independent-records-v12")
        if bilingual.plain_records(turns):
            parts.append("ko-grounded-pair-v1")
    elif bilingual.linked(turns):
        parts.append("bilingual-independent-records-v1")
    elif bilingual.unlinked_records(turns):
        parts.append("bilingual-grounded-pair-v1")
    if KOREAN.search(fact) and bilingual.plain_records(turns):
        parts.append("ko-split-v2")
    if ambiguous := bilingual.ambiguous_pairs(fact, turns):
        parts.append(f"bilingual-competing-times-v2:{ambiguous}")
    if any(parent is not None for parent in parents):
        parts.append(repr(parents))
    return "link-combination:" + sha256("\x1f".join(parts).encode()).hexdigest()


def known(fact: str, turns) -> tuple[int, ...] | None:
    """What was found before, or None when the model has not read these passages yet."""
    found = cache.get(_key(fact, turns))
    return None if found is None else tuple(found)


def read_and_remember(fact: str, turns) -> tuple[int, ...] | None:
    """For the worker. None when the model cannot be used now, so that it is tried again another time."""
    found = known(fact, turns)
    if found is None:
        try:
            found = read(fact, turns)
        except embedded.EmbeddedInferenceError:
            return None
        cache.set(_key(fact, turns), list(found), KEEP_S)
    return found
