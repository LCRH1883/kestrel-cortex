"""Pick the few groups of passages worth reading together for one fact. Wording only finds them; the model reads them."""

from datetime import date, timedelta

from .link_combination_cover import covers, share
from .link_combination_fact import Fact, Turn

WINDOW = 8  # passages read at once
WINDOWS = 6  # groups read for one fact
SPAN = timedelta(days=120)  # within one thread; documents that belong together can be years apart
_BEFORE = 1  # messages before the first one that shares the fact's wording
_TEXT = 2400  # letters in one group, so that the question fits the model
_ONE_THREAD = 3  # passages of one thread in a group from several documents


def _fits(rows: list[Turn], span: timedelta | None = None) -> list[Turn]:
    kept, size = [], 0
    for turn in rows[:WINDOW]:
        size += len(turn.text)
        if size > _TEXT or (span and kept and kept[0].on and turn.on and turn.on - kept[0].on > span):
            break
        kept.append(turn)
    return kept


def _runs(rows: list[Turn]) -> list[list[Turn]]:
    """A thread, cut wherever something in between cannot be read: a reply after it may answer that instead."""
    parts: list[list[Turn]] = [[]]
    for turn in rows:
        if turn.text and turn.source is not None:
            parts[-1].append(turn)
        else:
            parts.append([])
    return [part for part in parts if len(part) > 1]


def reply_parents(rows):
    """Positions only. A missing, duplicate or forward reference is not a usable reply."""
    positions = {}
    for i, row in enumerate(rows):
        for key in row.ids:
            identity = (row.thread, key)
            positions[identity] = i if identity not in positions else -1
    for i, row in enumerate(rows):
        if not row.reply_to:
            yield None
            continue
        targets = {positions.get((row.thread, key), -1) for key in row.reply_to}
        yield next(iter(targets)) if len(targets) == 1 and max(targets) < i else -1


def windows(fact: Fact, turns: list[Turn]) -> list[tuple[Turn, ...]]:
    """Most promising first. Every group has at least two passages."""
    held = {id(turn): covers(fact.needs, turn) for turn in turns if turn.text}
    threads: dict[str, list[Turn]] = {}
    for turn in turns:
        threads.setdefault(turn.thread, []).append(turn)
    found = []
    for rows in threads.values():
        rows.sort(key=lambda turn: (turn.order, turn.on or date.min))
        for part in _runs(rows):
            parents = list(reply_parents(part))
            covered = set()
            start = 0
            while start < len(part):
                first = next((i for i in range(start, len(part)) if held[id(part[i])]), None)
                if first is None:
                    break
                left = start if len(part) - start <= WINDOW else max(start, first - _BEFORE)
                window = _fits(part[left:left + WINDOW], SPAN)
                end = left + len(window)
                if end <= first:
                    # The preamble hit the date or size limit. Retry at the match,
                    # skipping it only if that message alone exceeds the limit.
                    start = first if left < first else first + 1
                    continue
                if len(window) > 1:
                    found.append(tuple(window))
                    covered.update(i for i in range(left, end) if parents[i] is not None and parents[i] >= left)
                # Keep a matching last message with the next reply, always advancing.
                start = end - 1 if len(window) > 1 and end < len(part) else end
            # Keep all intervening context whenever it fits. Only form a
            # separate pair when the window cut the recorded reply off.
            for i, parent in enumerate(parents):
                if parent is None or parent < 0 or i in covered:
                    continue
                pair = [part[parent], part[i]]
                if any(held[id(row)] for row in pair) and len(_fits(pair, SPAN)) == 2:
                    found.append(tuple(pair))
    found += _across(fact, turns, held)
    worth = {window: share(set().union(*(held[id(turn)] for turn in window)), fact.needs) for window in found}
    return sorted(worth, key=worth.get, reverse=True)[:WINDOWS]


def _stretches(turns) -> dict[int, tuple[str, str]]:
    """For each passage, its conversation and the stretch of it that can be read without a hole."""
    found, holes = {}, {}
    for turn in sorted(turns, key=lambda turn: (turn.thread, turn.order)):
        if turn.source is None or not turn.text:
            holes[turn.thread] = holes.get(turn.thread, 0) + 1
        # In a chat or transcript the part after the last ":" counts the stretches between messages this user may not read.
        split = turn.author and not turn.thread.startswith("mail:")
        conversation = turn.thread.rpartition(":")[0] if split else ""
        found[id(turn)] = (conversation or turn.thread, f"{turn.thread}#{holes.get(turn.thread, 0)}")
    return found


def _across(fact: Fact, turns, held) -> list[tuple[Turn, ...]]:
    """The passages that say most of the fact, when they come from more than one thread or document.

    Of one conversation only one stretch is used: a message after a hole may answer what is missing there.
    """
    best, per, used, stretch = [], {}, {}, _stretches(turns)
    ranked = sorted((turn for turn in turns if turn.source is not None and held.get(id(turn))),
                    key=lambda turn: -share(held[id(turn)], fact.needs))
    for turn in ranked:
        conversation, part = stretch[id(turn)]
        if len(best) < WINDOW - 2 and per.get(turn.thread, 0) < _ONE_THREAD and used.setdefault(conversation, part) == part:
            per[turn.thread] = per.get(turn.thread, 0) + 1
            best.append(turn)
    if len(per) < 2:
        return []
    window = _fits(sorted((turn for turn in turns if turn in best), key=lambda turn: turn.on or date.min))
    return [tuple(window)] if len({turn.thread for turn in window}) > 1 else []
