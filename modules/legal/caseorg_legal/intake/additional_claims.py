"""Counterclaim and Third Party Notice draft content and party selection."""

from caseorg_core.cases.models import ProceedingParty
from caseorg_core.cases.roles import standing
from caseorg_legal.register.models import DocumentFamily

from . import content, form1
from .models import PleadingDraft

Role = ProceedingParty.Role
FORMS = {
    PleadingDraft.Form.COUNTERCLAIM: ("counterclaim", DocumentFamily.Branch.COUNTERCLAIM),
    PleadingDraft.Form.THIRD_PARTY: ("third_party_notice", DocumentFamily.Branch.THIRD_PARTY),
}


def _selected(proceeding, ids, label):
    if not isinstance(ids, list) or not ids or any(type(pk) is not int or pk < 1 for pk in ids):
        raise ValueError(f"Choose {label} from this case.")
    parties = list(
        proceeding.parties.filter(pk__in=ids)
        .exclude(status=ProceedingParty.Status.REMOVED)
        .select_related("party")
    )
    if len(parties) != len(ids) or len({p.party_id for p in parties}) != len(ids):
        raise ValueError(f"Choose each {label} from this case once.")
    return parties


def select_parties(proceeding, form, filer_ids, recipient_ids):
    filers = _selected(proceeding, filer_ids, "filing parties")
    recipients = _selected(proceeding, recipient_ids, "recipients")
    if any(p.side != ProceedingParty.Side.OURS or p.role == Role.WITNESS for p in filers):
        raise ValueError("Choose filing parties on our side.")
    if {p.party_id for p in filers} & {p.party_id for p in recipients}:
        raise ValueError("A party cannot be both a filer and a recipient.")
    if form == PleadingDraft.Form.COUNTERCLAIM:
        if any(p.role != Role.DEFENDANT for p in filers):
            raise ValueError("Choose defendants in the main action to file the counterclaim.")
        if not any(p.role == Role.PLAINTIFF for p in recipients):
            raise ValueError("A counterclaim must name a plaintiff in the main action as a recipient.")
        if any(p.role not in (Role.PLAINTIFF, Role.DEFENDANT, Role.DEFENDANT_BY_COUNTERCLAIM) for p in recipients):
            raise ValueError("Choose plaintiffs, defendants, or defendants by way of counterclaim as recipients.")
    elif any(p.role != Role.THIRD_PARTY for p in recipients):
        raise ValueError("Choose recipients with the Third party role.")
    return filers, recipients


def counterclaim_filing_roles(proceeding, filers):
    """Reuse each main defendant's additional case role, or record it as Proposed."""
    roles = []
    for filer in filers:
        role, _created = proceeding.parties.get_or_create(
            party=filer.party,
            role=Role.PLAINTIFF_BY_COUNTERCLAIM,
            defaults={
                "side": filer.side,
                "status": ProceedingParty.Status.PROPOSED,
                "representative": filer.representative,
            },
        )
        if role.status == ProceedingParty.Status.REMOVED or role.side != ProceedingParty.Side.OURS:
            raise ValueError(f"Check the counterclaim role for {filer.party.name} on the Case page.")
        roles.append(role)
    return roles


def _matches(side, ids):
    covered = {p["id"] for p in side["covered"]}
    return bool(covered) and covered <= ids


def _overlaps(side, ids):
    return any(p["id"] in ids for p in side["covered"])


