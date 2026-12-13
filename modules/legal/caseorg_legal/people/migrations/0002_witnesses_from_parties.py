"""Witnesses move from the parties to the claim to the people of a case (expand step).

Every ``ProceedingParty`` with role "witness" gets a matching ``CaseRole`` (role witness, same case and person,
confirmed, took part). The party rows are left as they are, so anything that points at them still reads; a later
release removes the witness party role (contract step). Running it again adds nothing: a witness who already has a
witness role in that case is skipped. Going back changes nothing, because the roles may have been edited since.
"""

from datetime import date

from django.db import migrations

SIDES = {"ours": "ours", "opposing": "opposing", "neutral": "neutral"}


def copy_witnesses(apps, schema_editor=None) -> int:
    ProceedingParty = apps.get_model("cases", "ProceedingParty")
    CaseRole = apps.get_model("people", "CaseRole")
    made = 0
    for pp in ProceedingParty.objects.filter(role="witness").order_by("id"):
        if CaseRole.objects.filter(proceeding_id=pp.proceeding_id, party_id=pp.party_id, role="witness").exists():
            continue
        removed = pp.status == "removed"
        note = pp.notes or ""
        if pp.representative:
            note = (note + "\n" if note else "") + f"Representative: {pp.representative}"
        CaseRole.objects.create(
            proceeding_id=pp.proceeding_id,
            party_id=pp.party_id,
            role="witness",
            side=SIDES.get(pp.side, "unknown"),
            connection="participant",
            status="confirmed",
            valid_from=pp.added_on,
            # A witness taken off the case without a date ends today, so it does not read as current.
            valid_to=(pp.removed_on or date.today()) if removed else None,
            note=note,
        )
        made += 1
    return made


def keep_roles(apps, schema_editor) -> None:
    """Nothing to undo: the copied roles may have been edited, and the party rows were never changed."""


class Migration(migrations.Migration):

    dependencies = [
        ("people", "0001_initial"),
        ("cases", "0006_party_merge"),
    ]

    operations = [
        migrations.RunPython(copy_witnesses, keep_roles),
    ]
