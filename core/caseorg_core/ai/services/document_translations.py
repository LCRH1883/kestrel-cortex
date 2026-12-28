"""AI agents may suggest a translation of a document or page; accepted, it is shown beside the original.

The suggestion holds only the version's portable id, the page and the language. The text is a ``DocumentTranslation``
row (see ``ai.translation_models``). Every read checks ``documents.scope`` and ``review.policy`` again. Chats are left
out: their messages have translations of their own, and single messages can be withheld.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db import transaction
from django.http import Http404

from caseorg_core.ai.models import DocumentTranslation, Proposal
from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.services.translations import LANGUAGE_RE
from caseorg_core.citations.services import current_run
from caseorg_core.documents import scope as doc_scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy
from caseorg_core.sync.identity import pk_for_uuid, uuid_for

from . import left_out
from . import scope as ai_scope
from .left_out_text import UNTRANSLATED
from .proposals import ProposalError, create_proposal, register_proposal_handler
from .tools import register_tools

OBJECT_TYPE = DocumentTranslation._meta.label
CAPABILITY = "document-translations-v1"
MAX_CHARS = 60_000
NOT_HERE = "The document or the translated text is not on this copy of the case."

TOOL_DEFINITION = {
    "name": "propose_translation",
    "description": "Propose a translation of one page of a document, or of a whole short document, for human review. "
                   "Read all of the text with open_passage first (follow next_offset) and translate all of it, adding "
                   "nothing. Accepted, it is shown beside the original, marked as an AI translation; the original "
                   "never changes. Not for chats.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "label": {"type": "string", "description": "Evidence label (e.g. EV-0001)"},
            "version": {"type": "integer", "minimum": 1, "default": 1},
            "page": {"type": "integer", "minimum": 1,
                     "description": "The page translated. Leave out only when the text is of the whole document."},
            "language": {"type": "string", "description": "Language translated into, as a code: en, ko, fr-CA"},
            "text": {"type": "string", "maxLength": MAX_CHARS},
            "rationale": {"type": "string", "description": "Anything the reviewer should check, e.g. unclear words"},
        },
        "required": ["label", "language", "text"],
    },
}


def _text(value) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        raise ProposalError("The translation is empty.")
    if len(text) > MAX_CHARS:
        raise ProposalError(f"The translation is longer than {MAX_CHARS} characters. Translate one page at a time.")
    return text


def _version_for(proceeding: Proceeding, payload: dict[str, Any]) -> DocumentVersion | None:
    """The suggestion's document version, if it is on this copy and visible in this case."""
    try:
        pk = pk_for_uuid(DocumentVersion, UUID(str(payload.get("version_uuid") or "")))
    except ValueError:
        return None
    return doc_scope.all_visible_versions(proceeding).filter(pk=pk).select_related("evidence_item").first()


def _orders_at(version: DocumentVersion, page) -> list[dict]:
    """The pages translated whose text gives orders to an AI."""
    run = current_run(version)
    blocks = run.blocks.all() if run else []
    rows = blocks if page is None or run is None else blocks.filter(page=page)
    return left_out.places([{"label": version.evidence_item.label, "version": version.number, "page": b.page or 1,
                             "anchor_id": None} for b in rows if left_out.spans(b.text or "")])


def _marked(text: str, version: DocumentVersion, page) -> str:
    """The suggested text with a marker for what its AI was not given. An agent that says nothing about it still gets
    one, at the top: where the part stood is then not known."""
    text = text.replace(left_out.NOTE, UNTRANSLATED)
    if UNTRANSLATED in text or not _orders_at(version, page):
        return text
    return f"{UNTRANSLATED}\n\n{text}"


def _not_translated(row: DocumentTranslation) -> dict[str, Any]:
    return {"left_out": _orders_at(row.version, row.page)} if UNTRANSLATED in row.text else {}


