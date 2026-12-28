"""A received mention review is found again by this copy's matcher, and waits when it cannot be checked here.

Invented names and documents only.
"""

from copy import deepcopy
from uuid import uuid4

from django.db import transaction

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import CaseEvidence, UseGrant
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.sync import applier, serializer
from caseorg_core.sync.identity import uuid_for

from .mention_models import MentionDecision, MentionRow
from .test_mention_jobs import NOTES, finish, people, scan  # noqa: F401
from .test_mention_sync import _damage, _export, _row, _scanned, decide, review  # noqa: F401


def _alarm(user, change):
    summary = applier.apply_batch([change], default_user=user)
    # Refused rows are skipped; rows whose person, case or anchor has not arrived yet are held until it does.
    assert summary["skipped"] + summary.get("held", 0) == 1 and not summary["errors"] and not summary["applied"], summary
    return summary["integrity_alarms"][0]["fields"] if summary["integrity_alarms"] else None


def _anchors(user, changes):
    for anchor in ("name_anchor", "date_anchor"):
        assert applier.apply_batch([changes[anchor]], default_user=user)["applied"] == 1


def test_forged_date_readings_are_found_again_by_the_same_engine(user, review):
    _, _, changes = review
    _anchors(user, changes)
    date = changes["date"]
    assert date["fields"]["provenance"]["readings"] == ["2025-03-04", "2025-04-03"]
    forged = _damage(_damage(date, "reading", "2025-12-25"), "p:readings", ["2025-12-25"])
    assert _alarm(user, forged) == ["reading"]
    assert _alarm(user, _damage(date, "p:precision", "month")) == ["reading"]
    assert _alarm(user, _damage(date, "p:readings", ["2025-03-04"])) == ["reading"]
    assert _alarm(user, _damage(date, "p:readings", ["2025-04-03", "2025-03-04"])) == ["reading"]
    assert _alarm(user, _damage(date, "p:term", "03/04/2025")) == ["term"]
    # The fingerprint names this copy's engine, so renaming the engine cannot skip the check above.
    assert _alarm(user, _damage(forged, "p:engine", "another-engine-v9")) == ["engine"]
    assert _alarm(user, _damage(date, "p:engine", "another-engine-v9")) == ["engine"]
    assert not MentionDecision.objects.exists()
    assert applier.apply_batch([date], default_user=user)["applied"] == 1


def test_a_name_must_carry_the_term_the_matcher_derives(user, review):
    _, _, changes = review
    _anchors(user, changes)
    name = changes["name"]
    assert name["fields"]["provenance"]["term"] == "alex kim"
    for term in ("alex  kim", "Alex Kim", "kim", ""):
        assert _alarm(user, _damage(name, "p:term", term)) == ["term"], term
    assert _alarm(user, _damage(name, "p:engine", "another-engine-v9")) == ["engine"]
    assert not MentionDecision.objects.exists()
    assert applier.apply_batch([name], default_user=user)["applied"] == 1


def test_every_genuine_review_of_the_notes_is_accepted(user, client, people):
    version = ingest(user, NOTES, "guard notes.md")
    process(version)
    item = _scanned(client, version)
    rows = list(MentionRow.objects.filter(item=item, kind__in=("name", "date")).select_related("block"))
    assert {r.precision for r in rows if r.kind == "date"} == {"day"} and any(not r.written.isascii() for r in rows)
    since = serializer.latest_cursor()
    with transaction.atomic():
        for row in rows:
            if row.kind == "date":
                decide(user, item, row, "date_reading", reading=row.readings[-1])
            else:
                decide(user, item, row, "none_of_them")
        batch = _export(user, since)
        transaction.set_rollback(True)
    assert [c["model"] for c in batch].count("analysis.MentionDecision") == len(rows)
    summary = applier.apply_batch(batch, default_user=user)
    assert not summary["integrity_alarms"] and not summary["errors"], summary
    assert MentionDecision.objects.count() == len(rows)


def test_a_review_waits_in_its_own_case_even_when_another_case_sees_the_source(user, review):
    version, item, changes = review
    assert applier.apply_batch([changes["name_anchor"]], default_user=user)["applied"] == 1
    other = Proceeding.objects.get(code="C2")
    granted = UseGrant.objects.get(acquisition__blob=version.blob, proceeding=item.job.proceeding)
    UseGrant.objects.create(acquisition=granted.acquisition, proceeding=other, status=UseGrant.Status.APPROVED)
    CaseEvidence.objects.get_or_create(proceeding=other, evidence_item=version.evidence_item)
    UseGrant.objects.filter(pk=granted.pk).update(status=UseGrant.Status.REVOKED)
    summary = applier.apply_batch([changes["name"]], default_user=user)
    assert summary["skipped"] == 1 and not summary["integrity_alarms"] and not summary["errors"], summary
    assert not MentionDecision.objects.exists()
    since = serializer.latest_cursor()
    decide(user, item, _row(item, "Jordan Kim"), "not_person")
    assert MentionDecision.objects.filter(proceeding=item.job.proceeding).count() == 1
    assert not [c for c in _export(user, since) if c["model"] == "analysis.MentionDecision"]


def test_unknown_person_proceeding_or_anchor_waits_without_an_alarm(user, review):
    version, _, changes = review
    _anchors(user, changes)
    region = Anchor.objects.create(version=version, kind=Anchor.Kind.REGION, page_start=1,
                                   description="Synthetic region", created_by=user)
    for key, value in (("party", str(uuid4())), ("proceeding", str(uuid4())), ("anchor", str(uuid4())),
                       ("anchor", str(uuid_for(region)))):
        assert _alarm(user, _damage(changes["name"], key, value)) is None, key
    assert not MentionDecision.objects.exists()


def test_a_natural_key_never_adopts_an_earlier_review(user, review):
    _, _, changes = review
    _anchors(user, changes)
    for which in ("name", "date"):
        keyed = deepcopy(changes[which])
        keyed["natural_key"] = {"fingerprint": keyed["fields"]["fingerprint"]}
        assert _alarm(user, keyed) == ["natural_key"]
    assert not MentionDecision.objects.exists()
    assert applier.apply_batch([changes["name"]], default_user=user)["applied"] == 1
    twin = deepcopy(changes["name"])
    twin["uuid"], twin["natural_key"] = str(uuid4()), {"fingerprint": twin["fields"]["fingerprint"]}
    assert _alarm(user, twin) == ["natural_key"]
    assert str(uuid_for(MentionDecision.objects.get())) == changes["name"]["uuid"]
