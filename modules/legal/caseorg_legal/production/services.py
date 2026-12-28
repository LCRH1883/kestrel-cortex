"""Productions: editions, entries, freezing with production numbers, manifests and derived status.

Public contract (keep names stable):

    create_production(proceeding, *, title, recipient="", user=None, format_default=PDF) -> Production
    new_edition(production, *, copy_from=None) -> ProductionEdition
    add_entry(edition, version, *, format=None) -> ProductionEntry
    remove_entry(edition, entry) -> None
    set_format(edition, fmt, *, entry=None, apply_to_all=False) -> None
    freeze(edition, user) -> ProductionEdition
    build_manifest(edition) -> dict;  manifest_sha256(manifest) -> str
    item_status(proceeding, item) -> list[dict]
    confirm_redaction(version, user, note="") -> RedactionConfirmation
    record_delivery(edition, user, *, delivered_on, method, recipient, note="") -> ProductionDelivery
    first_sent_on(edition) -> date | None
    make_pdf(edition, entry) -> ExtractionRun   (asks for a missing PDF copy; see preflight ``pdf_missing``)

Every evidence reference is checked through documents.scope for the case, and freezing runs the preflight
(``preflight.run``) again under a lock. Production numbers come from the case's own series (default prefix "P-",
set in Settings → Numbering): given once at freeze, carried unchanged into later editions, never reused.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import numbering, scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import Rendition
from caseorg_core.review import policy
from caseorg_legal.binders.models import CaseAlias

from .models import (Format, Production, ProductionDelivery, ProductionEdition, ProductionEntry,
                     RedactionConfirmation)

NUMBER_SERIES = "production"
DEFAULT_PREFIX = "P-"
ALIAS_NAMESPACE = "production"
MANIFEST_FORMAT = "cortex.production-manifest/1"
PDF_RENDITIONS = (Rendition.Kind.FIXED_PDF, Rendition.Kind.OCR_PDF)

# Activity-log actions of this app; their plain words are registered in apps.py.
AUDIT_EDITION_FROZEN = "production.edition_frozen"
AUDIT_REDACTION_CONFIRMED = "production.redaction_confirmed"
AUDIT_EDITION_SENT = "production.edition_sent"


class ProductionError(ValueError):
    """A requested change is not possible; the message is one plain sentence for the user."""


class FrozenEditionError(ProductionError):
    """The edition is frozen; nothing in it may change."""


class PreflightFailed(ProductionError):
    """Freezing found problems that must be fixed first. ``result`` is the full preflight."""

    def __init__(self, result: dict):
        self.result = result
        super().__init__(" ".join(p["message"] for p in result["blockers"]))


# ------------------------------------------------------------------ editing


def _check_draft(edition: ProductionEdition) -> None:
    if edition.is_frozen:
        raise FrozenEditionError(
            f"Edition {edition.number} is frozen and stays exactly as it is. Make a new edition to change it."
        )


@transaction.atomic
def create_production(proceeding, *, title: str, recipient: str = "", user=None,
                      format_default: str = Format.PDF) -> Production:
    production = Production.objects.create(proceeding=proceeding, title=title, recipient=recipient, created_by=user)
    ProductionEdition.objects.create(production=production, number=1, format_default=format_default)
    return production


@transaction.atomic
def new_edition(production: Production, *, copy_from: ProductionEdition | None = None) -> ProductionEdition:
    """The next edition. With ``copy_from`` it starts with that edition's entries, numbers kept."""
    Production.objects.select_for_update().filter(pk=production.pk).first()
    draft = production.editions.filter(status=ProductionEdition.Status.DRAFT).order_by("number").first()
    if draft is not None:
        raise ProductionError(f"Edition {draft.number} is still a draft. Freeze it or keep working in it.")
    if copy_from is not None and copy_from.production_id != production.pk:
        raise ProductionError("Copy only from an edition of the same production.")
    latest = production.editions.order_by("-number").first()
    number = (latest.number if latest else 0) + 1
    base = copy_from or latest
    edition = ProductionEdition.objects.create(
        production=production, number=number, format_default=base.format_default if base else Format.PDF
    )
    if copy_from is not None:
        for e in copy_from.entries.order_by("order", "id"):
            ProductionEntry.objects.create(
                edition=edition, order=e.order, item_id=e.item_id, version_id=e.version_id,
                acquisition_id=e.acquisition_id, format=e.format, production_seq=e.production_seq,
                production_number=e.production_number, page_count=e.page_count, bates_pages=e.bates_pages,
            )
    return edition