def _permitted(user, proceeding, version, destination, privilege_override=None) -> bool:
    return ai_scope.decide_version(
        user, version, proceeding, destination=destination, privilege_override=privilege_override,
    ).allowed


def _validate(user, proceeding: Proceeding, payload: dict[str, Any], *, destination=policy.LOCAL_AI,
              privilege_override=None) -> dict[str, Any]:
    version = _version_for(proceeding, payload)
    if version is None:
        raise ProposalError("Document version not found or not permitted in this scope.", 404)
    if not _permitted(user, proceeding, version, destination, privilege_override):
        raise ProposalError("This document is not permitted here.", 403)
    if version.kind == DocumentVersion.Kind.CHAT:
        raise ProposalError("Chats have translations of their own. Use the chat's Translation tab.")
    language = str(payload.get("language") or "").strip()
    if len(language) > 35 or not LANGUAGE_RE.match(language):
        raise ProposalError("Give the language as a code such as en, ko or fr-CA.")
    page = payload.get("page")
    if page is not None:
        run = current_run(version) if type(page) is int and page > 0 else None
        if run is None or not run.blocks.filter(page=page).exists():
            raise ProposalError(f"Page {page} was not found. Leave the page out for a document without pages.", 404)
    return {"version_uuid": str(uuid_for(version)), "page": page, "language": language}


def _tool_propose(args: dict, *, user, proceeding: Proceeding, destination: str, provider_name: str = "",
                  model_id: str = "", privilege_override=None, agent_run=None, **_) -> dict[str, Any]:
    number = args.get("version", 1)
    item = doc_scope.named_item(proceeding, str(args.get("label") or "").strip())
    version = None
    if item is not None and type(number) is int:
        version = doc_scope.visible_versions(proceeding, item).filter(number=number).first()
    if version is None:
        return {"error": "Document version not found or not permitted in this scope.", "status": 404}
    page, language = args.get("page"), str(args.get("language") or "").strip()
    where = f"{item.label}, page {page}" if page is not None else item.label
    try:
        text = _text(args.get("text"))
        with transaction.atomic():
            proposal = create_proposal(
                user, proceeding, kind=Proposal.Kind.TRANSLATION, title=f"Translation of {where} ({language})",
                payload={"version_uuid": str(uuid_for(version)), "page": page, "language": language},
                rationale=str(args.get("rationale") or ""),
                citations=[{"label": item.label, "version": version.number, "page": page}],
                run=agent_run, provider_name=provider_name, model_id=model_id, destination=destination,
                privilege_override=privilege_override,
            )
            DocumentTranslation.objects.create(
                proceeding=proceeding, version=version, proposal=proposal, made_by=user,
                text=_marked(text, version, proposal.payload["page"]), page=proposal.payload["page"],
                language=proposal.payload["language"],
            )
    except ProposalError as exc:
        return {"error": str(exc), "status": exc.status}
    return {"proposal_id": proposal.id, "status": proposal.status, "kind": proposal.kind, "title": proposal.title,
            "label": item.label, "version": version.number,
            "note": "Saved as a pending proposal for human review; no case record was changed yet."}


def _suggested(proposal: Proposal) -> DocumentTranslation | None:
    return proposal.translations.filter(edited=False).order_by("id").first()


def _in_use(proposal: Proposal) -> DocumentTranslation | None:
    """The row this accepted suggestion names, which may not have arrived on this copy yet."""
    if proposal.status != Proposal.Status.ACCEPTED or proposal.created_object_type != OBJECT_TYPE:
        return None
    try:
        pk = pk_for_uuid(DocumentTranslation, UUID(proposal.created_object_id))
    except ValueError:
        return None
    return proposal.translations.filter(pk=pk).first()


