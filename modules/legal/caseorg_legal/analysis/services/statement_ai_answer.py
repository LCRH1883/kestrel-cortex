"""AI may suggest an answer to "Do these two agree?". It never gives one: a person accepts, edits or dismisses it.

The on-device model reads the two quotes, who said them and when, and nothing else. What it makes of them is stored as an
ordinary "inconsistency" suggestion (``GraphSuggestion``) that names the group and the answer. Accepting it, on the page
or in the Inbox, saves that person's own answer through ``statement_answers.save``. It only ever suggests that the two
agree or that they conflict; anything it is unsure of gives no suggestion.

It is off. A language is named in CASEORG_STATEMENT_ANSWER_LANGUAGES only after it passes the limits written in
``tests/integration/qualify_statement_answers.py`` on a set by somebody who has not seen this code.
"""

from hashlib import sha256
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django_q.tasks import async_task

from caseorg_core.ai.services import embedded
from caseorg_core.chronology.services import View
from caseorg_core.review import policy
from caseorg_core.sync.identity import pk_for_uuid, uuid_for

from ..models import GraphSuggestion, StatementComparison, StatementPairAnswer
from . import statement_ai_checks as checks
from . import statement_ai_question as question
from . import statement_answers, suggestions
from .common import AnalysisError
from .language_switch import languages_of, switched_on
from .link_literal_direction import instruction_content

RULE = "statement-answer-v1"
# A copy that does not know this kind would show it as two passages to compare, and Accept there would make a task.
CAPABILITY = "statement-suggestions-v1"
SWITCH = "CASEORG_STATEMENT_ANSWER_LANGUAGES"
TASK = "caseorg_legal.analysis.services.statement_ai_answer.work_out"
OFF, WAITING, READY, NONE = "off", "waiting", "ready", "none"
TEXT_LIMIT = 1000
# Average log-odds both orders must reach (1.5 is about 82%).
SURE_ENOUGH = {"en": 1.5, "ko": 1.5}
WAIT_S = 5 * 60  # A job lost with its worker may be asked for again after this.
KEEP_S = 30 * 24 * 3600

Answer = StatementPairAnswer.Answer


def enabled(*quotes: str) -> bool:
    """The switch, this machine's opt-in to the local model, and the model itself."""
    from caseorg_core.ai.services import local_settings

    return (languages_of(*quotes) <= switched_on(SWITCH) and local_settings.enabled("facts") and embedded.available())


def ask_model(first, second, *, choose=None) -> str | None:
    """"agrees", "conflicts" or None, for two (words, who, day). Looks at no switch: only the worker and the offline
    measurement call this. Raises ``EmbeddedInferenceError`` when the model is not there."""
    quotes = [first[0].strip(), second[0].strip()]
    if not all(quotes) or max(map(len, quotes)) > TEXT_LIMIT or any(map(instruction_content, quotes)):
        return None
    if any(map(checks.uncertain, quotes)) or checks.different_steps(*quotes):
        return None
    choose = choose or embedded.choose
    scores = [choose(question.messages(first, second, layout=i), tuple(question.ANSWERS)) for i in question.LAYOUTS]
    answer, sure = question.verdict(scores)
    languages = languages_of(*quotes)
    limit = max(SURE_ENOUGH[language] for language in languages)
    if answer == Answer.NOT_SETTLED or sure < limit:
        if languages != {"ko"} or not question.recheck_agreement(first, second, scores, choose, limit):
            return None
        answer = Answer.AGREES
    elif answer == Answer.CONFLICTS and languages == {"ko"}:
        if not question.confirm_conflict(first, second, choose, limit):
            return None
    # The app's own date rule and figures win over the model.
    return None if answer == Answer.AGREES and checks.speaks_against_agreeing(first, second) else answer


# ------------------------------------------------------------------ the pair


def _anchor(account):
    return account.evidence_use.anchor if account.evidence_use else account.anchor


def _pair(group, view, user, first: int, second: int):
    """The two statements, or None when the group or one of them is not there for this person."""
    by_id = {a.pk: a for a in statement_answers.available_members(group, view, user) or []}
    if first == second or first not in by_id or second not in by_id:
        return None
    return by_id[first], by_id[second]


def _readable(user, proceeding, pair) -> bool:
    """Both quotes may be read by AI on this computer."""
    local = suggestions.Resolver(proceeding, user, policy.LOCAL_AI)
    return all(local.anchor_ok(_anchor(a)) for a in pair)


def _asked(account):
    return statement_answers.quote_of(account), account.party.name if account.party else "", account.recorded_on


def _key(group, pair) -> str:
    parts = [RULE, "comparison-v3", embedded.MODEL_ID, str(group.pk), *sorted(str((a.pk, *_asked(a))) for a in pair)]
    return "statement-answer:" + sha256("\x1f".join(parts).encode()).hexdigest()


def _refs(pair) -> set[str]:
    return {f"anchor:{_anchor(a).pk}" for a in pair}


def names_its_passages(sg) -> bool:
    """The numbers in a suggestion are this computer's. One made on another computer names other passages here, so it
    must match its citations, which travel by identity, or it is not used."""
    payload = sg.payload or {}
    return ({payload.get("a"), payload.get("b")} == {f"anchor:{c.anchor_id}" for c in sg.citations.all()})


def _current(sg) -> bool:
    return names_its_passages(sg) and all(c.anchor and c.quote == c.anchor.quote for c in sg.citations.all())