def _visible_version(proceeding, version: DocumentVersion) -> bool:
    return scope.all_visible_versions(proceeding).filter(pk=version.pk).exists()


@transaction.atomic
def add_entry(edition: ProductionEdition, version: DocumentVersion, *, format: str | None = None) -> ProductionEntry:
    edition = ProductionEdition.objects.select_for_update().select_related("production__proceeding").get(pk=edition.pk)
    _check_draft(edition)
    proceeding = edition.production.proceeding
    item = version.evidence_item
    if not _visible_version(proceeding, version):
        raise ProductionError(f"{item.label} version {version.number} is not available in this case.")
    if edition.entries.filter(item=item).exists():
        raise ProductionError(f"{item.label} is already in this edition.")
    order = (edition.entries.aggregate(n=Max("order"))["n"] or 0) + 1
    # The same version produced before in this production keeps its number.
    earlier = (ProductionEntry.objects.filter(
        edition__production=edition.production, edition__status=ProductionEdition.Status.FROZEN,
        version=version, production_seq__isnull=False,
    ).order_by("-edition__number").first())
    return ProductionEntry.objects.create(
        edition=edition, order=order, item=item, version=version, format=format or edition.format_default,
        production_seq=earlier.production_seq if earlier else None,
        production_number=earlier.production_number if earlier else "",
    )


@transaction.atomic
def remove_entry(edition: ProductionEdition, entry: ProductionEntry) -> None:
    """Take an entry out of a draft. A number it already had is shown as withdrawn in this edition's manifest."""
    _check_draft(edition)
    if entry.edition_id != edition.pk:
        raise ProductionError("That entry is not in this edition.")
    entry.delete()


@transaction.atomic
def set_format(edition: ProductionEdition, fmt: str, *, entry: ProductionEntry | None = None,
               apply_to_all: bool = False) -> None:
    """Native or PDF: for one entry, or the edition's default (and optionally every entry)."""
    _check_draft(edition)
    if fmt not in Format.values:
        raise ProductionError("Choose PDF copy or original file.")
    if entry is not None:
        if entry.edition_id != edition.pk:
            raise ProductionError("That entry is not in this edition.")
        entry.format = fmt
        entry.save(update_fields=["format"])
        return
    edition.format_default = fmt
    edition.save(update_fields=["format_default"])
    if apply_to_all:
        edition.entries.update(format=fmt)


# ------------------------------------------------------------------ redaction


REDACTION_TAG = "Needs redaction"


def needs_redaction(proceeding, item) -> bool:
    """The item carries the review tag "Needs redaction" (everywhere, or in this case). Tags have no stable key,
    so the name is matched without regard to case."""
    from caseorg_core.review.models import ItemTag

    return ItemTag.objects.filter(item=item, tag__name__iexact=REDACTION_TAG).filter(
        Q(proceeding__isnull=True) | Q(proceeding=proceeding)
    ).exists()


def redaction_confirmed(version: DocumentVersion) -> bool:
    return RedactionConfirmation.objects.filter(version=version).exists()


def confirm_redaction(version: DocumentVersion, user, note: str = "", *, proceeding=None) -> RedactionConfirmation:
    """The user's explicit statement that this version is a redacted copy they checked."""
    row = RedactionConfirmation.objects.create(
        version=version, note=note, confirmed_by=user, confirmed_at=timezone.now()
    )
    audit.record(user, AUDIT_REDACTION_CONFIRMED, proceeding=proceeding,
                 target=("evidence version", version.id, f"{version.evidence_item.label} v{version.number}"),
                 detail={"version": version.number})
    return row


# ------------------------------------------------------------------ delivery ("Record that I sent this")


