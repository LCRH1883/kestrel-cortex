"""ZIP upload (CF3): mixed files with folders, a ZIP inside, duplicates counted once, unsafe paths refused."""

import io
import zipfile

import pytest

from caseorg_core.documents import fixtures
from caseorg_core.documents.models import EvidenceDetails, EvidenceItem
from caseorg_core.documents.tests import client, upload  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db(transaction=True)


def _zip(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return out.getvalue()


def test_nested_zip_imports_each_file_with_its_folder(client, isolated_vault):  # noqa: F811
    letter = fixtures.text_pdf([["Synthetic letter in a bundle"]])
    note = b"# Synthetic note\n\nA short note.\n"
    inner = _zip({"Photos/receipt.pdf": fixtures.text_pdf([["Synthetic receipt"]])})
    archive = _zip({
        "Bundle/Letters/letter.pdf": letter,
        "Bundle/Letters/copy-of-letter.pdf": letter,  # identical bytes: counted once
        "Bundle/notes.md": note,
        "Bundle/more.zip": inner,
        "__MACOSX/Bundle/._letter.pdf": b"junk",
        "Bundle/.DS_Store": b"junk",
        "Bundle/run.exe": b"MZ synthetic",
        "Bundle/Empty/": b"",
    })
    res = upload(client, archive, name="Disclosure.zip")
    assert res.status_code == 201, res.content
    body = res.json()["archive"]
    imported = {row["path"]: row for row in body["imported"]}
    assert set(imported) == {
        "Disclosure.zip/Bundle/Letters/letter.pdf", "Disclosure.zip/Bundle/notes.md",
        "Disclosure.zip/Bundle/more.zip/Photos/receipt.pdf",
    }
    assert body["duplicates"] == [{"path": "Disclosure.zip/Bundle/Letters/copy-of-letter.pdf",
                                   "labels": [imported["Disclosure.zip/Bundle/Letters/letter.pdf"]["label"]]}]
    assert [row["path"] for row in body["skipped"]] == ["Disclosure.zip/Bundle/run.exe"]
    assert EvidenceItem.objects.count() == 3
    folders = dict(EvidenceDetails.objects.values_list("evidence_item__label", "source_folder"))
    assert folders[imported["Disclosure.zip/Bundle/more.zip/Photos/receipt.pdf"]["label"]] == \
        "Disclosure.zip/Bundle/more.zip/Photos"
    rows = client.get("/api/proceedings/C1/evidence").json()
    assert {r["details"]["source_folder"] for r in rows} == {
        "Disclosure.zip/Bundle/Letters", "Disclosure.zip/Bundle", "Disclosure.zip/Bundle/more.zip/Photos",
    }


def test_files_already_in_the_case_are_not_added_again(client, isolated_vault):  # noqa: F811
    letter = fixtures.text_pdf([["Synthetic letter held already"]])
    first = upload(client, letter, name="letter.pdf").json()["label"]
    res = upload(client, _zip({"letter.pdf": letter}), name="again.zip")
    body = res.json()["archive"]
    assert body["imported"] == [] and body["duplicates"][0]["labels"] == [first]
    assert EvidenceItem.objects.count() == 1


def test_retrying_the_same_upload_imports_nothing_twice(client, isolated_vault):  # noqa: F811
    archive = _zip({"a.pdf": fixtures.text_pdf([["Synthetic A"]]), "b.md": b"# B\n"})
    assert upload(client, archive, name="x.zip", request_id="retry-zip-0001").status_code == 201
    again = upload(client, archive, name="x.zip", request_id="retry-zip-0001")
    assert again.status_code == 200, again.content
    assert all(row["replayed"] for row in again.json()["archive"]["imported"])
    assert EvidenceItem.objects.count() == 2


@pytest.mark.parametrize("name", ["../escape.pdf", "Bundle/../../escape.pdf", "/abs/escape.pdf",
                                  "C:/Windows/escape.pdf", "..\\escape.pdf"])
def test_zip_slip_refuses_the_whole_archive(client, isolated_vault, name):  # noqa: F811
    archive = _zip({"fine.pdf": fixtures.text_pdf([["Synthetic fine"]]), name: b"%PDF-1.4 synthetic"})
    res = upload(client, archive, name="bad.zip")
    assert res.status_code == 400
    assert "unsafe file path" in res.json()["detail"]
    assert EvidenceItem.objects.count() == 0


def test_too_many_files_is_refused(client, isolated_vault, monkeypatch):  # noqa: F811
    from caseorg_core.documents import archives

    monkeypatch.setattr(archives, "MAX_MEMBERS", 2)
    archive = _zip({f"{n}.md": f"# {n}\n".encode() for n in range(3)})
    res = upload(client, archive, name="many.zip")
    assert res.status_code == 400 and "more than 2 files" in res.json()["detail"]
    assert EvidenceItem.objects.count() == 0


def test_a_file_named_zip_that_is_not_one(client, isolated_vault):  # noqa: F811
    res = upload(client, b"not a zip at all", name="fake.zip")
    assert res.status_code == 400
