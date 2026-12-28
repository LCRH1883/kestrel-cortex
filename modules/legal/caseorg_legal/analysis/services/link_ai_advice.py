"""What the on-device model makes of one waiting evidence suggestion, shown beside it as a labelled hint.

The hint is never stored with the suggestion, never synced and never changes it: a person reads the passage and chooses.
It is worked out in the worker, because the model is too large for the web process, and kept in the cache only. A hint
is given for whole chat messages and emails whose sender is known, when the wording rules gave no direction themselves
and both the fact and the passage may be read by local AI.
"""

import re
from hashlib import sha256

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django_q.tasks import async_task

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import embedded
from caseorg_core.chats.models import ChatMessage
from caseorg_core.correspondence.models import Correspondence, CorrespondenceParticipant
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy
from caseorg_legal.arguments.evidence_link_proposals import open_review
from caseorg_legal.arguments.models import EvidenceUse

from . import link_ai_direction as ai
from . import link_email_statement
from .link_semantic_matching import permitted_target
from .link_targets import read_claim_targets

TASK = "caseorg_legal.analysis.services.link_ai_advice.work_out"
OFF, WAITING, READY, NONE = "off", "waiting", "ready", "none"
UNSURE = "model_unsure"
KEPT_AS = "3"  # Raise it when the checks before the model change, so that kept answers are worked out again.
WAIT_S = 5 * 60  # A job lost with its worker may be asked for again after this.
PASSAGE_LIMIT = 200  # The pairs it was measured on are no longer than this.
KEEP_S = 30 * 24 * 3600
_HAS_NAME = re.compile(r"[^\W\d_]{2}")  # A phone number or a bare address does not say who wrote it.


def _chat_context(anchor):
    if len(anchor.segments) != 1:
        return None
    message = ChatMessage.objects.filter(
        run=anchor.run, block_id=anchor.segments[0].get("block_id"), kind=ChatMessage.Kind.TEXT, edited=False,
    ).first()
    if message is None or message.body_text != anchor.quote:
        return None
    return {"writer": message.sender, "document": "chat", "on": message.sent_at and message.sent_at.date()}


def _email_context(anchor):
    body = link_email_statement.body_with(anchor.version, anchor.run, anchor.quote)
    if not body or not link_email_statement.is_whole_text(body, anchor.quote):
        return None
    mail = Correspondence.objects.filter(email__native_version=anchor.version).first()
    senders = list(mail.participants.filter(role=CorrespondenceParticipant.Role.FROM)[:2]) if mail else []
    if len(senders) != 1:
        return None
    return {"writer": senders[0].display_name, "document": "email", "on": mail.sent_at and mail.sent_at.date()}


def _question(user, proceeding, proposal):
    """The fact, the passage and who wrote it, or None when no hint may or can be given."""
    review = open_review(user, proposal, policy.LOCAL_AI)
    if review is None:
        return None
    basis, anchor = review
    if (basis.claim_id is None or basis.direction != EvidenceUse.Direction.CONTEXT or not anchor.run_id
            or len(anchor.quote) > PASSAGE_LIMIT
            or not ai.enabled(basis.proposition.text, anchor.quote)):
        return None
    target = read_claim_targets(proceeding, for_matching=True, claim_local_id=basis.claim.local_id,
                                proposition_local_id=basis.proposition.local_id)
    if target is None or target["digest"] != basis.target_digest:
        return None
    fact = permitted_target(user, proceeding, target["propositions"][0])
    reader = {DocumentVersion.Kind.CHAT: _chat_context, DocumentVersion.Kind.EMAIL: _email_context}.get(anchor.version.kind)
    context = reader(anchor) if fact and reader else None
    if context is None or not _HAS_NAME.search(context["writer"]):
        return None
    return {"fact": fact, "passage": anchor.quote, **context}


def _key(asked) -> str:
    parts = [ai.AI_RULE, KEPT_AS, embedded.MODEL_ID, *(str(asked[name]) for name in ("fact", "passage", "writer", "document", "on"))]
    return "link-ai-advice:" + sha256("\x1f".join(parts).encode()).hexdigest()


def ask(user, proceeding, proposal) -> dict:
    """The hint when it is known. Otherwise the worker is asked for it once and the caller looks again."""
    asked = _question(user, proceeding, proposal)
    if asked is None:
        return {"state": OFF}
    key = _key(asked)
    if cache.add(key, {"state": WAITING}, WAIT_S):
        async_task(TASK, user.pk, proposal.pk)
    return cache.get(key) or {"state": WAITING}


def work_out(user_id, proposal_id):
    """Worker entry point. Everything is checked again: access may have changed since the question was asked."""
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    proposal = Proposal.objects.select_related("proceeding").filter(pk=proposal_id).first()
    asked = _question(user, proposal.proceeding, proposal) if user and proposal else None
    if asked is None:
        return
    result = ai.suggest(asked["fact"], asked["passage"], writer=asked["writer"], document=asked["document"], on=asked["on"])
    if result.reason == "model_unavailable":
        cache.delete(_key(asked))
        return
    known = result.ai_suggested and result.direction in ai.DECISIVE
    answer = {"state": READY, "direction": result.direction} if known else {"state": NONE}
    if result.reason == UNSURE:  # it read the words; the other reasons are not the model's
        answer["reason"] = UNSURE
    cache.set(_key(asked), answer, KEEP_S)
