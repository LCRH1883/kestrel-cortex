"""Sync S3 with legal data: citation links in drafts are rewritten across copies, and public law that both
copies imported is adopted, not duplicated. Synthetic data only."""

import uuid

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import Proceeding
from caseorg_core.sync import applier, hooks, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncDevice, SyncIdentity
from caseorg_core.sync.s3_testing import SPOKE, wipe_synced_rows
from caseorg_legal.authorities.models import Authority, AuthorityPinpoint
from caseorg_legal.legislation.models import Instrument, Section, SectionNote

pytestmark = pytest.mark.django_db

FIELD = ("drafts.WorkingRevision", "text")


@pytest.fixture
def user():
    return get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")


def _move_identity(src, dst):
    """Give ``dst`` the sync uuid of ``src``: the same row, numbered differently on another copy."""
    shared = uuid_for(src)
    SyncIdentity.objects.filter(uuid=shared).update(uuid=uuid.uuid4())
    SyncIdentity.objects.filter(table_name=dst._meta.db_table, row_pk=str(dst.pk), deleted_at__isnull=True).update(
        uuid=shared)


def test_citation_links_round_trip_across_different_ids(user):
    Authority.objects.create(style_of_cause="Filler v Filler", created_by=user)
    case = Authority.objects.create(style_of_cause="Ada v Bob", created_by=user)
    pin = AuthorityPinpoint.objects.create(authority=case, start="12", proposition="Good faith", created_by=user)
    inst = Instrument.objects.create(kind="act", code="T-1", short_title="Test Act")
    section = Section.objects.create(instrument=inst, label="5", text="Text")
    text = (
        f"See [Ada]( /c/C1/authorities?id={case.pk}&pin={pin.pk}) and "
        f'<a href="/c/C1/legislation?section={section.pk}&amp;toa=1">s 5</a>, the [Act](/c/C1/legislation?inst={inst.pk}), '
        "[elsewhere](https://example.org/c/x?id=4) and [list](/c/C1/authorities?id=abc)."
    )
    out = hooks.export_text(*FIELD, text)
    assert f"id={uuid_for(case)}&pin={uuid_for(pin)}" in out
    assert f"section={uuid_for(section)}&amp;toa=1" in out and f"inst={uuid_for(inst)}" in out
    assert "https://example.org/c/x?id=4" in out and "authorities?id=abc" in out

    # Another copy holds the same rows under other ids.
    other_case = Authority.objects.create(style_of_cause="Ada v Bob (copy)", created_by=user)
    other_pin = AuthorityPinpoint.objects.create(authority=other_case, start="12", proposition="Good faith", created_by=user)
    _move_identity(case, other_case)
    _move_identity(pin, other_pin)
    back = hooks.import_text(*FIELD, out)
    assert f"id={other_case.pk}&pin={other_pin.pk}" in back
    assert f"section={section.pk}&amp;toa=1" in back and f"inst={inst.pk}" in back

    unknown = f"[x](/c/C1/authorities?id={uuid.uuid4()})"
    assert hooks.import_text(*FIELD, unknown) == unknown  # not on this copy: left as it is


def test_public_law_is_adopted_by_natural_key(user):
    device = SyncDevice.mint("Laptop", SPOKE, user)[0]
    case = Proceeding.objects.create(code="LG1", court_file_number="F-1", court="Test court", title="Law")
    inst = Instrument.objects.create(kind="act", code="C-46", short_title="Criminal Code")
    section = Section.objects.create(instrument=inst, label="718.1", text="Proportionality")
    SectionNote.objects.create(proceeding=case, section=section, body="Key section", created_by=user)
    batch = serializer.export_changes(device, since=0, limit=500)
    by_model = {c["model"]: c for c in batch["changes"]}
    assert by_model["legislation.Instrument"]["natural_key"] == {"jurisdiction": inst.jurisdiction, "kind": "act",
                                                                 "code": "C-46"}
    assert by_model["legislation.Section"]["natural_key"] == {"instrument_uuid": str(uuid_for(inst)),
                                                              "label": "718.1"}
    hub_section = uuid_for(section)

    wipe_synced_rows()  # a fresh desktop that imported the same Act itself
    Instrument.objects.create(kind="act", code="Z-9", short_title="Filler")
    mine = Instrument.objects.create(kind="act", code="C-46", short_title="Criminal Code")
    my_section = Section.objects.create(instrument=mine, label="718.1", text="Proportionality")
    summary = applier.apply_batch(batch["changes"], default_user=user)
    assert summary["integrity_alarms"] == [] and summary["errors"] == [], summary

    assert Instrument.objects.filter(code="C-46").count() == 1 and Section.objects.count() == 1
    assert uuid_for(my_section) == hub_section
    note = SectionNote.objects.get()
    assert note.section == my_section and note.proceeding.code == "LG1"


def test_missing_section_and_its_return_follow_the_same_note_after_sync(user):
    from caseorg_legal.legislation.provincial import upload_law

    device = SyncDevice.mint("Laptop", SPOKE, user)[0]
    case = Proceeding.objects.create(code="LG2", court_file_number="F-2", court="Test court", title="Saved page")
    fields = dict(jurisdiction="ab", kind="act", title="Synthetic records", citation="SYN", user=user,
                  official_url="", filename="record.html")
    page = b"<p>1 Storage.</p><p>2 Delivery.</p>"
    upload_law(data=page, **fields)
    section = Section.objects.get(label="2")
    SectionNote.objects.create(proceeding=case, section=section, body="Delivery note", created_by=user)
    identity = uuid_for(section)
    first = serializer.export_changes(device, since=0, limit=500)
    shorter = b"<p>1 Storage.</p>"
    review, _ = upload_law(data=shorter, preview=True, **fields)
    upload_law(data=shorter, preview_key=review["preview_key"], **fields)
    omitted = serializer.export_changes(device, since=first["next_cursor"], limit=500)
    review, _ = upload_law(data=page, preview=True, **fields)
    upload_law(data=page, preview_key=review["preview_key"], **fields)
    restored = serializer.export_changes(device, since=omitted["next_cursor"], limit=500)

    wipe_synced_rows()
    for batch, missing in ((first, False), (omitted, True), (restored, False)):
        result = applier.apply_batch(batch["changes"], default_user=user)
        assert not result["integrity_alarms"] and not result["errors"], result
        note = SectionNote.objects.get()
        assert uuid_for(note.section) == identity and note.body == "Delivery note"
        assert note.section.missing_from_source is missing and not note.section.explicitly_repealed
        assert Section.objects.count() == 2
