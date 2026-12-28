"""Recording documents, versions and events in the register."""

from __future__ import annotations

from django.db import transaction
from django.http import Http404

from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.cases.parties import group_members
from caseorg_core.documents import scope

from . import endings, filers
from .catalogue import CLASS_LABELS
from .models import DocumentFamily, DocumentFamilyVersion, DocumentType, ProceduralEvent, ProceduralRecipient
from .service_shared import (
    _detect_parent_correspondence, _int_or_none, _parse_date, _parse_time, _visible_version_for_item,
)
from .document_types import ensure_catalogue


def filed_by_for(raw, parties=(), groups=()) -> str:
    """'us' / 'other' as given, else from the filing party or group's side; '' when nothing says."""
    if raw in (DocumentFamily.FiledBy.US, DocumentFamily.FiledBy.OTHER):
        return raw
    if raw not in (None, ""):
        raise ValueError("Who filed it must be 'us' or 'other'.")
    sides = {party.side for party in parties if party.side}
    sides.update(member.side for group in groups for member in group_members(group) if member.side)
    if sides == {ProceedingParty.Side.OURS}:
        return DocumentFamily.FiledBy.US
    if sides == {ProceedingParty.Side.OPPOSING}:
        return DocumentFamily.FiledBy.OTHER
    return DocumentFamily.FiledBy.NOT_STATED


@transaction.atomic
def create_family(proceeding: Proceeding, actor, payload: dict) -> DocumentFamily:
    ensure_catalogue()
    type_code = (payload.get("doc_type_code") or "other_unclassified").strip()
    dt = DocumentType.objects.filter(code=type_code).first()
    if dt is None:
        raise ValueError(f"Unknown document type '{type_code}'.")

    # Fall back to the official title, then the type name (the drawer shows it as the placeholder).
    display_label = (
        (payload.get("display_label") or "").strip()
        or (payload.get("official_title") or "").strip()
        or dt.name
    )

    home_class = int(payload.get("home_class") or dt.home_class)
    if home_class not in CLASS_LABELS:
        raise ValueError("Invalid document class.")

    filing_parties, filing_groups = filers.resolve(proceeding, payload)

    related_family = None
    if payload.get("related_family_id"):
        related_family = DocumentFamily.objects.filter(
            proceeding=proceeding, id=payload["related_family_id"]
        ).first()
        if related_family is None:
            raise ValueError("Related document does not belong to this proceeding.")

    dv = None
    acq = None
    ev_label = (payload.get("evidence_label") or "").strip()
    if ev_label:
        dv, acq = _visible_version_for_item(
            proceeding, ev_label, version_num=payload.get("evidence_version")
        )

    corr_item = None
    corr_label = (payload.get("source_correspondence_label") or "").strip()
    if corr_label:
        corr_item = scope.item_or_404(proceeding, corr_label)
    elif dv is not None:
        corr_item = _detect_parent_correspondence(proceeding, dv)

    is_paper_only = bool(payload.get("is_paper_only", dv is None))
    filed_by = filed_by_for(payload.get("filed_by"), filing_parties, filing_groups)
    from .operative import branch_for

    branch = payload.get("branch") or branch_for(dt.code, related_family if dt.is_pleading else None)
    if branch not in DocumentFamily.Branch.values:
        branch = DocumentFamily.Branch.MAIN

    family = DocumentFamily.objects.create(
        proceeding=proceeding,
        doc_type=dt,
        home_class=home_class,
        display_label=display_label,
        official_title=(payload.get("official_title") or "").strip(),
        form_number_override=(payload.get("form_number_override") or "").strip(),
        filed_by=filed_by,
        branch=branch,
        related_family=related_family,
        is_paper_only=is_paper_only,
        notes=(payload.get("notes") or "").strip(),
        created_by=actor,
    )
    if filing_parties or filing_groups:
        filers.write(family, filing_parties, filing_groups)
    actor_label = filers.actor_label(filing_parties, filing_groups)

    meaningful_date = _parse_date(payload.get("meaningful_date"))
    date_kind = payload.get("date_kind") or (
        DocumentFamilyVersion.DateKind.FILED if meaningful_date else DocumentFamilyVersion.DateKind.UNKNOWN
    )
    if date_kind not in DocumentFamilyVersion.DateKind.values or meaningful_date is None:
        # A date kind without a date would show as e.g. "Filed" on an undated version.
        date_kind = DocumentFamilyVersion.DateKind.UNKNOWN
    role = payload.get("role") or DocumentFamilyVersion.Role.PRIMARY_TEXT
    if role not in DocumentFamilyVersion.Role.values:
        role = DocumentFamilyVersion.Role.PRIMARY_TEXT
    status = payload.get("status") or (
        DocumentFamilyVersion.Status.PROPOSED
        if role == DocumentFamilyVersion.Role.PROPOSED
        else DocumentFamilyVersion.Status.ACTIVE
    )
    if status not in DocumentFamilyVersion.Status.values:
        raise ValueError("Invalid version status.")

    dfv = DocumentFamilyVersion.objects.create(
        family=family,
        version_number=1,
        role=role,
        document_version=dv,
        acquisition=acq,
        source_correspondence=corr_item,
        meaningful_date=meaningful_date,
        date_kind=date_kind,
        status=status,
        is_current=True,
        summary=(payload.get("summary") or "").strip(),
        title=family.display_label,
        created_by=actor,
    )
    if dfv.document_version_id:
        from .separate import make_court_file

        make_court_file(dfv.document_version.evidence_item)  # court documents are not evidence
        dfv.refresh_from_db()

    # Create a matching procedural event when a documented court step date or correspondence delivery is provided.
    if meaningful_date and date_kind in (
        DocumentFamilyVersion.DateKind.FILED,
        DocumentFamilyVersion.DateKind.SERVED,
        DocumentFamilyVersion.DateKind.SWORN,
        DocumentFamilyVersion.DateKind.RECEIVED,
        DocumentFamilyVersion.DateKind.ISSUED,
        DocumentFamilyVersion.DateKind.PRONOUNCED,
        DocumentFamilyVersion.DateKind.ENTERED,
    ):
        ProceduralEvent.objects.create(
            proceeding=proceeding,
            family=family,
            family_version=dfv,
            event_kind=date_kind,
            actor=family.party,
            actor_label=actor_label,
            event_date=meaningful_date,
            certainty=ProceduralEvent.Certainty.CONFIRMED,
            title=f"{dfv.get_date_kind_display()} {family.display_label}",
            source_correspondence=corr_item,
            recorded_by=actor,
        )
    elif corr_item is not None:
        ProceduralEvent.objects.create(
            proceeding=proceeding,
            family=family,
            family_version=dfv,
            event_kind=ProceduralEvent.Kind.RECEIVED,
            actor=family.party,
            actor_label=actor_label,
            event_date=meaningful_date,
            certainty=(
                ProceduralEvent.Certainty.CONFIRMED if meaningful_date else ProceduralEvent.Certainty.UNKNOWN
            ),
            title=f"Received {family.display_label} via correspondence {corr_item.label}",
            source_correspondence=corr_item,
            recorded_by=actor,
        )

    return family


