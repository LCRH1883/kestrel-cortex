"""Invented people of the demo cases (beside the parties to the claim), for ``seed_demo``.

Removing a demo case removes its case roles with it (they belong to the proceeding).
"""

from __future__ import annotations

from caseorg_core.cases.models import Party, Proceeding

from .models import CaseRole

# (case code, name, short name, role, side)
PEOPLE = [
    ("C3", "Casey Morgan", "Morgan", CaseRole.Role.WITNESS, CaseRole.Side.NEUTRAL),
]


def seed_people() -> list[str]:
    out = []
    for code, name, short, role, side in PEOPLE:
        proceeding = Proceeding.objects.filter(code=code, is_synthetic=True).first()
        if proceeding is None:
            continue
        party, _ = Party.objects.get_or_create(name=name, defaults={"kind": Party.Kind.PERSON, "short_name": short})
        _, created = CaseRole.objects.get_or_create(
            proceeding=proceeding, party=party, role=role,
            defaults={"side": side, "status": CaseRole.Status.CONFIRMED, "connection": CaseRole.Connection.PARTICIPANT},
        )
        if created:
            out.append(f"people: {name} added to {code} as {role}")
    return out