def gather(proceeding, form, filers, recipients):
    filers, recipients = standing(filers), standing(recipients)
    gaps: list[str] = []
    if not proceeding.court_file_number:
        gaps.append(content.Gap("No court file number recorded.", "case/details"))
    if not proceeding.registry:
        gaps.append(content.Gap("No registry chosen (Court case → Details).", "case/details"))
    for party in filers + recipients:
        if party.status == ProceedingParty.Status.REMOVED:
            gaps.append(content.Gap(f"{party.party.name} is marked Removed.", f"case/parties?party={party.id}"))

    plaintiffs = content._parties(proceeding, content.PLAINTIFF_ROLES)
    defendants = content._parties(proceeding, content.DEFENDANT_ROLES)
    if not plaintiffs or not defendants:
        gaps.append(content.Gap("Complete the main action's parties for the style of proceeding.", "case/parties"))

    doc_type, branch = FORMS[form]
    counterclaim = doc_type == "counterclaim"
    filed_by = {p.id for p in filers if p.status != ProceedingParty.Status.REMOVED}
    against = {p.id for p in recipients if p.status != ProceedingParty.Status.REMOVED}
    if counterclaim:
        filed_by.update(
            proceeding.parties.filter(role=Role.DEFENDANT, party_id__in=[p.party_id for p in filers])
            .exclude(status=ProceedingParty.Status.REMOVED)
            .values_list("id", flat=True)
        )
        # An original plaintiff or defendant can also be recorded under a counterclaim role.
        against.update(
            proceeding.parties.filter(
                role__in=(Role.PLAINTIFF, Role.DEFENDANT, Role.DEFENDANT_BY_COUNTERCLAIM),
                party_id__in=[p.party_id for p in recipients],
            )
            .exclude(status=ProceedingParty.Status.REMOVED)
            .values_list("id", flat=True)
        )

    def include_claim(claim, sides):
        by, to = sides["advanced_by"], sides["against"]
        if content.claim_branch(by, to) != branch:
            return False
        matches = _matches(by, filed_by) and _matches(to, against)
        if not matches and _overlaps(by, filed_by) and _overlaps(to, against):
            gaps.append(content.Gap(
                f"{claim.local_id}: the claim includes parties outside this draft.", f"claims/{claim.local_id}",
            ))
        return matches

    claims = content._claims(proceeding, gaps, include_claim)
    claim_ids = {claim.local_id for claim in claims}

    def include_relief(item, payload):
        if item.source_paragraph_id:
            return False
        sides = payload["sides"]
        by, to = sides["sought_by"], sides["against"]
        linked = {claim["local_id"] for claim in payload["claims"]}
        if linked:
            return linked <= claim_ids and all(
                _matches(side, ids) or not (side["party_ids"] or side["group_ids"])
                for side, ids in ((by, filed_by), (to, against))
            )
        return content.claim_branch(by, to) == branch and _matches(by, filed_by) and _matches(to, against)

    form_content = content.Form1Content(
        court=proceeding.court or "Supreme Court of British Columbia",
        registry=proceeding.registry,
        file_number=proceeding.court_file_number,
        plaintiffs=plaintiffs,
        defendants=defendants,
        defined_terms=content._defined_terms(proceeding, party_ids=filed_by | against),
        claims=claims,
        relief=content._relief(proceeding, gaps, include_relief),
        service_addresses=content.service_addresses(proceeding, filers, gaps),
        gaps=gaps,
    )
    return form_content


def build(title, proceeding, form, filers, recipients):
    filers, recipients = standing(filers), standing(recipients)  # each person is printed once, by one name
    form_content = gather(proceeding, form, filers, recipients)
    counterclaim = form == PleadingDraft.Form.COUNTERCLAIM
    extra_recipients = recipients
    if counterclaim:
        originals = proceeding.parties.filter(role__in=(Role.PLAINTIFF, Role.DEFENDANT)).exclude(
            status=ProceedingParty.Status.REMOVED
        ).values_list("party_id", flat=True)
        original_ids = set(originals)
        extra_recipients = [p for p in recipients if p.party_id not in original_ids]
    additional = form1.AdditionalClaim(
        form_number=3 if counterclaim else 5,
        response_number=4 if counterclaim else 6,
        filers=[p.party.name for p in filers],
        recipients=[p.party.name for p in recipients],
        extra_parties=[
            content.Party(p.party.name, p.representative, p.status == ProceedingParty.Status.PROPOSED)
            for p in extra_recipients
        ],
        extra_role=(
            ("Defendants" if len(extra_recipients) > 1 else "Defendant") + " by way of counterclaim"
            if counterclaim else ("Third parties" if len(extra_recipients) > 1 else "Third party")
        ),
        claim_heading="Claim of the defendants bringing the counterclaim" if counterclaim else "Claim of the claiming parties",
        service_heading="Address for service of the defendants bringing the counterclaim" if counterclaim
        else "Address for service of the claiming parties",
    )
    return form1.build(title, form_content, additional)