def record_delivery(edition: ProductionEdition, user, *, delivered_on: datetime.date, method: str, recipient: str,
                    note: str = "") -> ProductionDelivery:
    """The user's own record that a frozen edition was sent. Never inferred from an export; never changed later
    (a correction is another record)."""
    if not edition.is_frozen:
        raise ProductionError("Freeze this edition before recording that you sent it.")
    recipient = recipient.strip()
    if not recipient:
        raise ProductionError("Say who you sent it to.")
    if method not in ProductionDelivery.Method.values:
        raise ProductionError("Choose how you sent it.")
    if delivered_on > timezone.localdate():
        raise ProductionError("The date sent can't be in the future.")
    if edition.frozen_at and delivered_on < timezone.localdate(edition.frozen_at):
        raise ProductionError(f"The date sent can't be before the edition was frozen "
                              f"({timezone.localdate(edition.frozen_at).isoformat()}).")
    row = ProductionDelivery.objects.create(edition=edition, delivered_on=delivered_on, method=method,
                                            recipient=recipient, note=note.strip(), recorded_by=user,
                                            recorded_at=timezone.now())
    production = edition.production
    audit.record(user, AUDIT_EDITION_SENT, proceeding=production.proceeding,
                 target=("production edition", edition.id, f"{production.title}, edition {edition.number}"),
                 detail={"delivered_on": delivered_on.isoformat(), "method": method, "recipient": recipient})
    return row


def first_sent_on(edition: ProductionEdition) -> datetime.date | None:
    first = edition.deliveries.order_by("delivered_on", "id").first()
    return first.delivered_on if first else None


# ------------------------------------------------------------------ numbers


def prefix() -> str:
    return numbering.prefix_for(NUMBER_SERIES)


def _next_seq(proceeding) -> int:
    top = ProductionEntry.objects.filter(edition__production__proceeding=proceeding).aggregate(
        n=Max("production_seq"))["n"]
    return (top or 0) + 1


def _mirror_alias(proceeding, entry: ProductionEntry, production: Production) -> None:
    """The production number as a case label, so looking it up finds the item everywhere."""
    existing = CaseAlias.objects.filter(proceeding=proceeding, label__iexact=entry.production_number).first()
    if existing is not None:
        if existing.evidence_item_id != entry.item_id:
            raise ProductionError(
                f"{entry.production_number} is already a case label for {existing.evidence_item.label}. "
                "Change that label first, then freeze again."
            )
        return
    CaseAlias.objects.create(proceeding=proceeding, evidence_item_id=entry.item_id, label=entry.production_number,
                             namespace=ALIAS_NAMESPACE, issuer=production.title[:120])


# ------------------------------------------------------------------ manifest


def _canonical(data) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def manifest_sha256(manifest: dict) -> str:
    return hashlib.sha256(_canonical(manifest)).hexdigest()


def page_count(version: DocumentVersion) -> int | None:
    run = version.extraction_runs.exclude(page_count__isnull=True).order_by("-generation").first()
    return run.page_count if run else None


def pdf_copy(version: DocumentVersion):
    """The blob a PDF production would write: the version itself if it is a PDF, else its newest PDF rendition."""
    if version.kind == DocumentVersion.Kind.PDF:
        return version.blob
    r = (Rendition.objects.filter(source_version=version, kind__in=PDF_RENDITIONS)
         .select_related("blob").order_by("-created_at", "-id").first())
    return r.blob if r else None


# Kinds the app turns into a PDF copy when it reads them (Word via LibreOffice, images via OCR, emails as a reading
# copy). Other kinds can only be produced as the original file.
PDF_MAKEABLE = (DocumentVersion.Kind.DOCX, DocumentVersion.Kind.IMAGE, DocumentVersion.Kind.EMAIL)


def make_pdf(edition: ProductionEdition, entry: ProductionEntry):
    """Ask for the PDF copy a draft entry needs: the file is read again, which makes the copy. Returns the run."""
    from caseorg_core.extraction import jobs

    _check_draft(edition)
    if entry.edition_id != edition.pk:
        raise ProductionError("That entry is not in this edition.")
    version = entry.version
    if pdf_copy(version) is not None:
        raise ProductionError(f"{entry.item.label} version {version.number} already has a PDF copy.")
    if version.kind not in PDF_MAKEABLE:
        raise ProductionError("The app can't make a PDF copy of this kind of file. Produce the original file "
                              "instead.")
    run = version.extraction_runs.order_by("-generation").first()
    if run is not None and run.status in ("pending", "running"):
        return run
    with transaction.atomic():
        return jobs.queue_extraction(version)


def _previous_frozen(edition: ProductionEdition) -> ProductionEdition | None:
    return (ProductionEdition.objects.filter(production_id=edition.production_id, number__lt=edition.number,
                                             status=ProductionEdition.Status.FROZEN).order_by("-number").first())


