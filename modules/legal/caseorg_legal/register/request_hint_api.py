"""Messages that may ask for something (``request_hints``): marks for the list, the sentence for the open message, and
a person's "Not a request". A hint makes no request by itself.

The sentence is given only with its own message: the list gets labels and who seems to ask, nothing of the text.
"""

from __future__ import annotations

from hashlib import sha1
from pathlib import Path
from time import perf_counter

from django.core.cache import cache
from django.db.models import F
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import Correspondence, EmailMessage
from caseorg_core.correspondence.services import first_line, visibility
from caseorg_core.correspondence.services.first_line import newest_runs, run_text
from caseorg_core.documents import scope

from . import request_hints as rule
from .request_models import CorrespondenceRequest, NotARequest

READ = 8000  # characters read from the start of each part
BUDGET, BATCH = 0.2, 50  # seconds one answer spends on messages not read yet, and how many it reads at a time
KEEP = 90 * 24 * 3600  # seconds; written again whenever a message is read
Direction = Correspondence.Direction
ASKED_BY = {Direction.INCOMING: "them", Direction.OUTGOING: "you"}
OTHER_SIDE = {Direction.INCOMING: Direction.OUTGOING, Direction.OUTGOING: Direction.INCOMING}


def _mailing(headers) -> bool:
    """Sent to a list, or by a machine that answers by itself."""
    for name, value in headers or []:
        name, value = str(name).lower(), str(value).strip().lower()
        if name == "list-unsubscribe" or (name == "precedence" and value in {"bulk", "list", "junk"}) or (
                name == "auto-submitted" and value.startswith("auto-replied")):
            return True
    return False


def _candidates(proceeding, label: str | None = None) -> dict[int, tuple[str, str]]:
    """``{version id: (label, direction)}``, newest first, of the visible emails that could have a hint. Always worked
    out afresh, without reading any text.

    Left out: a message already tracked as a request (open or closed), one a person dismissed, one of unknown
    direction, and one with a later message from the other side in its visible thread.
    """
    rows = list(visibility.mailbox(proceeding).filter(email__isnull=False, direction__in=list(ASKED_BY)).order_by(
        F("sent_at").desc(nulls_last=True), "-pk").values_list(
        "evidence_item_id", "evidence_item__label", "direction", "sent_at", "email__conversation_id",
        "email__native_version_id"))
    latest: dict[tuple, object] = {}
    for _item, _label, direction, sent_at, conversation, _version in rows:
        if conversation and sent_at:
            latest[conversation, direction] = max(sent_at, latest.get((conversation, direction), sent_at))
    done = set(CorrespondenceRequest.objects.filter(
        origin__proceeding=proceeding, origin__source_email__isnull=False).values_list("origin__source_email_id", flat=True))
    done.update(NotARequest.objects.filter(proceeding=proceeding, dismissed=True).values_list("evidence_item_id", flat=True))
    wanted = {}
    for item, name, direction, sent_at, conversation, version in rows:
        answer = latest.get((conversation, OTHER_SIDE[direction])) if conversation else None
        if item not in done and label in (None, name) and not (answer and sent_at and answer > sent_at):
            wanted[version] = (name, direction)
    return wanted


def _read(runs: dict[int, int]) -> dict[int, str]:
    """``{run id: the sentence that seems to ask, or ""}`` for ``{version id: run id}``. A mailing asks nothing."""
    mailings = {runs[version] for version, headers in EmailMessage.objects.filter(
        native_version_id__in=list(runs)).values_list("native_version_id", "headers") if _mailing(headers)}
    texts = run_text(runs.values(), READ)
    return {run: "" if run in mailings else rule.asks(texts.get(run, [])) for run in runs.values()}


def _rule_mark() -> str:
    """Changes whenever the code that decides changes, so that nothing worked out by older code is used."""
    code = b"".join(Path(module.__file__).read_bytes() for module in (rule, first_line))
    return sha1(code + str(READ).encode()).hexdigest()[:12]


RULE_MARK = _rule_mark()


def marks(proceeding) -> tuple[dict[str, str], bool]:
    """``({label: who seems to ask}, whether some messages are still to be read)``.

    What the wording of a finished run says is remembered per run in the shared cache, as a language or "": never the
    words, a label or who may read it. New messages are read newest first for ``BUDGET`` seconds; the screen asks again
    for the rest.
    """
    if not rule.ON:
        return {}, False
    wanted = _candidates(proceeding)
    runs = newest_runs(wanted)
    key = f"request-hints:{RULE_MARK}:{proceeding.pk}"
    known: dict[int, str] = cache.get(key) or {}
    unread = [version for version in wanted if version in runs and runs[version] not in known]
    if unread:
        until, read = perf_counter() + BUDGET, {}
        while unread and (not read or perf_counter() < until):
            batch, unread = unread[:BATCH], unread[BATCH:]
            found = _read({version: runs[version] for version in batch})
            read.update({run: rule.language(sentence) if sentence else "" for run, sentence in found.items()})
        known = {**(cache.get(key) or {}), **read}  # another window may have read some meanwhile
        if len(known) > 2 * len(runs) + 1000:  # replaced runs and messages no longer in the case
            current = set(runs.values())
            known = {run: found for run, found in known.items() if run in current}
        cache.set(key, known, KEEP)
    return {name: ASKED_BY[direction] for version, (name, direction) in wanted.items()
            if known.get(runs.get(version)) in rule.ON}, bool(unread)


def sentence(proceeding, label: str) -> dict | None:
    """``{asked_by, quote}`` of one message. Reads the text of that message only."""
    if not rule.ON:
        return None
    for version, (_name, direction) in _candidates(proceeding, label).items():
        for quote in _read(newest_runs([version])).values():
            if quote and rule.language(quote) in rule.ON:
                return {"asked_by": ASKED_BY[direction], "quote": quote}
    return None


@api_view(["GET"])
def request_hints(request, code):
    hints, more = marks(get_object_or_404(Proceeding, code=code))
    return Response({"on": bool(rule.ON), "hints": hints, "more": more})


class AnswerInput(serializers.Serializer):
    dismissed = serializers.BooleanField()


@api_view(["GET", "POST"])
def request_hint(request, code, label):
    """GET: the sentence. POST ``{dismissed}``: "Not a request", or its Undo."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    if not visibility.mailbox(proceeding).filter(evidence_item=item, email__isnull=False).exists():
        raise Http404
    if request.method == "POST":
        form = AnswerInput(data=request.data)
        form.is_valid(raise_exception=True)
        NotARequest.objects.update_or_create(proceeding=proceeding, evidence_item=item, defaults={
            "dismissed": form.validated_data["dismissed"], "updated_by": request.user})
        return Response(form.validated_data)
    hint = sentence(proceeding, item.label)
    if hint:
        # The words of a message that is not for court are not copied into a request, which other screens show.
        hint["copy"] = not scope.flags_for(proceeding, item)
    return Response({"hint": hint})
