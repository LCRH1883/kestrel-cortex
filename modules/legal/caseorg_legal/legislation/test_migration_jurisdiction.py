"""Migration 0002: existing federal rows become jurisdiction "ca" with their licence note; nothing is lost."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

BEFORE = [("legislation", "0001_initial")]
AFTER = [("legislation", "0002_provincial")]


@pytest.mark.django_db(transaction=True)
def test_federal_rows_survive_with_jurisdiction_ca():
    executor = MigrationExecutor(connection)
    executor.migrate(BEFORE)
    old = executor.loader.project_state(BEFORE).apps
    Instrument = old.get_model("legislation", "Instrument")
    Section = old.get_model("legislation", "Section")
    inst = Instrument.objects.create(kind="act", code="C-46", short_title="Criminal Code")
    Section.objects.create(instrument=inst, label="1", text="Short title", text_sha="x")
    Instrument.objects.create(kind="regulation", code="C-46", short_title="Same code, other kind")

    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(AFTER)
    new = executor.loader.project_state(AFTER).apps
    Instrument = new.get_model("legislation", "Instrument")
    rows = list(Instrument.objects.order_by("kind").values(
        "id", "jurisdiction", "source", "licence_note", "structured", "fetched_at"))
    assert [r["jurisdiction"] for r in rows] == ["ca", "ca"]
    assert rows[0]["id"] == inst.id
    assert all(r["source"] == "justice_xml" and r["structured"] for r in rows)
    assert all(r["licence_note"].startswith("Contains information licensed under the Open Government Licence")
               for r in rows)
    assert all(r["fetched_at"] is not None for r in rows)
    assert new.get_model("legislation", "Section").objects.filter(instrument_id=inst.id, label="1").exists()
    # the same code is now allowed in another jurisdiction
    Instrument.objects.create(jurisdiction="on", kind="act", code="C-46")
    with connection.cursor() as cur:
        names = set(connection.introspection.get_constraints(cur, "legislation_instrument"))
    assert "uniq_instrument_jur_kind_code" in names and "uniq_instrument_kind_code" not in names
    Instrument.objects.all().delete()
