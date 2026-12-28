"""Get the text of a decision that is already saved, or look for a newer text of it.

One press of a button is one request, and it holds the decision's citation (with the document type and language A2AJ
needs) and nothing else. The answer must be the same decision. A text that did not change saves nothing.
"""

from __future__ import annotations

from django.db import transaction

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.documents.volumes import VolumeOffline
from caseorg_legal.authorities.decision_text import got_by_app, open_copy
from caseorg_legal.authorities.models import Authority

from . import a2aj, services

SAVED, SAME, NEWER = "saved", "same", "newer"
FAILED = "The text couldn't be saved. Nothing was changed. Try again."
NOT_COVERED = ("A2AJ does not have this decision. Open it on CanLII or the court's site, then add a file you are "
               "allowed to keep.")


class Refused(a2aj.ResearchError):
    status = 409
    code = "copy_refused"


def get_copy(*, authority: Authority, user, proceeding: Proceeding) -> str:
    """Returns SAVED, SAME or NEWER. Everything that can refuse without asking A2AJ does so first."""
    a2aj.require_enabled()
    current = _current(authority, proceeding, user)
    citation = authority.neutral_citation or authority.reporter_citation
    if not citation:
        raise services.BadInput("Add a citation to this decision first. The text is looked up by its citation.")
    lang = authority.language or "en"
    try:
        data = a2aj.get("fetch", {"citation": citation, "doc_type": "cases", "output_language": lang}, user=user,
                        proceeding=proceeding, query=citation)
    except a2aj.NotFound as exc:
        raise a2aj.NotFound(NOT_COVERED) from exc
    raw = services._first(data)
    if raw is None:
        raise a2aj.NotFound(NOT_COVERED)
    meta = services._meta(raw, lang, services.cached_court_names("cases", lang))  # the names never cost a request
    if not _same_decision(authority, meta):
        raise Refused("A2AJ sent a different decision for this citation, so nothing was saved. Check the citation.")
    text = raw.get(f"unofficial_text_{lang}")
    if not isinstance(text, str) or not text.strip():
        raise a2aj.NotFound("A2AJ knows this decision but has no text of it.")
    licence = services._str(raw.get("upstream_license"))
    if current is not None and _body(_bytes(current)) == _body(services._markdown_copy(meta, text, licence, lang)):
        return SAME
    with transaction.atomic():
        locked = Authority.objects.select_for_update(of=("self",)).get(pk=authority.pk)
        if locked.evidence_item_id != authority.evidence_item_id:
            raise Refused("A copy was added to this decision in the meantime. Reload to see it.")
        services._import_copy(locked, meta, text, licence, lang, user=user, proceeding=proceeding, failed=FAILED,
                              replace=current.evidence_item if current else None)
        if current is not None:
            audit.record(user, actions.EVIDENCE_REPLACED, target=current.evidence_item, proceeding=proceeding,
                         detail={"version": current.number + 1, "source": "a2aj"})
    authority.refresh_from_db()
    return NEWER if current is not None else SAVED


def _current(authority: Authority, proceeding: Proceeding, user) -> DocumentVersion | None:
    """The copy to compare with: only a text from A2AJ, only one open here, only in the case that holds it."""
    if authority.evidence_item_id is None:
        return None
    item, versions = open_copy(authority, proceeding, user)
    if item is None:
        raise Refused(f"The copy is not available in {proceeding.code}.")
    if not got_by_app(proceeding, versions[0]):
        raise Refused("This decision has a copy from your own file. Use Replace file on it to add a newer one.")
    if item.proceeding_id not in (None, proceeding.id):
        raise Refused("This copy was added in another case. Look for a newer text there.")
    return versions[0]


def _same_decision(authority: Authority, meta: dict) -> bool:
    def plain(citation: str) -> str:
        return "".join(ch for ch in citation.casefold() if ch.isalnum())

    known = services._existing_for_meta(meta)
    if known is not None:
        return known.id == authority.id
    mine = {plain(c) for c in (authority.neutral_citation, authority.reporter_citation) if c}
    return bool(mine & {plain(c) for c in (*meta["_citations"], meta["citation"], meta["citation2"]) if c})


def _bytes(version: DocumentVersion) -> bytes:
    try:
        return version.blob.path.read_bytes()
    except (VolumeOffline, OSError) as exc:
        raise Refused("The saved copy cannot be opened right now, so there is nothing to compare with.") from exc


def _body(content: bytes) -> str:
    """The court's words without the header, which holds the date of the download."""
    return content.decode("utf-8", "replace").partition("\n---\n")[2].strip()
