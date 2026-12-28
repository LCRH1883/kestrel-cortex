"""Suggest whether a passage supports or contradicts a fact with the on-device model.

The exact-wording rules answer first. The model is then asked twice, in two layouts with different worked examples. An
answer it is sure enough of on average is checked: the passage does not talk to a computer, no number or name speaks
against it, and the model reaches the same direction when it compares fact and passage in writing, twice, without a gap
between them (``link_ai_direction_written``). Anything else gives no direction. The result is always a suggestion for
a person to accept. It is off unless a language is named in CASEORG_AI_DIRECTION_LANGUAGES.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from caseorg_core.platform import document_intelligence as rollout

from . import link_ai_direction_checks as checks
from . import link_ai_direction_question as question
from . import link_ai_direction_written as written
from .language_switch import languages_of, switched_on
from .link_literal_direction import ASSERTION_RULE, LiteralAssertion, classify_literal, instruction_content

AI_RULE = "selected-claim-ai-direction-v4"
SWITCH = "CASEORG_AI_DIRECTION_LANGUAGES"
DECISIVE = frozenset({"supports", "contradicts"})
TEXT_LIMIT = 1000
# Average log-odds the model must reach, set on the practice pairs. Raise a value for fewer wrong answers.
SURE_ENOUGH = {"en": 1.25, "ko": 0.4}
# How many of the two written comparisons may name a gap. In Korean the model often repeats there why the answer is "no".
GAPS = {"en": 0, "ko": 1}
MACHINE_LIMIT = -2.5  # Above this the text may be talking to a computer. Ordinary passages score about -5.


@dataclass(frozen=True)
class DirectionSuggestion:
    """``direction`` is supports, contradicts or None. ``ai_suggested`` tells the screen to label the answer."""

    direction: str | None
    reason: str = ""
    ai_suggested: bool = False
    rule: str = ""
    model_id: str = ""


def enabled(fact: str, passage: str) -> bool:
    """The switch, the shared linking switch, this machine's opt-in to the local model, and the model itself."""
    if not languages_of(fact, passage) <= switched_on(SWITCH) or not rollout.enabled(rollout.Feature.EVIDENCE_LINKING):
        return False
    from caseorg_core.ai.services import embedded, local_settings

    return local_settings.enabled("facts") and embedded.available()


def ask_model(fact: str, passage: str, *, writer: str = "", document: str = "", on: date | None = None,
              choose: Callable | None = None, write: Callable | None = None) -> DirectionSuggestion:
    """Ask without looking at the switch. Only ``suggest`` and the offline measurement call this."""
    from caseorg_core.ai.services import embedded

    fact, passage, writer = fact.strip(), passage.strip(), writer.strip()
    if not fact or not passage or max(len(fact), len(passage)) > TEXT_LIMIT:
        return DirectionSuggestion(None, "length")
    if not writer:
        return DirectionSuggestion(None, "writer")  # Never measured without one: "I" would mean nobody.
    if instruction_content(passage) or instruction_content(fact):
        return DirectionSuggestion(None, "instruction")
    if reason := checks.objection(fact, passage, writer):
        return DirectionSuggestion(None, reason)
    choose, write = choose or embedded.choose, write or embedded.write_then_choose
    context = {"writer": writer, "document": document, "on": on}
    try:
        results = [choose(question.messages(fact, passage, layout=layout, **context), tuple(question.ANSWERS))
                   for layout in question.LAYOUTS]
        direction, sure = question.verdict(results)
        languages = languages_of(fact, passage)
        if not direction or sure < max(SURE_ENOUGH[language] for language in languages):
            return DirectionSuggestion(None, "model_unsure")
        safety = choose(question.machine_messages(passage), question.YES_NO)
        if not question.valid_scores(safety, question.YES_NO):
            return DirectionSuggestion(None, "model_unsure")
        if question.sureness(safety, "Y") > MACHINE_LIMIT:
            return DirectionSuggestion(None, "instruction")
        # A single counterexample can disprove a claim about everyone, but a
        # statement covering a subgroup cannot establish the whole claim.
        if direction == "supports" and checks.narrower_scope(fact, passage):
            return DirectionSuggestion(None, "scope")
        if not written.agrees(direction, fact, passage, write=write,
                              gaps=min(GAPS[language] for language in languages), **context):
            return DirectionSuggestion(None, "model_unsure")
    except embedded.EmbeddedInferenceError:
        return DirectionSuggestion(None, "model_unavailable")
    return DirectionSuggestion(direction, "", True, AI_RULE, embedded.MODEL_ID)


def suggest(fact: str, passage: str, *, writer: str = "", document: str = "", on: date | None = None,
            sender: str | None = None, prepared: LiteralAssertion | None = None,
            choose: Callable | None = None, write: Callable | None = None) -> DirectionSuggestion:
    """The wording rules win whenever they answer. ``sender`` is the verified sender the rules already use."""
    literal = classify_literal(fact, passage, sender=sender, prepared=prepared)
    if literal.direction in DECISIVE:
        return DirectionSuggestion(literal.direction, rule=ASSERTION_RULE)
    if not enabled(fact, passage):
        return DirectionSuggestion(None, "off")
    return ask_model(fact, passage, writer=writer or sender or "", document=document, on=on, choose=choose,
                     write=write)