def amended_title(title: str) -> str:
    """The title of an amendment: "X" -> "Amended X" -> "Further Amended X" (kept from then on)."""
    t = title.strip()
    low = t.lower()
    if low.startswith("further amended "):
        return t
    if low.startswith("amended "):
        return f"Further {t}"
    return f"Amended {t}" if t else t


@transaction.atomic
def add_family_version(proceeding: Proceeding, family_id: int, actor, payload: dict) -> DocumentFamilyVersion:
    family = DocumentFamily.objects.select_for_update().filter(proceeding=proceeding, id=family_id).first()
    if family is None:
        raise Http404("Document family not found.")

    role = payload.get("role") or DocumentFamilyVersion.Role.AMENDED
    if role not in DocumentFamilyVersion.Role.values:
        raise ValueError("Invalid version role.")

    dv = None
    acq = None
    ev_label = (payload.get("evidence_label") or "").strip()
    if ev_label:
        dv, acq = _visible_version_for_item(
            proceeding, ev_label, version_num=payload.get("evidence_version")
        )
        if family.is_paper_only:
            family.is_paper_only = False
            family.save(update_fields=["is_paper_only", "updated_at"])

    corr_item = None
    corr_label = (payload.get("source_correspondence_label") or "").strip()
    if corr_label:
        corr_item = scope.item_or_404(proceeding, corr_label)
    elif dv is not None:
        corr_item = _detect_parent_correspondence(proceeding, dv)

    predecessor = None
    if payload.get("predecessor_id"):
        predecessor = family.versions.filter(id=payload["predecessor_id"]).first()
    else:
        predecessor = family.versions.filter(is_current=True).first() or family.versions.order_by("-version_number").first()

    next_num = (family.versions.order_by("-version_number").values_list("version_number", flat=True).first() or 0) + 1
    make_current = payload.get("make_current")
    if make_current is None:
        # Proposed drafts stay in preparation; amendments/filed copies become current by default.
        make_current = role != DocumentFamilyVersion.Role.PROPOSED
    supplement = role == DocumentFamilyVersion.Role.SUPPLEMENT and next_num > 1
    if supplement:
        make_current = False  # it is read together with the version in force, which stays current

    if make_current:
        family.versions.filter(is_current=True).update(
            is_current=False,
            status=(
                DocumentFamilyVersion.Status.SUPERSEDED
                if role in (DocumentFamilyVersion.Role.AMENDED, DocumentFamilyVersion.Role.CORRECTION)
                else DocumentFamilyVersion.Status.HISTORICAL
            ),
        )

    meaningful_date = _parse_date(payload.get("meaningful_date"))
    date_kind = payload.get("date_kind") or (
        DocumentFamilyVersion.DateKind.FILED if meaningful_date else DocumentFamilyVersion.DateKind.UNKNOWN
    )
    if date_kind not in DocumentFamilyVersion.DateKind.values or meaningful_date is None:
        # A date kind without a date would show as e.g. "Filed" on an undated version.
        date_kind = DocumentFamilyVersion.DateKind.UNKNOWN

    status = (
        DocumentFamilyVersion.Status.PROPOSED
        if role == DocumentFamilyVersion.Role.PROPOSED
        else (DocumentFamilyVersion.Status.ACTIVE if make_current or supplement else DocumentFamilyVersion.Status.HISTORICAL)
    )
    # Honour an explicit non-default status choice (draft, historical, returned...); "active" is
    # the form default, so it never overrides the current/non-current decision above.
    requested_status = payload.get("status")
    if requested_status and requested_status != DocumentFamilyVersion.Status.ACTIVE:
        if requested_status not in DocumentFamilyVersion.Status.values:
            raise ValueError("Invalid version status.")
        status = requested_status

    # The document is called by its current version's title. An amendment is retitled by default
    # ("Notice of Civil Claim" -> "Amended Notice of Civil Claim"); the old title is kept as another name.
    new_label = " ".join((payload.get("display_label") or "").split())[:300]
    if not new_label and role == DocumentFamilyVersion.Role.AMENDED:
        new_label = amended_title(family.display_label)[:300]
    version_title = new_label or family.display_label
    if make_current and role == DocumentFamilyVersion.Role.AMENDED and family.official_title:
        family.official_title = amended_title(family.official_title)[:300]
        family.save(update_fields=["official_title", "updated_at"])

    dfv = DocumentFamilyVersion.objects.create(
        family=family,
        version_number=next_num,
        role=role,
        predecessor=predecessor,
        document_version=dv,
        acquisition=acq,
        source_correspondence=corr_item,
        meaningful_date=meaningful_date,
        date_kind=date_kind,
        status=status,
        is_current=bool(make_current),
        summary=(payload.get("summary") or "").strip(),
        title=version_title,
        created_by=actor,
    )
    if dfv.document_version_id:
        from .separate import make_court_file

        make_court_file(dfv.document_version.evidence_item)  # court documents are not evidence
        dfv.refresh_from_db()
    if make_current:
        from .names import follow_current

        follow_current(family)

    if meaningful_date or corr_item is not None:
        ev_kind = (
            date_kind
            if date_kind
            in (
                ProceduralEvent.Kind.FILED,
                ProceduralEvent.Kind.SERVED,
                ProceduralEvent.Kind.SWORN,
                ProceduralEvent.Kind.RECEIVED,
                ProceduralEvent.Kind.ISSUED,
                ProceduralEvent.Kind.PRONOUNCED,
                ProceduralEvent.Kind.ENTERED,
            )
            else ProceduralEvent.Kind.RECEIVED
        )
        ProceduralEvent.objects.create(
            proceeding=proceeding,
            family=family,
            family_version=dfv,
            event_kind=ev_kind,
            actor=family.party,
            actor_label=filers.actor_label(*filers.selection(family)),
            event_date=meaningful_date,
            certainty=ProceduralEvent.Certainty.CONFIRMED if meaningful_date else ProceduralEvent.Certainty.UNKNOWN,
            title=f"{dfv.get_role_display()} (v{next_num}): {family.display_label}",
            notes=(payload.get("summary") or "").strip(),
            source_correspondence=corr_item,
            recorded_by=actor,
        )

    return dfv


