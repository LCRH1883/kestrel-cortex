"""Planted-term leak tests for the shared production folder (synthetic data only).

Private words are planted everywhere the app keeps them (notes, tags, private reasons, other-case labels, titles,
file names); the folder must not contain any of them. Then each kind is forced into a generated file, and the
build must refuse.
"""

import hashlib
import io
import zipfile

import pdfplumber
import pytest
from django.utils import timezone

from caseorg_core.audit.models import AuditEvent
from caseorg_core.citations.models import Anchor, SourceComment
from caseorg_core.documents.models import (Acquisition, CaseEvidence, DocumentVersion, EvidenceFlag, EvidenceItem,
                                           UseGrant)
from caseorg_core.review.models import ItemTag, PrivilegeAssessment, Restriction, ReviewDecision, Tag
from caseorg_legal.binders.models import CaseAlias

from . import export, leaks, services

pytestmark = pytest.mark.django_db

PLANTED = {
    "flag note": "PLANTED-FLAG-NOTE quick brown fox",
    "comment": "PLANTED-COMMENT jumps over",
    "tag": "PLANTED-TAG",
    "rationale": "PLANTED-RATIONALE the lazy dog",
    "decision": "PLANTED-DECISION reason",
    "restriction": "PLANTED-RESTRICTION basis",
    "grant": "PLANTED-GRANT basis",
    "alias note": "PLANTED-ALIAS-NOTE",
    "other alias": "OTHERCASE-D017",
    "own alias": "OWNCASE-T3",
}


def _plant(world):
    item, v = world.item(title="PLANTED-TITLE of the letter")
    v.original_name = "PLANTED-FILENAME.pdf"
    v.save(update_fields=["original_name"])
    EvidenceFlag.objects.create(proceeding=world.case, evidence_item=item, importance="critical",
                                note=PLANTED["flag note"])
    anchor = Anchor.objects.create(version=v, kind=Anchor.Kind.PAGES, page_start=1, page_end=1,
                                   created_by=world.user)
    SourceComment.objects.create(proceeding=world.case, anchor=anchor, body=PLANTED["comment"],
                                 created_by=world.user)
    ItemTag.objects.create(item=item, tag=Tag.objects.create(name=PLANTED["tag"]), added_by=world.user)
    PrivilegeAssessment.objects.create(item=item, proceeding=world.case, reviewer=world.user,
                                       reviewed_at=timezone.now(),
                                       state=PrivilegeAssessment.State.REVIEWED_NO_PRIVILEGE,
                                       private_rationale=PLANTED["rationale"])
    ReviewDecision.objects.create(item=item, proceeding=world.case, rationale=PLANTED["decision"],
                                  reviewer=world.user, reviewed_at=timezone.now())
    Restriction.objects.create(item=item, category=Restriction.Category.PRIVATE, basis=PLANTED["restriction"],
                               active=False, created_by=world.user)
    UseGrant.objects.filter(acquisition__evidence_item=item).update(basis=PLANTED["grant"])
    CaseEvidence.objects.create(proceeding=world.other, evidence_item=item)
    CaseAlias.objects.create(proceeding=world.other, evidence_item=item, label=PLANTED["other alias"])
    CaseAlias.objects.create(proceeding=world.case, evidence_item=item, label=PLANTED["own alias"],
                             notes=PLANTED["alias note"])
    # A privileged item of the same case: its label and file must never appear either.
    held, hv = world.item()
    PrivilegeAssessment.objects.create(item=held, proceeding=world.case, state=PrivilegeAssessment.State.ASSERTED,
                                       reviewer=world.user, reviewed_at=timezone.now())
    return item, v, held, hv


def _freeze(world, *versions):
    production = services.create_production(world.case, title="Disclosure", recipient="Defendant's counsel",
                                            user=world.user)
    edition = production.editions.get()
    for v in versions:
        services.add_entry(edition, v)
    return services.freeze(edition, world.user)


def _generated_text(content: bytes) -> str:
    """Listing plus every generated file (documents are evidence content and checked by fingerprint)."""
    out = []
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        out.append("\n".join(zf.namelist()))
        for name in zf.namelist():
            if name.startswith("documents/"):
                continue
            data = zf.read(name)
            if name.endswith(".pdf"):
                with pdfplumber.open(io.BytesIO(data)) as pdf:
                    out.append("\n".join(p.extract_text() or "" for p in pdf.pages))
            out.append(data.decode("utf-8", errors="replace"))
    return "\n".join(out)


def test_planted_private_words_never_reach_the_folder(world):
    item, v, held, hv = _plant(world)
    edition = _freeze(world, v)
    result = export.build_folder(edition, world.user)
    text = _generated_text(result.content)
    for word in [*PLANTED.values(), "PLANTED-TITLE", "PLANTED-FILENAME", item.label, held.label,
                 world.other.code, hv.blob.sha256, v.blob.sha256]:
        assert word not in text, word
    with zipfile.ZipFile(io.BytesIO(result.content)) as zf:
        for name in zf.namelist():
            assert hv.blob.sha256 != hashlib.sha256(zf.read(name)).hexdigest()
    # Every planted word is one the checker looks for.
    terms = leaks.collect_terms(world.case, {item.id})
    for key in PLANTED:
        assert PLANTED[key] in terms, key
    assert {item.label, held.label, world.other.code} <= set(terms)
    assert hv.blob.sha256 in leaks.blocked_hashes(world.user, world.case)