def _accept_review(user, proposal: Proposal, raw: dict[str, Any]):
    """Only the wording can be edited: the document, page and language stay those of the suggestion."""
    payload = _validate(user, proposal.proceeding, proposal.payload or {}, destination=policy.UI)
    row = _suggested(proposal)
    if row is None:
        raise ProposalError(NOT_HERE, 409)
    text = _text(raw.get("text", row.text))
    if text != row.text:
        row = DocumentTranslation.objects.create(
            proceeding=row.proceeding, version=row.version, proposal=proposal, page=row.page, language=row.language,
            text=text, edited=True, made_by=user,
        )
    identity = uuid_for(row)
    if identity is None:
        raise ProposalError("Could not identify the translation.", 409)
    summary = {"label": row.version.evidence_item.label, "version": row.version.number, "page": row.page}
    note = "Saved with the document. Open its Details tab in the reader to see it."
    return payload, (OBJECT_TYPE, str(identity), {**summary, "note": note}), summary


def _accept(user, proceeding: Proceeding, payload: dict[str, Any]):
    raise ProposalError(NOT_HERE, 409)  # every translation is accepted through ``_accept_review``


def _render(user, proposal: Proposal, destination: str):
    """(payload, citations, withheld, refusal reason): the document named and the text read for this reader."""
    stored = proposal.payload or {}
    payload = {"page": stored.get("page"), "language": stored.get("language")}
    citations = ai_scope.filter_citations(user, proposal.proceeding, proposal.citations or [], destination=destination)
    version = _version_for(proposal.proceeding, stored)
    if version is None or not _permitted(user, proposal.proceeding, version, destination):
        return payload, citations, False, NOT_HERE  # it can still be rejected
    payload |= {"label": version.evidence_item.label, "document": version.evidence_item.title,
                "version": version.number}
    row = _in_use(proposal) or _suggested(proposal)
    if row is None:
        return payload, citations, False, NOT_HERE
    return payload | {"text": row.text, **_not_translated(row)}, citations, False, ""


def for_version(user, proceeding: Proceeding, label: str, number: int | None) -> dict[str, Any]:
    """The accepted translations of one version: the last one accepted for each page and language."""
    item = doc_scope.item_or_404(proceeding, label)
    versions = doc_scope.visible_versions(proceeding, item)
    version = (versions.filter(number=number) if number else versions.order_by("-number")).first()
    if version is None or not _permitted(user, proceeding, version, policy.UI):
        raise Http404
    found: dict[tuple, dict] = {}
    accepted = (Proposal.objects.filter(proceeding=proceeding, kind=Proposal.Kind.TRANSLATION,
                                        status=Proposal.Status.ACCEPTED, translations__version=version)
                .select_related("reviewed_by").distinct().order_by("reviewed_at", "id"))
    for proposal in accepted:
        row = _in_use(proposal)
        if row is None or row.version_id != version.pk:
            continue
        found[(row.page, row.language)] = {
            "id": row.pk, "page": row.page, "language": row.language, "text": row.text, "edited": row.edited,
            **_not_translated(row),
            "provider_name": proposal.provider_name, "model_id": proposal.model_id,
            "accepted_by": proposal.reviewed_by.username if proposal.reviewed_by else "",
            "accepted_at": proposal.reviewed_at.isoformat() if proposal.reviewed_at else None,
        }
    rows = sorted(found.values(), key=lambda r: (r["page"] or 0, r["language"]))
    return {"label": item.label, "version": version.number, "translations": rows}


def needs_capability(change: dict) -> bool:
    """An older copy has no table for the text and no name for the suggestion."""
    return change.get("model") == OBJECT_TYPE or (
        change.get("model") == Proposal._meta.label
        and (change.get("fields") or {}).get("kind") == Proposal.Kind.TRANSLATION
    )


def register() -> None:
    register_tools({"propose_translation": _tool_propose}, [TOOL_DEFINITION])
    register_proposal_handler(
        Proposal.Kind.TRANSLATION, validate=_validate, accept=_accept, accept_review=_accept_review,
        render_review=_render,
    )
