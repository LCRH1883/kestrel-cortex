"""Reading what a request sends for applications and orders. A ValueError says what is wrong."""

from datetime import date, datetime

from django.utils import timezone
from django.utils.dateparse import parse_date

from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_legal.court_calendar.times import court_instant
from caseorg_legal.register.models import DocumentFamily


def party_name(pp: ProceedingParty | None) -> str:
    if pp is None:
        return ""
    return pp.party.display_name


def parse_day(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        parsed = parse_date(value.strip())
        if parsed is None:
            raise ValueError(f"Invalid date: {value!r}")
        return parsed
    raise ValueError(f"Invalid date: {value!r}")


def parse_instant(value) -> datetime | None:
    return court_instant(value, timezone.get_current_timezone(), "scheduled_for")


def choice(value: str, choices_cls, field_name: str) -> str:
    valid = {c[0] for c in choices_cls.choices}
    if value not in valid:
        raise ValueError(f"Invalid {field_name}: {value!r}")
    return value


def get_party(proceeding: Proceeding, party_id, field_name: str = "party") -> ProceedingParty | None:
    if party_id in (None, ""):
        return None
    pp = ProceedingParty.objects.select_related("party").filter(
        proceeding=proceeding, id=party_id
    ).first()
    if pp is None:
        raise ValueError(f"{field_name} {party_id} does not belong to proceeding {proceeding.code}")
    return pp


def get_family(proceeding: Proceeding, family_id, field_name: str = "family") -> DocumentFamily | None:
    if family_id in (None, ""):
        return None
    fam = DocumentFamily.objects.filter(proceeding=proceeding, id=family_id).first()
    if fam is None:
        raise ValueError(f"{field_name} {family_id} does not belong to proceeding {proceeding.code}")
    return fam
