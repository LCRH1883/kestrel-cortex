"""Apply one source-checked pleading proposal after explicit confirmation."""

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404

from caseorg_core.cases import groups, parties
from caseorg_core.cases.api import FILE_NUMBER_TAKEN, _attach_party, _file_number_taken, next_claim_local_id
from caseorg_core.cases.models import ClaimIssue, Party, PartyAddress, PartyGroup, PartyIdentifier, Proceeding, ProceedingParty
from caseorg_core.cases.roles import counted, standing
from caseorg_legal.people.models import CaseRole
from caseorg_legal.register import filers, paragraph_detect, paragraph_marks, services
from caseorg_legal.register.models import DocumentFamily
from caseorg_legal.register.paragraph_edit import Edit

from . import local_suggest, pleading_text, suggest

SuggestionError = local_suggest.SuggestionError


def _case_parties(proceeding):
    return counted(proceeding.parties.exclude(status=ProceedingParty.Status.REMOVED)).select_related("party")


def _court(proceeding, proposal):
    field, value = proposal["kind"], proposal["value"]
    current = getattr(proceeding, field)
    if current.casefold() == value.casefold():
        return
    if current != proposal["current"]:
        raise SuggestionError("This court detail changed. Generate suggestions again before replacing it.", 409)
    court = value if field == "court" else proceeding.court
    number = value if field == "court_file_number" else proceeding.court_file_number
    if _file_number_taken(court, number, exclude_pk=proceeding.pk):
        raise SuggestionError(FILE_NUMBER_TAKEN, 409)
    setattr(proceeding, field, value)
    proceeding.save(update_fields=[field])


def _party(proceeding, family, proposal, side):
    name = pleading_text.tidy_name(proposal["value"])
    role = proposal["role"]
    kind = Party.Kind.ORGANIZATION if suggest.ORG_RE.search(name) else Party.Kind.PERSON
    key = parties.name_key(name)
    exact = [pp for pp in proceeding.parties.select_related("party") if parties.name_key(pp.party.name) == key]
    if any(pp.role == role and pp.status != ProceedingParty.Status.REMOVED for pp in exact):
        return
    if any(pp.role == role for pp in exact):
        raise SuggestionError("This party was removed. Restore their role from the Parties section.", 409)
    known_ids = {pp.party_id for pp in exact}
    if len(known_ids) > 1:
        raise SuggestionError("Several people in this case have this name. Choose the party in the Parties section.", 409)
    if side is None:
        side = suggest.side_for(role, family)
    if side not in ProceedingParty.Side.values:
        raise SuggestionError("Choose a side for this party.")
    _, error = _attach_party(proceeding, {
        "party_id": next(iter(known_ids), None), "name": name, "kind": kind, "short_name": "", "role": role, "side": side,
    })
    if error:
        raise SuggestionError(error, 409)


def _filing_parties(proceeding, family):
    explicit, filing_groups = filers.selection(family)
    party_ids = {pp.pk for pp in standing(explicit)}
    for group in filing_groups:
        party_ids.update(pp.pk for pp in parties.group_members(group))
    rows = _case_parties(proceeding)
    if explicit or filing_groups:
        return list(rows.filter(pk__in=party_ids))
    role = suggest.FILER_ROLE.get(family.doc_type.code)
    return list(rows.filter(role=role)) if role else []


def _group(proceeding, proposal):
    name = proposal["value"]
    member_ids = []
    in_case = list(_case_parties(proceeding))
    for name_in_pleading in proposal["members"]:
        key = parties.name_key(name_in_pleading)
        hits = [pp.pk for pp in in_case if parties.name_key(pp.party.name) == key]
        if len(hits) != 1:
            raise SuggestionError(f"Record one unambiguous case role for {name_in_pleading} before adding this group.", 409)
        member_ids.extend(hits)
    existing = PartyGroup.objects.filter(proceeding=proceeding, kind=PartyGroup.Kind.CUSTOM, name__iexact=name).first()
    if existing:
        if set(existing.members.values_list("party_id", flat=True)) == set(member_ids):
            return
        raise SuggestionError("A group with this name already exists with different members. Review it in Groups.", 409)
    groups.create_group(proceeding, name=name, defined_term=name, member_ids=member_ids)


