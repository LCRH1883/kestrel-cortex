import io
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import SourceMessageOccurrence
from caseorg_core.documents.models import Acquisition, FamilyLink, UseGrant


def test_maildir_snapshot_inbox_retry_and_assignment(client):
    message = fixtures.with_attachment("Maildir case", "<mdir@example.invalid>", b"Attachment", "file.txt")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        z.writestr("Mailbox/cur/a:2,S", message)
        z.writestr("Mailbox/.Sent/new/b", message)
        z.writestr("Mailbox/tmp/pending", message)
        z.writestr("../new/unsafe", message)
        z.writestr("Mailbox/new/bad", b"missing headers")
    snapshot = stream.getvalue()

    def upload(key, custodian):
        result = client.post("/api/imports/mail-files", {
            "files": SimpleUploadedFile("Mailbox.maildir.zip", snapshot),
            "request_ids": [key], "received_from": custodian, "custodian": custodian,
        }, format="multipart")
        assert result.status_code == 200, result.content
        return result.json()["results"][0]

    first = upload("maildir-0001", "First custodian")
    report = first["maildir"]
    assert len(report["imported"]) == len(report["skipped"]) == 2
    assert [r["path"] for r in report["failed"]] == ["Mailbox/new/bad"]
    root = Acquisition.objects.get(request_id="maildir-0001")
    assert root.blob.path.read_bytes() == snapshot
    versions = list(SourceMessageOccurrence.objects.filter(archive_acquisition=root).select_related("acquisition__blob"))
    assert {v.archive_locator for v in versions} == {"Mailbox/cur/a:2,S", "Mailbox/.Sent/new/b"}
    assert all(v.acquisition.blob.path.read_bytes() == message and v.native for v in versions)
    assert not UseGrant.objects.filter(acquisition__in=[v.acquisition for v in versions]).exists()
    count = Acquisition.objects.count()
    assert upload("maildir-0001", "First custodian")["maildir"] == report
    assert Acquisition.objects.count() == count
    upload("maildir-0002", "Second custodian")
    assert SourceMessageOccurrence.objects.filter(archive_acquisition__request_id="maildir-0002",
                                                  acquisition__received_from="Second custodian").count() == 2

    selected = versions[0].acquisition
    assigned = client.post("/api/inbox/bulk", {"ids": [selected.pk], "action": "assign", "proceedings": ["C1"]},
                           format="json")
    assert assigned.status_code == 200, assigned.content
    item = selected.evidence_item
    assert client.get(f"/api/proceedings/C1/evidence/{item.label}").status_code == 200
    part = FamilyLink.objects.get(parent_version__evidence_item=item, role="attachment")
    assert part.child_acquisition.grants.filter(proceeding__code="C1", status="approved").exists()


def test_interrupted_maildir_resumes_same_receipt(user, monkeypatch):
    import pytest
    from caseorg_core.correspondence.services import maildir
    from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file

    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for member in ("new/one", "new/two"):
            z.writestr(member, b"From: example@example.invalid\nSubject: Resume\n\nOriginal\n")
    args = dict(user=user, options=MailOptions(), filename="test.maildir.zip", request_id="maildir-resume-01")
    original_store = maildir._store

    class Interrupted(Exception):
        pass

    def interrupt(user, acquisition, version, options, info, data, outcome):
        if info.filename == "new/two":
            raise Interrupted
        return original_store(user, acquisition, version, options, info, data, outcome)

    with monkeypatch.context() as m:
        m.setattr(maildir, "_store", interrupt)
        with pytest.raises(Interrupted):
            import_mail_file(stream=io.BytesIO(stream.getvalue()), **args)
    occurrences = SourceMessageOccurrence.objects.filter(archive_acquisition__request_id=args["request_id"])
    first_id = occurrences.get().acquisition_id
    out = import_mail_file(stream=io.BytesIO(stream.getvalue()), **args)
    assert out.replayed and len(out.maildir["imported"]) == 2
    assert occurrences.count() == 2 and occurrences.get(archive_locator="new/one").acquisition_id == first_id