def withdrawn(edition: ProductionEdition) -> list[dict]:
    """Numbered entries of the previous frozen edition that this edition no longer has."""
    previous = _previous_frozen(edition)
    if previous is None:
        return []
    kept = set(edition.entries.exclude(production_seq__isnull=True).values_list("production_seq", flat=True))
    return [
        {"production_number": e.production_number, "evidence_label": e.item.label, "version": e.version.number,
         "since_edition": previous.number}
        for e in previous.entries.select_related("item", "version").order_by("production_seq")
        if e.production_seq is not None and e.production_seq not in kept
    ]


@transaction.atomic
def set_bates_pages(edition, entry, pages):
    """Record identifiers already present on the exact source's pages."""
    edition = ProductionEdition.objects.select_for_update().select_related("production__proceeding").get(pk=edition.pk)
    _check_draft(edition)
    proceeding = edition.production.proceeding
    if entry.edition_id != edition.id or not _visible_version(proceeding, entry.version):
        raise ProductionError("That evidence version is unavailable in this edition.")
    limit = page_count(entry.version)
    seen_pages = set()
    seen_identifiers = set()
    for row in pages:
        page, identifier = row["page"], row["identifier"]
        if not limit or not 1 <= page <= limit:
            raise ProductionError("Each Bates mapping needs a page in this evidence version.")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", identifier):
            raise ProductionError("Bates identifiers may contain letters, digits, dots, dashes and underscores.")
        if page in seen_pages or identifier in seen_identifiers:
            raise ProductionError("Each page and Bates identifier may occur once in an entry.")
        seen_pages.add(page)
        seen_identifiers.add(identifier)
    existing = edition.entries.exclude(pk=entry.pk).exclude(bates_pages=[]).values_list("bates_pages", flat=True)
    if any(row["identifier"] in seen_identifiers for mappings in existing for row in mappings):
        raise ProductionError("A Bates identifier is already recorded on another entry in this edition.")
    entry.bates_pages = sorted(pages, key=lambda row: row["page"])
    entry.save(update_fields=["bates_pages"])


def build_manifest(edition: ProductionEdition) -> dict:
    """Deterministic description of what the edition produces: numbers, versions, file hashes, formats.

    No database ids and no times, so the same edition gives the same bytes (and hash) on every copy. The EV label
    is for the user's private side only; the shared folder written later names files by production number.
    """
    production = edition.production
    entries = []
    for e in (edition.entries.select_related("item", "version__blob")
              .order_by("production_seq", "order", "item__label")):
        v = e.version
        written = v.blob if e.format == Format.NATIVE else pdf_copy(v)
        entries.append({
            "production_number": e.production_number,
            "evidence_label": e.item.label,
            "version": v.number,
            "kind": v.kind,
            "blob_sha256": v.blob.sha256,
            "format": e.format,
            "file_sha256": written.sha256 if written else None,
            "page_count": e.page_count,
            **({"bates_pages": e.bates_pages} if e.bates_pages else {}),
        })
    return {
        "format": MANIFEST_FORMAT,
        "proceeding": production.proceeding.code,
        "production": {"title": production.title, "recipient": production.recipient},
        "edition": edition.number,
        "format_default": edition.format_default,
        "entries": entries,
        "withdrawn": withdrawn(edition),
    }


# ------------------------------------------------------------------ freeze


@transaction.atomic
def freeze(edition: ProductionEdition, user) -> ProductionEdition:
    """Lock, check again, number, describe, hash, freeze and log. All or nothing."""
    from . import preflight

    edition = (ProductionEdition.objects.select_for_update()
               .select_related("production__proceeding").get(pk=edition.pk))
    _check_draft(edition)
    production = edition.production
    proceeding = production.proceeding
    # One case's numbers are given one freeze at a time.
    Proceeding.objects.select_for_update().filter(pk=proceeding.pk).first()
    result = preflight.run(edition, user=user)
    if result["blockers"]:
        raise PreflightFailed(result)
    seq = _next_seq(proceeding)
    pre = prefix()
    for entry in edition.entries.select_related("item", "version").order_by("order", "id"):
        fields = ["acquisition", "page_count"]
        if entry.production_seq is None:
            entry.production_seq, entry.production_number = seq, f"{pre}{seq:04d}"
            seq += 1
            fields += ["production_seq", "production_number"]
        decision = policy.decide(user, proceeding, version=entry.version, destination=policy.EXPORT_SHARED)
        if not decision.allowed:  # the preflight just passed; anything else is a race, so stop
            raise ProductionError(f"{entry.item.label} can't be produced right now. Check again.")
        entry.acquisition_id = decision.acquisition_id
        entry.page_count = page_count(entry.version)
        entry.save(update_fields=fields)
        _mirror_alias(proceeding, entry, production)
    manifest = build_manifest(edition)
    edition.manifest = manifest
    edition.manifest_sha256 = manifest_sha256(manifest)
    edition.status = ProductionEdition.Status.FROZEN
    edition.frozen_at = timezone.now()
    edition.frozen_by = user
    edition.save()
    audit.record(user, AUDIT_EDITION_FROZEN, proceeding=proceeding,
                 target=("production edition", edition.id, f"{production.title} ed. {edition.number}"),
                 detail={"production": production.id, "edition": edition.number,
                         "entries": len(manifest["entries"]), "withdrawn": len(manifest["withdrawn"]),
                         "manifest_sha256": edition.manifest_sha256})
    return edition