def _lawyer(proceeding, family, proposal):
    clients = _filing_parties(proceeding, family)
    if not clients:
        raise SuggestionError("Add the filing party before recording their lawyer.", 409)
    name = pleading_text.tidy_name(proposal["value"])
    person = suggest._exact(name, Party.Kind.PERSON, proceeding=proceeding)
    if person is None:
        person = Party.objects.create(name=name, kind=Party.Kind.PERSON)
    existing = CaseRole.objects.filter(proceeding=proceeding, role=CaseRole.Role.LAWYER, party=person)
    row = next((r for r in existing if r.is_current), None)
    if row is None:
        sides = {client.side for client in clients}
        side = next(iter(sides)) if len(sides) == 1 else CaseRole.Side.UNKNOWN
        row = CaseRole.objects.create(proceeding=proceeding, role=CaseRole.Role.LAWYER, party=person, side=side)
    row.acts_for.add(*clients)


def _service_detail(proceeding, family, proposal):
    clients = _filing_parties(proceeding, family)
    if len(clients) != 1:
        raise SuggestionError("Set a single filing party before adding their contact details.", 409)
    party = clients[0].party
    if proposal["kind"] == "email":
        value = proposal["value"]
        PartyIdentifier.objects.get_or_create(
            party=party, kind=PartyIdentifier.Kind.EMAIL, normalized=value.lower(),
            defaults={"value": value, "is_contact": True, "source": PartyIdentifier.Source.AI},
        )
        return
    address = pleading_text.split_address(proposal["value"].splitlines())
    if not address["line1"]:
        raise SuggestionError("The proposed address has no street line.")
    address = {key: value[:PartyAddress._meta.get_field(key).max_length] for key, value in address.items()}
    PartyAddress.objects.get_or_create(
        proceeding=proceeding, party=party, kind=PartyAddress.Kind.SERVICE, **address,
        defaults={"source": family.display_label[:200]},
    )


def _claim(user, proceeding, selected, proposal):
    pages = paragraph_detect.reading_pages(selected.reading)
    marks = paragraph_detect.reading_marks(selected.reading)
    reviewed = paragraph_marks.reviewed_marks(selected.reviewed, pages, marks)
    paragraphs = paragraph_detect.detect_paragraphs(pages, reviewed)
    detected = local_suggest._claims_paragraph(paragraphs, proposal["page"], proposal["quote"])
    locator = proposal["paragraph"]
    if detected is None or (detected.part, detected.label, detected.offset) != (
        locator["part"], locator["label"], locator["offset"],
    ):
        raise SuggestionError("The source paragraph changed. Generate suggestions again.", 409)

    version = selected.version
    edit = Edit(proceeding, version.family_id, version.pk, user)
    hits = paragraph_detect.RecordedParagraphs(edit.paras).at(
        detected.part, detected.label, detected.page, detected.offset,
    )
    if not local_suggest._still_supported(proposal, hits):
        raise SuggestionError("The recorded paragraph differs from the suggestion. Check the pleading worksheet.", 409)
    if hits:
        paragraph = hits[0]
    else:
        paragraph = paragraph_detect.insert_detected(edit, detected, keep_label=True)
        edit.finish(reading=(pages, marks))
    title = proposal["value"]
    match = paragraph.claim_links.filter(claim__proceeding=proceeding, claim__title__iexact=title).select_related("claim").first()
    if match:
        return match.claim.local_id
    clients = _filing_parties(proceeding, version.family)
    claim = ClaimIssue.objects.create(
        proceeding=proceeding, local_id=next_claim_local_id(proceeding), title=title,
        order=proceeding.claims.count() + 1, advanced_by=clients[0] if len(clients) == 1 else None,
    )
    services.link_paragraphs_to_claim(proceeding, user, {"claim_local_id": claim.local_id, "paragraph_ids": [paragraph.pk]})
    return claim.local_id


@transaction.atomic
def confirm(user, proceeding, family, *, token, side):
    proceeding = get_object_or_404(Proceeding.objects.select_for_update(), pk=proceeding.pk)
    family = DocumentFamily.objects.select_for_update().filter(pk=family.pk, proceeding=proceeding).first()
    if family is None or not family.doc_type.is_pleading:
        raise Http404("No such pleading in this case.")
    selected, proposal = local_suggest.verified_proposal(user, proceeding, family, token)
    kind = proposal["kind"]
    if kind in local_suggest.COURT_FIELDS:
        _court(proceeding, proposal)
    elif kind == "party":
        _party(proceeding, family, proposal, side)
    elif kind == "group":
        _group(proceeding, proposal)
    elif kind == "lawyer":
        _lawyer(proceeding, family, proposal)
    elif kind in {"address", "email"}:
        _service_detail(proceeding, family, proposal)
    else:
        claim = _claim(user, proceeding, selected, proposal)
        return {"message": f"Claim {claim} recorded.", "claim": claim}
    return {"message": "Suggestion recorded."}
