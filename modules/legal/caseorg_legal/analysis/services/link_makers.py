"""Who made an evidence link that waits for a person: a wording rule of this app, or an AI model.

Only the rules listed here may be called "Rule". They compare words, references and ledger rows. Passages a model read
or found by meaning, and any rule that is not listed, stay "AI model".
"""

import re

WORDING_RULES = frozenset({
    "selected-claim-literal",  # an exact reference or phrase
    "selected-claim-text",  # the same statement in other files
    "selected-claim-ranked-text",  # related wording
    "selected-claim-literal-assertion",  # says the same, or the opposite, word for word
    "selected-claim-chat-receipt",  # "I received ..." from the person the fact is about
    "selected-claim-ledger-credit",  # a credit in a ledger row
})
_REVISION = re.compile(r"-v\d+$")


def made_by(rule: str, reason: str) -> str:
    """``rule`` or ``ai``. ``reason`` is the proposal's stored rationale.

    A link saved after a person chose between copies of one file keeps the literal rule and no reason, however its
    passage was found (``link_copy_selection.choose``). The app cannot tell, so it does not claim a rule.
    """
    return "rule" if reason and _REVISION.sub("", rule) in WORDING_RULES else "ai"