def write_recipients(proceeding: Proceeding, ev: ProceduralEvent, recipients: list, ev_date) -> None:
    """Add the served recipients of an event (service on whom, how and when)."""
    for rec in recipients:
        r_party = None
        if rec.get("party_id"):
            r_party = ProceedingParty.objects.filter(proceeding=proceeding, id=rec["party_id"]).first()
        r_name = (rec.get("recipient_name") or (filers.name_of(r_party) if r_party else "")).strip()
        if not r_name:
            continue
        r_method = rec.get("method") or ProceduralRecipient.Method.EMAIL
        if r_method not in ProceduralRecipient.Method.values:
            r_method = ProceduralRecipient.Method.OTHER
        r_proof = None
        if (rec.get("proof_label") or "").strip():
            r_proof, _ = _visible_version_for_item(proceeding, rec["proof_label"].strip())
        ProceduralRecipient.objects.create(
            event=ev,
            party=r_party,
            recipient_name=r_name,
            method=r_method,
            served_on=_parse_date(rec.get("served_on")) or ev_date,
            proof_version=r_proof,
            acknowledged=bool(rec.get("acknowledged", False)),
            notes=(rec.get("notes") or "").strip(),
        )


def replacing_family(proceeding: Proceeding, family, event_kind: str, replaced_by_id) -> DocumentFamily | None:
    """The document that replaces ``family``, checked. Only a "replaced" event names one."""
    if family is None and event_kind in endings.AFTER_FILING - {ProceduralEvent.Kind.AMENDED_ORALLY}:
        raise ValueError("Choose the document this is about.")
    if event_kind != ProceduralEvent.Kind.REPLACED:
        return None
    other = DocumentFamily.objects.filter(proceeding=proceeding, id=_int_or_none(replaced_by_id)).first()
    if other is None:
        raise ValueError("Choose the document that replaced this one.")
    if other.id == family.id:
        raise ValueError("A document can't replace itself. Add an amended version instead.")
    if other.events.filter(event_kind=ProceduralEvent.Kind.REPLACED, replaced_by=family).exists():
        raise ValueError(f"{other.display_label} is already recorded as replaced by this document.")
    return other


