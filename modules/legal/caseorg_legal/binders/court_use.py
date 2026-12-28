"""Checks that an item may be used in court or shared in a binder."""

from __future__ import annotations

from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.review import policy

from . import chat_exhibit_links
from .models import Audience, BinderEdition
from .placements import MappingError


def court_privilege_problem(proceeding, version: DocumentVersion) -> str | None:
    """Privilege is the user's "not for court" tag: a privileged item never goes into
    a binder shared with the court, nor becomes a court exhibit. Private binders may
    hold anything the user can see."""
    flag = policy.privilege_block(proceeding, version=version)
    if flag is None:
        # An exhibit copy of chat messages whose chat or messages were tagged or marked since it was made.
        return chat_exhibit_links.court_problem(proceeding, version)
    label = version.evidence_item.label
    if flag == policy.PRIVILEGE_ASSERTED:
        why = "is marked privileged"
    elif flag == policy.PRIVILEGE_DISPUTED:
        why = "has disputed privilege"
    else:
        why = "is flagged as possibly privileged and still needs your review"
    return f"{label} {why}, so it can't be used in court. Use a private binder, or change its privilege review first."


def court_messages_problem(anchor) -> str | None:
    """The same tag on some messages of a chat: a passage that includes one stays out of court papers."""
    seqs = policy.marked_in_anchor(anchor)
    if not seqs:
        return None
    listed = ", ".join(str(s) for s in seqs[:20]) + ("…" if len(seqs) > 20 else "")
    return (f"{anchor.version.evidence_item.label}: {'message' if len(seqs) == 1 else 'messages'} {listed} "
            f"{'is' if len(seqs) == 1 else 'are'} marked not for court, so this passage can't be used in court. "
            "Choose a passage without them, use a private binder, or remove the mark first.")


def _check_court_use(edition: BinderEdition, proceeding, version: DocumentVersion, anchor=None) -> None:
    if edition.binder.audience == Audience.SHAREABLE:
        problem = court_privilege_problem(proceeding, version) or court_messages_problem(anchor)
        if problem:
            raise MappingError(problem)


def sharing_problem(proceeding, version: DocumentVersion) -> str | None:
    """Why this copy can't be printed in a binder shared with the court, or None.

    Adding such a leaf is allowed (it is flagged in the leaf map); freezing the edition is not.
    """
    problem = court_privilege_problem(proceeding, version)
    if problem:
        return problem
    cleared = scope.visible_acquisitions(proceeding).filter(
        evidence_item=version.evidence_item, blob_id=version.blob_id,
        grants__proceeding=proceeding, grants__status=UseGrant.Status.APPROVED,
        grants__audience=UseGrant.Audience.SHAREABLE,
    ).exists()
    return None if cleared else f"{version} is not cleared for sharing."