def _made(group):
    """Suggestions made for the group that still stand on the words they were made on, newest first."""
    uid = uuid_for(group)
    rows = GraphSuggestion.objects.filter(proceeding=group.proceeding, rule=RULE, payload__comparison=str(uid)) \
        .prefetch_related("citations__anchor").order_by("-id")
    return [sg for sg in rows if _current(sg)]


def waiting_for(group, members) -> list[dict]:
    """Suggestions nobody has decided, for the page. ``members`` are the statements this person may read."""
    if not switched_on(SWITCH):
        return []
    at = {f"anchor:{_anchor(a).pk}": a.pk for a in members}
    return [{"id": sg.local_id, "revision": sg.revision, "answer": sg.payload["answer"], "note": sg.payload["note"],
             "first": at[sg.payload["a"]], "second": at[sg.payload["b"]]}
            for sg in _made(group) if sg.status == GraphSuggestion.Status.PROPOSED
            and sg.payload["a"] in at and sg.payload["b"] in at]


# ------------------------------------------------------------------ asking


def ask(user, group, *, first: int, second: int) -> dict:
    """A person asked for a suggestion. The worker is asked once and the caller looks again."""
    pair = _pair(group, View(group.proceeding), user, first, second)
    if pair is None or not enabled(*map(statement_answers.quote_of, pair)) or not _readable(user, group.proceeding, pair):
        return {"state": OFF}
    key = _key(group, pair)
    if cache.add(key, {"state": WAITING}, WAIT_S):
        async_task(TASK, user.pk, group.pk, first, second)
    return cache.get(key) or {"state": WAITING}


def work_out(user_id, group_id, first, second):
    """Worker entry point. Everything is checked again: access may have changed since the question was asked."""
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    group = StatementComparison.objects.select_related("proceeding").filter(pk=group_id).first()
    pair = _pair(group, View(group.proceeding), user, first, second) if user and group else None
    if pair is None or not enabled(*map(statement_answers.quote_of, pair)) or not _readable(user, group.proceeding, pair):
        return
    key = _key(group, pair)
    try:
        answer = ask_model(*map(_asked, pair))
    except embedded.EmbeddedInferenceError:
        cache.delete(key)
        return
    if answer is None:
        cache.set(key, {"state": NONE}, KEEP_S)
        return
    with transaction.atomic():
        StatementComparison.objects.select_for_update().get(pk=group.pk)
        # One suggestion for the same words: a dismissed one is not made again.
        if not any({sg.payload["a"], sg.payload["b"]} == _refs(pair) for sg in _made(group)):
            a, b = (f"anchor:{_anchor(x).pk}" for x in pair)
            suggestions.propose(
                group.proceeding, user,
                {"kind": "inconsistency", "payload": {"a": a, "b": b, "answer": answer, "comparison": str(uuid_for(group))},
                 "citations": [{"ref": ref, "role": "describes"} for ref in (a, b)]},
                origin=GraphSuggestion.Origin.AI, rule=RULE, provider_name="On-device AI", model_id=embedded.MODEL_ID,
                destination=policy.LOCAL_AI)
    cache.set(key, {"state": READY}, KEEP_S)


# ------------------------------------------------------------------ in a suggestion


def needs_capability(change: dict) -> bool:
    fields = change.get("fields") or {}
    return change.get("model") == GraphSuggestion._meta.label and (
        fields.get("rule") == RULE or "answer" in (fields.get("payload") or {}))


def _group(proceeding, uid):
    try:
        pk = pk_for_uuid(StatementComparison, UUID(str(uid)))
    except ValueError:
        return None
    return StatementComparison.objects.filter(proceeding=proceeding, pk=pk).first() if pk else None


def payload(p: dict, r, problems: list) -> dict:
    """The two extra fields of an "inconsistency" that suggests an answer (``suggestions._payload_inconsistency``)."""
    answer = suggestions._choice(p, "answer", Answer.values)
    if _group(r.proceeding, p.get("comparison")) is None:
        problems.append({"code": "unavailable", "message": "The statement comparison is not available to this proceeding."})
    return {"answer": answer, "comparison": str(p.get("comparison") or "")[:36]}


def accept(ctx):
    """The person's own answer, with the note as its reason. Called inside the review's transaction."""
    group = _group(ctx.proceeding, ctx.payload.get("comparison"))
    if group is None or not names_its_passages(ctx.sg):
        raise AnalysisError(statement_answers.UNAVAILABLE, 409, "unavailable")
    if not _current(ctx.sg):
        raise AnalysisError(statement_answers.QUOTE_CHANGED, 409, "quote_changed")
    view = View(ctx.proceeding)
    at = {f"anchor:{_anchor(a).pk}": a for a in statement_answers.available_members(group, view, ctx.user) or []}
    pair = [at.get(ctx.payload.get(side)) for side in ("a", "b")]
    if None in pair:
        raise AnalysisError(statement_answers.UNAVAILABLE, 409, "unavailable")
    reason = str(ctx.payload.get("note") or "").strip()
    if len(reason) > StatementPairAnswer._meta.get_field("reason").max_length:
        raise AnalysisError("Keep the reason under 500 characters.")
    row = statement_answers.save(
        group, view, ctx.user, first=pair[0].pk, second=pair[1].pk, answer=ctx.payload["answer"], reason=reason,
        quote_hashes=[statement_answers.fingerprint(statement_answers.quote_of(a)) for a in pair])
    # No group number in the address: it differs between computers.
    return ("statement_answer", row.pk, f"Your answer: {row.get_answer_display()}",
            f"/c/{ctx.code}/analysis/statement-comparisons")