@transaction.atomic
def record_procedural_event(proceeding: Proceeding, actor, payload: dict, family_id: int | None = None) -> ProceduralEvent:
    family = None
    fam_id = family_id or payload.get("family_id")
    if fam_id:
        family = DocumentFamily.objects.filter(proceeding=proceeding, id=fam_id).first()
        if family is None:
            raise Http404("Document family not found.")

    family_version = None
    if payload.get("family_version_id") and family:
        family_version = family.versions.filter(id=payload["family_version_id"]).first()
    elif family:
        family_version = family.versions.filter(is_current=True).first()

    event_kind = payload.get("event_kind")
    if event_kind not in ProceduralEvent.Kind.values:
        raise ValueError("Invalid procedural event kind.")
    replaced_by = replacing_family(proceeding, family, event_kind, payload.get("replaced_by_id"))

    actor_party = None
    if payload.get("actor_id"):
        actor_party = ProceedingParty.objects.filter(proceeding=proceeding, id=payload["actor_id"]).first()
    elif family and family.party_id:
        actor_party = family.party

    proof_dv = None
    if (payload.get("proof_label") or "").strip():
        proof_dv, _ = _visible_version_for_item(proceeding, payload["proof_label"].strip())

    corr_item = None
    if (payload.get("source_correspondence_label") or "").strip():
        corr_item = scope.item_or_404(proceeding, payload["source_correspondence_label"].strip())

    claim = None
    if payload.get("claim_local_id"):
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=payload["claim_local_id"]).first()

    ev_date = _parse_date(payload.get("event_date"))
    ev_time = _parse_time(payload.get("event_time"))
    certainty = payload.get("certainty") or (
        ProceduralEvent.Certainty.CONFIRMED if ev_date else ProceduralEvent.Certainty.UNKNOWN
    )
    if certainty not in ProceduralEvent.Certainty.values:
        certainty = ProceduralEvent.Certainty.CONFIRMED

    title = (payload.get("title") or "").strip()
    if not title:
        label = family.display_label if family else proceeding.code
        title = f"{ProceduralEvent.Kind(event_kind).label}: {label}"

    ev = ProceduralEvent.objects.create(
        proceeding=proceeding,
        family=family,
        family_version=family_version,
        event_kind=event_kind,
        replaced_by=replaced_by,
        actor=actor_party,
        actor_label=(payload.get("actor_label") or (filers.name_of(actor_party) if actor_party else "")).strip(),
        event_date=ev_date,
        event_time=ev_time,
        timezone=(payload.get("timezone") or "America/Vancouver").strip(),
        certainty=certainty,
        title=title,
        notes=(payload.get("notes") or "").strip(),
        proof_version=proof_dv,
        source_correspondence=corr_item,
        claim=claim,
        recorded_by=actor,
    )

    write_recipients(proceeding, ev, payload.get("recipients") or [], ev_date)

    # If filing a document whose current version previously had an unknown date, update the version's meaningful date.
    if (
        family_version is not None
        and ev_date is not None
        and event_kind in (ProceduralEvent.Kind.FILED, ProceduralEvent.Kind.PRONOUNCED, ProceduralEvent.Kind.ENTERED)
        and (family_version.meaningful_date is None or event_kind == ProceduralEvent.Kind.FILED)
    ):
        family_version.meaningful_date = ev_date
        family_version.date_kind = event_kind
        family_version.history_unknown = False
        family_version.save(update_fields=["meaningful_date", "date_kind", "history_unknown"])

    return ev
