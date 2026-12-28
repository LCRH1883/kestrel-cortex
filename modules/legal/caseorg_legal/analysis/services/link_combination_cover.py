"""Which parts of a fact a passage says."""

from .link_combination_fact import Need, Turn, hits


def covers(needs, turn: Turn) -> set[Need]:
    return {need for need in needs if hits(need, turn)}


def share(found, needs) -> float:
    whole = sum(need.weight for need in needs)
    return sum(need.weight for need in needs if need in found) / whole if whole else 0.0


def labels(needs) -> str:
    return ", ".join(sorted(need.label for need in needs)) or "the rest of the fact"
