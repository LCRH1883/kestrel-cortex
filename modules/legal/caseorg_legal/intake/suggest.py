"""Suggestions from a registered pleading, for the user to confirm one by one.

Nothing is saved here. Each suggestion says how it compares with the case (already recorded, missing, or
different) so the UI offers only the useful step; the steps themselves use the ordinary case APIs.
The pleading's text is read through the case's evidence scope (register.paragraph_detect.version_run).
"""

from __future__ import annotations

import re

from caseorg_core.cases import parties as party_services
from caseorg_core.cases.models import PartyAddress, PartyIdentifier, Proceeding, ProceedingParty
from caseorg_core.cases.roles import counted, shown, standing
from caseorg_legal.register import paragraph_detect, paragraph_marks
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion

from . import pleading_text

# Which role files each kind of pleading.
FILER_ROLE = {
    "nocc": "plaintiff",
    "response_civil_claim": "defendant",
    "counterclaim": "plaintiff_cc",
    "response_counterclaim": "defendant_cc",
    "third_party_notice": "defendant",
    "petition": "petitioner",
    "response_petition": "respondent",
}
# Usual side for a role when nothing says who filed (the same defaults as the Add party form).
DEFAULT_SIDE = {
    "plaintiff": "ours", "petitioner": "ours", "defendant_cc": "ours",
    "defendant": "opposing", "respondent": "opposing", "plaintiff_cc": "opposing", "third_party": "opposing",
}
ORG_RE = re.compile(
    r"\b(ltd|limited|inc|incorporated|corp|corporation|company|co|llp|llc|ulc|society|bank|association|"
    r"partnership|trust|government|ministry|city|district|board|university|group|holdings)\b\.?",
    re.IGNORECASE,
)


def text_version(family: DocumentFamily) -> DocumentFamilyVersion | None:
    """The version to read: the current one with a file, else the newest with a file."""
    versions = family.versions.filter(document_version__isnull=False)
    return versions.filter(is_current=True).first() or versions.order_by("-version_number").first()


def side_for(role: str, family: DocumentFamily) -> str:
    filer = FILER_ROLE.get(family.doc_type.code)
    if family.filed_by and filer:
        filer_side = "ours" if family.filed_by == DocumentFamily.FiledBy.US else "opposing"
        other = "opposing" if filer_side == "ours" else "ours"
        return filer_side if role == filer else other
    return DEFAULT_SIDE.get(role, "neutral")


def _court(proceeding: Proceeding, header: pleading_text.PleadingHeader) -> list[dict]:
    out = []
    for field, value in (
        ("court", header.court),
        ("registry", header.registry),
        ("court_file_number", header.file_number),
    ):
        if not value:
            continue
        current = getattr(proceeding, field)
        state = "same" if current.strip().lower() == value.lower() else ("empty" if not current else "differs")
        out.append({"field": field, "value": value, "current": current, "state": state})
    return out


def _parties(proceeding: Proceeding, family: DocumentFamily, header) -> list[dict]:
    in_case = list(
        counted(ProceedingParty.objects.filter(proceeding=proceeding))
        .exclude(status=ProceedingParty.Status.REMOVED)
        .select_related("party")
    )
    labels = dict(ProceedingParty.Role.choices)
    out = []
    for sp in header.parties:
        key = party_services.name_key(sp.name)
        same = [pp for pp in in_case if party_services.name_key(pp.party.name) == key]
        row = {
            "name": sp.name,
            "kind": "organization" if ORG_RE.search(sp.name) else "person",
            "role": sp.role,
            "role_label": labels.get(sp.role, sp.role),
            "side": side_for(sp.role, family),
            "state": "new",
            "proceeding_party_id": None,
            "party_id": None,
            "similar": [],
        }
        exact_role = next((pp for pp in same if pp.role == sp.role), None)
        if exact_role:
            row.update(state="in_case", proceeding_party_id=exact_role.id, party_id=exact_role.party_id, side=exact_role.side)
        elif same:
            row.update(state="other_role", proceeding_party_id=same[0].id, party_id=same[0].party_id)
        else:
            # Stay within this case: never auto-link a new case's party to a person from another case.
            row["similar"] = [
                {"party_id": p.id, "name": p.name, "exact": score >= 1.0}
                for p, score in party_services.similar_parties(sp.name, proceeding=proceeding)[:3]
            ]
            exact = next((s for s in row["similar"] if s["exact"]), None)
            if exact:
                row.update(state="known", party_id=exact["party_id"])
        out.append(row)
    return out


def _filer(family: DocumentFamily, parties: list[dict]) -> dict | None:
    """Suggest who filed it when the register entry doesn't say and the filer is now a party."""
    if family.party_id:
        return None
    role = FILER_ROLE.get(family.doc_type.code)
    hit = next((p for p in parties if p["role"] == role and p["state"] == "in_case"), None)
    return {"proceeding_party_id": hit["proceeding_party_id"], "name": hit["name"]} if hit else None


