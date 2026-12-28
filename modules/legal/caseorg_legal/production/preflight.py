"""Production preflight: one plain sentence per problem, as blockers (freeze refused) and warnings (freeze allowed).

Blockers
- the item is in the Trash;
- the item is a court document or correspondence (CD-/COR-): "Mark as evidence first";
- the chosen version is not available in this case (documents.scope);
- the stored file is missing, damaged (hash mismatch) or on a drive that is not connected;
- privilege potential / asserted / disputed on the item or the version (binders ``court_privilege_problem``);
- an active restriction, whether for all uses or only shared ones (review.policy, ``Restriction``);
- no approved shareable use of this copy in the case (binders ``sharing_problem``);
- the item is tagged "Needs redaction" and the chosen version is not a redacted copy the user confirmed;
- PDF chosen but there is no PDF copy yet (``pdf_missing`` / ``pdf_pending``): freezing refuses rather than waits,
  so a frozen manifest never has a PDF entry without its file. The problem carries ``actions``: "make_pdf"
  (``services.make_pdf``) where the app can make one, and "use_original".
Each email and each attachment is checked on its own tags (owner decision): a privileged attachment never stops
its email, and the other way round; there is no family hold.

Warnings
- text not read yet, still being read, failed, needs review, or not readable for this kind of file;
- pages whose text came from OCR.

``run(edition)`` returns {"blockers": [...], "warnings": [...], "can_freeze": bool}; each problem is
{"code", "entry_id", "label", "message"}. Nothing here changes data.
"""

from __future__ import annotations

from django.db.models import Q

from caseorg_core.documents import numbering, vault, volumes
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy
from caseorg_core.review.models import Restriction
from caseorg_legal.binders import services as binder_services

from . import services
from .models import Format, ProductionEdition, ProductionEntry

_PRIVILEGE_WORDS = {
    policy.PRIVILEGE_ASSERTED: "is marked privileged, so it can't be produced. Remove it from this production, "
                               "or change its privilege review first.",
    policy.PRIVILEGE_DISPUTED: "has disputed privilege, so it can't be produced until that is settled. Remove it "
                               "from this production, or change its privilege review first.",
    policy.PRIVILEGE_POTENTIAL: "is flagged as possibly privileged and still needs your review before it can be "
                                "produced.",
}


def _problem(code: str, entry: ProductionEntry | None, message: str) -> dict:
    return {"code": code, "entry_id": entry.id if entry else None,
            "label": entry.item.label if entry else None, "message": message}


def _area_name(area: str) -> str:
    found = next((a for a in numbering.areas() if a.slug == area), None)
    return found.name.lower() if found else area.replace("_", " ")


def _file_problem(entry: ProductionEntry, where: str) -> dict | None:
    try:
        ok = vault.verify(entry.version.blob)
    except volumes.VolumeOffline:
        return _problem("file_offline", entry, f"The drive holding the file of {where} is not connected. "
                        "Connect it and check again.")
    except OSError:
        ok = False
    if ok:
        return None
    return _problem("file_damaged", entry, f"The stored file of {where} is missing or damaged (it no longer "
                    "matches its fingerprint), so it can't be produced.")


def _restriction_problem(proceeding, entry: ProductionEntry, where: str) -> dict | None:
    if policy.shared_use_block(proceeding, version=entry.version) != policy.RESTRICTED:
        return None
    version = entry.version
    r = (policy.active_restrictions(proceeding)
         .filter(Q(item_id=version.evidence_item_id)
                 | Q(acquisition__evidence_item_id=version.evidence_item_id, acquisition__blob_id=version.blob_id))
         .exclude(category=Restriction.Category.SEALED).order_by("created_at", "id").first())
    kind = f" ({r.get_category_display().lower()})" if r else ""
    return _problem("restricted", entry, f"{where} has a use restriction{kind}, so it can't be given to another "
                    "party. Lift the restriction or remove it from this production.")


def _text_warnings(entry: ProductionEntry, where: str) -> list[dict]:
    run = entry.version.extraction_runs.order_by("-generation").first()
    S = ExtractionRun.Status
    if run is None:
        return [_problem("text_not_read", entry, f"The text of {where} has not been read yet, so it can't be "
                         "checked. You can still produce it; check it by eye.")]
    if run.status in (S.PENDING, S.RUNNING):
        return [_problem("text_pending", entry, f"The text of {where} is still being read.")]
    if run.status == S.FAILED:
        return [_problem("text_failed", entry, f"The app could not read the text of {where}. You can still "
                         "produce it; check it by eye.")]
    if run.status == S.NEEDS_REVIEW:
        return [_problem("text_needs_review", entry, f"The text of {where} needs your review before it can be "
                         "trusted.")]
    if run.status == S.UNSUPPORTED:
        return [_problem("text_unsupported", entry, f"The app does not read text from this kind of file "
                         f"({where}). Check it by eye.")]
    if run.ocr_pages:
        pages = sorted(int(p) for p in run.ocr_pages)
        listed = ", ".join(str(p) for p in pages[:20]) + ("…" if len(pages) > 20 else "")
        noun = "Page" if len(pages) == 1 else "Pages"
        return [_problem("ocr_pages", entry, f"{noun} {listed} of {where} {'was' if len(pages) == 1 else 'were'} "
                         "read from a scan (OCR). Check the wording by eye.")]
    return []


