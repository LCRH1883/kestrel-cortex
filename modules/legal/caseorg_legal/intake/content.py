"""What a Notice of Civil Claim draft is built from: the case's parties, claims, evidence and relief.

Evidence is read only through the scope layer (arguments.visible_uses). Items the user tagged "not for
court" are still listed in the private draft, marked so the pleading doesn't rely on them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from caseorg_core.cases.groups import claim_sides, side_text
from caseorg_core.cases.models import ClaimIssue, Joinder, PartyAddress, PartyGroup, Proceeding, ProceedingParty
from caseorg_core.cases.roles import counted, standing
from caseorg_core.review import policy
from caseorg_legal.analysis.services.common import text_place
from caseorg_legal.arguments import services as evidence_services
from caseorg_legal.relief.models import ReliefSought
from caseorg_legal.relief.services import relief_payload

PLAINTIFF_ROLES = (ProceedingParty.Role.PLAINTIFF,)
DEFENDANT_ROLES = (ProceedingParty.Role.DEFENDANT,)


@dataclass
class Party:
    name: str
    representative: str
    proposed: bool


@dataclass
class Evidence:
    label: str
    locator: str
    direction: str
    note: str
    not_for_court: bool


@dataclass
class Claim:
    local_id: str
    title: str
    by: str
    against: str
    evidence: list[Evidence]


@dataclass
class Relief:
    local_id: str
    wording: str
    detail: str


@dataclass
class Form1Content:
    court: str
    registry: str
    file_number: str
    plaintiffs: list[Party]
    defendants: list[Party]
    defined_terms: list[str]
    claims: list[Claim]
    relief: list[Relief]
    service_addresses: list[str]
    gaps: list[str] = field(default_factory=list)


def _parties(proceeding: Proceeding, roles) -> list[Party]:
    rows = (
        counted(ProceedingParty.objects.filter(proceeding=proceeding, role__in=roles))
        .exclude(status=ProceedingParty.Status.REMOVED)
        .select_related("party")
        .order_by("role", "order", "party__name")
    )
    return [Party(r.party.name, r.representative, r.status == ProceedingParty.Status.PROPOSED) for r in rows]


def _locator(use) -> str:
    a = use.anchor
    if place := text_place(a):
        return place
    if a.page_start and a.page_end and a.page_end != a.page_start:
        return f"pp. {a.page_start}–{a.page_end}"
    return f"p. {a.page_start}" if a.page_start else ""


class Gap(str):
    """A checklist line: plain text in the Word guide, plus where in the case to fix it (a path under /c/<code>/,
    or ``answers`` for the answers to the served pleading). Being a str, everything that reads gaps as text works."""

    to: str

    def __new__(cls, text: str, to: str = ""):
        gap = super().__new__(cls, text)
        gap.to = to
        return gap


def _joinder_text(side: dict) -> str:
    names = side_text(side)
    join = side["joinder"]
    return f"{names} ({Joinder(join).label.lower()})" if names and join not in ("", Joinder.NOT_STATED) else names


def _claims(proceeding: Proceeding, gaps: list[str], include) -> list[Claim]:
    claims = []
    for claim in ClaimIssue.objects.filter(proceeding=proceeding).exclude(status__in=ClaimIssue.NOT_ADVANCED).order_by("order", "id"):
        sides = claim_sides(claim)
        if include(claim, sides):
            claims.append((claim, sides))
    uses_by_claim: dict[int, list] = {}
    for use in evidence_services.visible_uses(proceeding, claim_id__in=[claim.id for claim, _ in claims]):
        uses_by_claim.setdefault(use.claim_id, []).append(use)
    flagged: dict[int, bool] = {}

    def not_for_court(item) -> bool:
        if item.id not in flagged:
            flagged[item.id] = policy.privilege_block(proceeding, item=item) is not None
        return flagged[item.id]

    out = []
    for c, sides in claims:
        by, against = _joinder_text(sides["advanced_by"]), _joinder_text(sides["against"])
        if not by:
            gaps.append(Gap(f"{c.local_id}: choose who brings this claim.", f"claims/{c.local_id}"))
        if not against:
            gaps.append(Gap(f"{c.local_id}: choose who the claim is against.", f"claims/{c.local_id}"))
        uses = uses_by_claim.get(c.id, [])
        if not uses:
            gaps.append(Gap(f"{c.local_id}: no evidence linked yet.", f"claims/{c.local_id}"))
        out.append(
            Claim(
                c.local_id,
                c.title,
                by,
                against,
                [
                    Evidence(
                        u.anchor.version.evidence_item.label,
                        _locator(u),
                        u.get_direction_display(),
                        u.explanation or (u.anchor.quote or u.anchor.description or "")[:240],
                        not_for_court(u.evidence_item),
                    )
                    for u in uses
                ],
            )
        )
    if not claims:
        gaps.append(Gap("No claims recorded yet: Part 1 needs the material facts of each claim.", "claims"))
    return out


def _relief(proceeding: Proceeding, gaps: list[str], include) -> list[Relief]:
    items = ReliefSought.objects.filter(proceeding=proceeding, status=ReliefSought.Status.SOUGHT).order_by("order", "id")
    out = []
    for r in items:
        p = relief_payload(r)
        if not include(r, p):
            continue
        against = _joinder_text(p["sides"]["against"])
        detail = " · ".join(
            x
            for x in (
                r.local_id,
                f"against {against}" if against else "against: not chosen",
                f"rests on {', '.join(c['local_id'] for c in p['claims'])}" if p["claims"] else "general relief",
                f"{r.currency} {r.amount:,.2f}" if r.amount is not None else "",
            )
            if x
        )
        out.append(Relief(r.local_id, r.wording, detail))
    if not out:
        gaps.append(Gap("No relief recorded: Part 2 needs the relief sought (Court case → Details → What is being asked for).", "case/relief"))
    return out


def service_addresses(proceeding: Proceeding, parties, gaps: list[str]) -> list[str]:
    out = []
    for pp in parties:
        addr = (
            PartyAddress.objects.filter(party=pp.party, kind=PartyAddress.Kind.SERVICE, proceeding=proceeding).first()
            or PartyAddress.objects.filter(party=pp.party, kind=PartyAddress.Kind.SERVICE, proceeding__isnull=True).first()
        )
        if addr is None:
            gaps.append(Gap(f"No address for service for {pp.party.name} (People → Parties & groups → Addresses).", f"case/parties?party={pp.id}"))
            continue
        line = ", ".join(x for x in (addr.line1, addr.line2, addr.city, addr.region, addr.postal_code, addr.country) if x)
        out.append(f"{pp.party.name}: {line}")
    return out


def claim_branch(filers: dict, recipients: dict) -> str:
    """Recognize additional claims from their selected litigation roles, including groups."""
    roles = ProceedingParty.Role
    by = {p["role"] for p in filers["covered"]}
    against = {p["role"] for p in recipients["covered"]}
    if roles.THIRD_PARTY in against:
        return "third_party"
    if roles.PLAINTIFF_BY_COUNTERCLAIM in by or roles.DEFENDANT_BY_COUNTERCLAIM in against:
        return "counterclaim"
    if by == {roles.DEFENDANT} and roles.PLAINTIFF in against:
        return "counterclaim"
    return "main"


def _defined_terms(proceeding: Proceeding, *, party_ids: set[int] | None = None) -> list[str]:
    out = []
    for g in PartyGroup.objects.filter(proceeding=proceeding, kind=PartyGroup.Kind.CUSTOM).exclude(defined_term=""):
        members = list(g.members.select_related("party__party").exclude(party__status=ProceedingParty.Status.REMOVED))
        members = standing(m.party for m in members)
        if party_ids is not None and any(pp.id not in party_ids for pp in members):
            continue
        names = [pp.party.name for pp in members]
        if names:
            joined = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
            out.append(f"{joined} (together, “{g.defined_term}”)")
    return out


def gather(proceeding: Proceeding) -> Form1Content:
    gaps: list[str] = []
    plaintiffs, defendants = _parties(proceeding, PLAINTIFF_ROLES), _parties(proceeding, DEFENDANT_ROLES)
    if not plaintiffs:
        gaps.append(Gap("No plaintiff yet (People → Parties & groups).", "case/parties"))
    if not defendants:
        gaps.append(Gap("No defendant yet (People → Parties & groups).", "case/parties"))
    if not proceeding.registry:
        gaps.append(Gap("No registry chosen (Court case → Details).", "case/details"))
    claims = _claims(proceeding, gaps, lambda _claim, sides: claim_branch(sides["advanced_by"], sides["against"]) == "main")
    claim_ids = {claim.local_id for claim in claims}

    def main_relief(_item, payload):
        sides = payload["sides"]
        linked = payload["claims"]
        return claim_branch(sides["sought_by"], sides["against"]) == "main" and (
            not linked or any(claim["local_id"] in claim_ids for claim in linked)
        )

    relief = _relief(proceeding, gaps, main_relief)
    ours = counted(ProceedingParty.objects.filter(
        proceeding=proceeding, role__in=PLAINTIFF_ROLES, side=ProceedingParty.Side.OURS
    )).exclude(status=ProceedingParty.Status.REMOVED).select_related("party")
    addresses = service_addresses(proceeding, ours, gaps)
    return Form1Content(
        court=proceeding.court or "Supreme Court of British Columbia",
        registry=proceeding.registry,
        file_number=proceeding.court_file_number,
        plaintiffs=plaintiffs,
        defendants=defendants,
        defined_terms=_defined_terms(proceeding),
        claims=claims,
        relief=relief,
        service_addresses=addresses,
        gaps=gaps,
    )