def _service(proceeding: Proceeding, family: DocumentFamily, header, parties: list[dict]) -> list[dict]:
    role = FILER_ROLE.get(family.doc_type.code)
    lead = shown(family.party)
    if lead is None:
        hit = next((p for p in parties if p["role"] == role and p["proceeding_party_id"]), None)
        lead = ProceedingParty.objects.filter(pk=hit["proceeding_party_id"]).select_related("party").first() if hit else None
    out = []
    for s in header.service:
        fields = pleading_text.split_address(s.lines)
        recorded = False
        email_recorded = False
        if lead is not None:
            recorded = PartyAddress.objects.filter(
                party=lead.party, kind=PartyAddress.Kind.SERVICE, line1__iexact=fields["line1"],
                postal_code__iexact=fields["postal_code"],
            ).exists()
            email_recorded = bool(s.email) and PartyIdentifier.objects.filter(
                party=lead.party, kind=PartyIdentifier.Kind.EMAIL, value__iexact=s.email
            ).exists()
        out.append({
            "label": s.label,
            "text": "\n".join(s.lines),
            "address": fields,
            "email": s.email,
            "party": {"proceeding_party_id": lead.id, "party_id": lead.party_id, "name": lead.party.name} if lead else None,
            "recorded": recorded,
            "email_recorded": email_recorded,
        })
    return out


def _lawyers(proceeding: Proceeding, family: DocumentFamily, header) -> list[dict]:
    """The lawyer who signed the pleading, and whom they act for: the filing party (or every party in the
    filer's role). Says whether the lawyer is already recorded in this case and for whom."""
    from caseorg_legal.people.models import CaseRole

    role = FILER_ROLE.get(family.doc_type.code)
    clients = list(
        [shown(family.party)] if family.party_id
        else counted(ProceedingParty.objects.filter(proceeding=proceeding, role=role)).exclude(status=ProceedingParty.Status.REMOVED)
    )
    clients = [pp for pp in clients if pp.proceeding_id == proceeding.id]
    out = []
    for signer in header.lawyers:
        person = _exact(signer.name, "person", proceeding=proceeding)
        firm = _exact_firm(signer.firm, proceeding=proceeding) if signer.firm else None
        recorded = (
            CaseRole.objects.filter(proceeding=proceeding, role=CaseRole.Role.LAWYER, party=person).prefetch_related("acts_for").first()
            if person else None
        )
        acting = {pp.id for pp in standing(recorded.acts_for.all())} if recorded else set()
        missing = [pp for pp in clients if pp.id not in acting]
        out.append({
            "name": signer.name,
            "firm": signer.firm,
            "party_id": person.id if person else None,
            "firm_id": firm.id if firm else None,
            "acts_for": [{"id": pp.id, "name": pp.party.name} for pp in clients],
            "side": clients[0].side if clients else side_for(role or "", family),
            "role_id": recorded.id if recorded else None,
            "acting": sorted(acting),
            "similar": [] if person else [
                {"party_id": p.id, "name": p.name}
                for p, _ in party_services.similar_parties(signer.name, kind="person", proceeding=proceeding)[:3]
                if p.kind == "person"
            ],
            # in_case: recorded and acting for every client; partly: recorded, some clients missing; new: not recorded.
            "state": "new" if recorded is None else ("partly" if missing else "in_case"),
        })
    return out


def _exact(name: str, kind: str, *, proceeding: Proceeding | None = None):
    """The recorded person or organization with exactly this name in this proceeding, if there is one."""
    return next(
        (p for p, score in party_services.similar_parties(name, kind=kind, proceeding=proceeding)
         if score >= 1.0 and p.kind == kind),
        None,
    )


def _exact_firm(name: str, *, proceeding: Proceeding):
    """Match a firm already used in this proceeding, or a standalone firm not attached to any other case."""
    from django.db.models import Q
    from caseorg_legal.people.models import CaseRole

    hit = _exact(name, "organization", proceeding=proceeding)
    if hit is not None:
        return hit
    for p, score in party_services.similar_parties(name, kind="organization"):
        if score < 1.0 or p.kind != "organization":
            continue
        in_this_case = CaseRole.objects.filter(proceeding=proceeding, firm=p).exists()
        in_other_case = (
            ProceedingParty.objects.filter(party=p).exclude(proceeding=proceeding).exists()
            or CaseRole.objects.filter(Q(party=p) | Q(firm=p)).exclude(proceeding=proceeding).exists()
        )
        if in_this_case or not in_other_case:
            return p
    return None


def suggestions(proceeding: Proceeding, family: DocumentFamily) -> dict:
    version = text_version(family)
    base = {
        "family_id": family.id,
        "version_id": version.id if version else None,
        "filed_by": family.filed_by,
        "filer_role": FILER_ROLE.get(family.doc_type.code, ""),
        "message": "",
        "court": [],
        "parties": [],
        "filer": None,
        "service": [],
        "lawyers": [],
        "paragraphs": {"stored": version.paragraphs.count() if version else 0},
    }
    if version is None:
        base["message"] = "This document has no file in the case yet, so there is no text to read."
        return base
    try:
        _, run = paragraph_detect.version_run(proceeding, family.id, version.id)
        pages = paragraph_detect.reading_pages(run)
        marks = paragraph_marks.reviewed_marks(
            paragraph_marks.reviewed_rows(version), pages, paragraph_detect.reading_marks(run),
        )
    except ValueError as exc:
        base["message"] = str(exc)
        return base
    header = pleading_text.parse(paragraph_detect.without_struck_pages(pages, marks))
    parties = _parties(proceeding, family, header)
    base.update(
        court=_court(proceeding, header),
        parties=parties,
        filer=_filer(family, parties),
        service=_service(proceeding, family, header, parties),
        lawyers=_lawyers(proceeding, family, header),
    )
    if not (header.court or header.file_number or header.parties or header.service or header.lawyers):
        base["message"] = "Nothing recognisable was found in the heading. If the text reads garbled, use Run OCR."
    return base