def check_entry(proceeding, entry: ProductionEntry, sc: binder_services._Scope | None = None,
                *, user=None) -> tuple[list, list]:
    """(blockers, warnings) for one entry."""
    sc = sc or binder_services._Scope(proceeding)
    item, version = entry.item, entry.version
    where = f"{item.label} version {version.number}"
    if item.trashed_at is not None:
        return [_problem("trashed", entry, f"{item.label} is in the Trash. Restore it or remove it from this "
                         "production.")], []
    if item.area != numbering.EVIDENCE_AREA:
        return [_problem("not_evidence", entry, f"{item.label} is {_area_name(item.area)}, not evidence. Mark as "
                         "evidence first, then add the evidence copy.")], []
    if not sc.version_visible(version):
        return [_problem("not_available", entry, f"{where} is not available in this case. Remove it or choose a "
                         "version this case may use.")], []
    blockers, warnings = [], []
    if problem := _file_problem(entry, where):
        blockers.append(problem)
    flag = policy.privilege_block(proceeding, version=version)
    court = binder_services.court_privilege_problem(proceeding, version)
    if flag is not None:
        blockers.append(_problem(flag, entry, f"{item.label} {_PRIVILEGE_WORDS[flag]}"))
    elif court:
        blockers.append(_problem("marked_messages", entry, court))  # chat exhibit copy whose messages were marked
    restricted = _restriction_problem(proceeding, entry, where)
    if restricted:
        blockers.append(restricted)
    if not court and restricted is None:
        sharing = binder_services.sharing_problem(proceeding, version)
        if sharing:
            blockers.append(_problem("not_shareable", entry, f"{sharing} Approve it for sharing in this case "
                                     "first, or remove it from this production."))
    from .redaction import source_allows_sharing

    if not source_allows_sharing(user, proceeding, version):
        blockers.append(_problem("redaction_source_blocked", entry, f"{where} has a redaction source that "
                                 "is no longer approved for sharing in this case."))
    if (
        (version.requires_parent_access or services.needs_redaction(proceeding, item))
        and not services.redaction_confirmed(version)
    ):
        reason = "is a redaction derivative" if version.requires_parent_access else f"is tagged “{services.REDACTION_TAG}”"
        blockers.append(_problem("needs_redaction", entry, f"{where} {reason} and needs a confirmed redacted copy. "
                                 "Confirm the checked copy or remove this version from the production."))
    warnings += _text_warnings(entry, where)
    if entry.format == Format.PDF and services.pdf_copy(version) is None:
        blockers.append(_pdf_missing(entry, where))
    return blockers, warnings


def _pdf_missing(entry: ProductionEntry, where: str) -> dict:
    """PDF chosen but no PDF copy yet. Freezing refuses (owner decision: the manifest never records a PDF entry
    without its file), and says what the user can do: make the PDF copy, or produce the original file."""
    version = entry.version
    if version.kind not in services.PDF_MAKEABLE:
        problem = _problem("pdf_missing", entry, f"{where} is set to be produced as a PDF, but the app can't make "
                           "a PDF copy of this kind of file. Produce the original file instead.")
        problem["actions"] = ["use_original"]
        return problem
    run = version.extraction_runs.order_by("-generation").first()
    if run is not None and run.status in (ExtractionRun.Status.PENDING, ExtractionRun.Status.RUNNING):
        problem = _problem("pdf_pending", entry, f"The PDF copy of {where} is being made. Check again when it is "
                           "ready, or produce the original file instead.")
        problem["actions"] = ["use_original"]
        return problem
    problem = _problem("pdf_missing", entry, f"{where} is set to be produced as a PDF, but there is no PDF copy "
                       "yet. Make the PDF copy (it takes a moment), or produce the original file instead.")
    problem["actions"] = ["make_pdf", "use_original"]
    return problem


def run(edition: ProductionEdition, *, user=None) -> dict:
    proceeding = edition.production.proceeding
    sc = binder_services._Scope(proceeding)
    entries = list(edition.entries.select_related("item", "version__blob").order_by("order", "id"))
    blockers: list[dict] = []
    warnings: list[dict] = []
    if not entries:
        blockers.append(_problem("empty", None, "This edition has no documents yet. Add at least one before "
                                 "freezing."))
    for entry in entries:
        b, w = check_entry(proceeding, entry, sc, user=user)
        blockers += b
        warnings += w
    return {"edition": edition.number, "frozen": edition.is_frozen, "blockers": blockers, "warnings": warnings,
            "can_freeze": not edition.is_frozen and not blockers}