@pytest.mark.parametrize("planted,kind", [
    ("label", leaks.EVIDENCE_LABEL),
    ("held label", leaks.EVIDENCE_LABEL),
    ("flag note", leaks.NOTE),
    ("tag", leaks.TAG),
    ("rationale", leaks.PRIVATE_REASON),
    ("other alias", leaks.OTHER_CASE),
    ("blocked hash", leaks.BLOCKED_FILE),
])
@pytest.mark.parametrize("where", ["csv", "pdf", "listing"])
def test_a_forced_leak_refuses_the_whole_folder(world, monkeypatch, planted, kind, where):
    item, v, held, hv = _plant(world)
    edition = _freeze(world, v)
    word = {"label": item.label, "held label": held.label, "blocked hash": hv.blob.sha256}.get(planted) or \
        PLANTED[planted]
    if where == "csv":
        real = export._csv
        monkeypatch.setattr(export, "_csv", lambda cols, rows, **kw: real(cols, rows + [[word]], **kw))
    elif where == "pdf":
        real_pdf = export._table_pdf
        monkeypatch.setattr(export, "_table_pdf",
                            lambda **kw: real_pdf(**{**kw, "lines": kw["lines"] + [word]}))
    else:
        monkeypatch.setattr(export, "_slug", lambda text: f"{text}-{word}" if text.startswith("P-") else text)
    with pytest.raises(export.LeakFound) as exc:
        export.build_folder(edition, world.user)
    assert any(f["kind"] == kind for f in exc.value.findings), exc.value.findings
    assert "was not made" in str(exc.value)
    assert not AuditEvent.objects.filter(action=export.AUDIT_FOLDER_EXPORTED).exists()


def test_a_produced_file_identical_to_a_privileged_one_is_refused(world):
    _, va = world.item()
    edition = _freeze(world, va)
    twin = EvidenceItem.objects.create(label="EV-7777", title="Same bytes", created_by=world.user, is_synthetic=True)
    CaseEvidence.objects.create(proceeding=world.case, evidence_item=twin)
    acq = Acquisition.objects.create(evidence_item=twin, blob=va.blob, original_filename="twin.pdf",
                                     method=Acquisition.Method.OWN_RECORDS, request_id="req-twin",
                                     created_by=world.user)
    UseGrant.objects.create(acquisition=acq, proceeding=world.case, audience=UseGrant.Audience.SHAREABLE,
                            status=UseGrant.Status.APPROVED, reviewed_by=world.user, reviewed_at=timezone.now())
    DocumentVersion.objects.create(evidence_item=twin, number=1, blob=va.blob, original_name="twin.pdf",
                                   kind=DocumentVersion.Kind.PDF, created_by=world.user)
    PrivilegeAssessment.objects.create(item=twin, proceeding=world.case, state=PrivilegeAssessment.State.ASSERTED,
                                       reviewer=world.user, reviewed_at=timezone.now())
    with pytest.raises(export.LeakFound) as exc:
        export.build_folder(edition, world.user)
    assert [f["kind"] for f in exc.value.findings] == [leaks.BLOCKED_FILE]
    assert exc.value.findings[0]["file"] == "documents/P-0001.pdf"


def test_an_unexpected_file_is_refused(world, monkeypatch):
    _, v = world.item()
    edition = _freeze(world, v)
    real = export._zip
    monkeypatch.setattr(export, "_zip", lambda files, *a: real({**files, "search.sqlite": b"index"}, *a))
    with pytest.raises(export.LeakFound) as exc:
        export.build_folder(edition, world.user)
    assert [f["kind"] for f in exc.value.findings] == ["unexpected file"]


def test_an_ordinary_word_that_is_also_a_tag_is_not_a_leak(world):
    item, v = world.item()
    ItemTag.objects.create(item=item, tag=Tag.objects.create(name="Production"), added_by=world.user)
    ItemTag.objects.create(item=item, tag=Tag.objects.create(name="Disclosure"), added_by=world.user)
    edition = _freeze(world, v)
    assert export.build_folder(edition, world.user).content


def test_the_api_reports_a_leak_as_409_with_findings(world, client, monkeypatch):
    item, v = world.item()
    edition = _freeze(world, v)
    real = export._csv
    monkeypatch.setattr(export, "_csv", lambda cols, rows, **kw: real(cols, rows + [[item.label]], **kw))
    res = client.post(f"/api/proceedings/{world.case.code}/production-editions/{edition.id}/export/folder")
    assert res.status_code == 409
    body = res.json()
    assert body["findings"][0] == {"file": "index.csv", "kind": leaks.EVIDENCE_LABEL,
                                   "message": f"index.csv would contain private information (evidence label: {item.label})."}
