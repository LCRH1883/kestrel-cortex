"""The legal module's people of a case for core features (``caseorg_core.cases.case_people``): everyone with a
case role, and adding a person found in the evidence as "mentioned only" (proposed, outside), for you to confirm
or change on the Case page."""

from __future__ import annotations

from caseorg_core.cases.models import Party, Proceeding

from .models import CaseRole


def members(proceeding: Proceeding) -> dict[int, str]:
    out: dict[int, str] = {}
    for role in CaseRole.objects.filter(proceeding=proceeding).order_by("id"):
        out.setdefault(role.party_id, role.get_role_display())
    return out


def firms(proceeding: Proceeding) -> set[int]:
    return set(CaseRole.objects.filter(proceeding=proceeding, firm__isnull=False).values_list("firm_id", flat=True))


def add_mentioned(*, proceeding: Proceeding, party: Party, user=None, note: str = "") -> str:
    role, created = CaseRole.objects.get_or_create(
        proceeding=proceeding, party=party, role=CaseRole.Role.MENTIONED,
        defaults={"status": CaseRole.Status.PROPOSED, "connection": CaseRole.Connection.OUTSIDE,
                  "side": CaseRole.Side.UNKNOWN, "note": note[:2000]},
    )
    return f"{party.name}: {role.get_role_display().lower()}, {role.get_status_display().lower()}" + (
        "" if created else " (already recorded)")