# ------------------------------------------------------------------ status (derived, never stored)


def item_status(proceeding, item) -> list[dict]:
    """Production status of each version of an item in this case, as plain sentences with a code.

    Codes: produced, corrected, withdrawn, proposed, privilege_proposed, not_produced. A frozen edition that has
    a delivery record adds "sent on <date>" (the first time it was sent).
    """
    versions = list(scope.visible_versions(proceeding, item).order_by("number"))
    by_version: dict[int, list[dict]] = {v.pk: [] for v in versions}
    entries = (ProductionEntry.objects.filter(item=item, edition__production__proceeding=proceeding)
               .select_related("edition__production").order_by("edition__production_id", "edition__number"))
    latest_frozen: dict[int, ProductionEdition | None] = {}
    for e in entries:
        if e.version_id not in by_version:
            continue
        ed, prod = e.edition, e.edition.production
        title = f"“{prod.title}”"
        if not ed.is_frozen:
            by_version[e.version_id].append({"code": "proposed", "edition": ed.number, "production": prod.id,
                                             "text": f"Proposed for production in {title} (draft edition {ed.number})."})
            continue
        if prod.id not in latest_frozen:
            latest_frozen[prod.id] = (prod.editions.filter(status=ProductionEdition.Status.FROZEN)
                                      .order_by("-number").first())
        last = latest_frozen[prod.id]
        produced = f"Produced as {e.production_number} in {title}, edition {ed.number}"
        sent_on = first_sent_on(ed)
        if sent_on:
            produced += f", sent on {sent_on.isoformat()}"
        if last is None or last.pk == ed.pk:
            row = {"code": "produced", "text": produced + "."}
        else:
            current = last.entries.filter(item=item).first()
            if current is not None and current.version_id == e.version_id:
                continue  # shown once, for the latest edition that has it
            if current is not None:
                row = {"code": "corrected", "text": f"{produced}; corrected in edition {last.number}."}
            else:
                row = {"code": "withdrawn", "text": f"{produced}; withdrawn in edition {last.number}."}
        by_version[e.version_id].append({**row, "edition": ed.number, "production": prod.id,
                                         "production_number": e.production_number,
                                         "sent_on": sent_on.isoformat() if sent_on else None})
    out = []
    for v in versions:
        rows = by_version[v.pk]
        if policy.privilege_block(proceeding, version=v) == policy.PRIVILEGE_ASSERTED:
            rows.append({"code": "privilege_proposed",
                         "text": "Kept back as privileged; it belongs on the privilege list (entry proposed)."})
        if not rows:
            rows.append({"code": "not_produced", "text": "Not produced."})
        out.append({"version": v.number, "statuses": rows})
    return out


# ------------------------------------------------------------------ kept uses


def kept_uses(proceeding, item) -> list[dict]:
    """For ``documents.kept_uses``: frozen production editions that already produced the item."""
    editions = (ProductionEdition.objects.filter(production__proceeding=proceeding,
                                                 status=ProductionEdition.Status.FROZEN, entries__item=item)
                .select_related("production").distinct().order_by("production__title", "number"))
    return [{"kind": "frozen_production_edition", "label": f"{e.production.title}, edition {e.number}",
             "blocks_delete": True, "locked": True,
             "detail": f"Frozen production edition {e.number} of {e.production.title} already produced "
                       f"{item.label} and stays as it is."} for e in editions]
