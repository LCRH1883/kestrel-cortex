"""Excerpts for court: create, imported read-only, CSV round trip, marked PDF, exhibits linked to court exhibits."""

import csv
import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.transcripts import samples as S
from caseorg_core.transcripts.models import Transcript
from caseorg_core.transcripts.test_transcripts import client, read, upload, user  # noqa: F401  (fixtures)
from caseorg_legal.binders.models import CourtExhibit

from .models import Excerpt

pytestmark = pytest.mark.django_db


@pytest.fixture
def tr(client):
    t = read(client, upload(client, S.THREE_PAGES))
    proceeding = Proceeding.objects.get(code="C1")
    ClaimIssue.objects.create(proceeding=proceeding, local_id="TZ1", title="Late delivery (test)")
    ClaimIssue.objects.create(proceeding=proceeding, local_id="TZ2", title="Loss (test)")
    return t


def url(t, tail=""):
    return f"/api/proceedings/C1/testimony/{t['id']}/excerpts{tail}"


def add(client, t, rng, **extra):
    return client.post(url(t), {"range": rng, **extra}, format="json")


def test_create_and_edit_ours(client, tr):
    resp = add(client, tr, "45:3–45:5", note="Promise of delivery", issues=["TZ1"])
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert (body["range"], body["side"], body["imported"]) == ("45:3–45:5", "ours", False)
    assert body["cite"] == f"{tr['label']} 45:3–45:5" and body["issues"][0]["local_id"] == "TZ1"
    edit = client.patch(f"/api/proceedings/C1/testimony/excerpts/{body['id']}",
                        {"range": "45:3–45:7", "issues": ["Loss (test)"]}, format="json")
    assert edit.status_code == 200, edit.content
    assert edit.json()["to"] == [45, 7] and [i["local_id"] for i in edit.json()["issues"]] == ["TZ2"]
    assert add(client, tr, "45:3–45:40").status_code == 400
    assert add(client, tr, "45:3", issues=["NOPE"]).status_code == 400


def csv_file(text: str):
    return SimpleUploadedFile("theirs.csv", text.encode(), content_type="text/csv")


def test_csv_round_trip(client, tr):
    add(client, tr, "44:3–44:6", note="Name and job", issues=["TZ1"])
    add(client, tr, "45:9–46:2", note="=Gate log, Exhibit 4", issues=["TZ1", "TZ2"])
    out = client.get(url(tr, ".csv"))
    assert out.status_code == 200 and out["Content-Type"].startswith("text/csv")
    text = out.content.decode()
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["from_page", "from_line", "to_page", "to_line", "memo", "issues"]
    assert rows[1] == ["44", "3", "44", "6", "Name and job", "TZ1"]
    assert rows[2][4] == "'=Gate log, Exhibit 4"  # never a spreadsheet formula
    Excerpt.objects.all().delete()
    resp = client.post(url(tr, "/import"), {"file": csv_file(text)}, format="multipart")
    assert resp.status_code == 201 and resp.json() == {"imported": 2, "problems": []}
    again = client.get(url(tr, ".csv")).content.decode()
    assert again == text
    listed = client.get(url(tr)).json()
    assert all(e["imported"] and e["side"] == "theirs" for e in listed)
    assert listed[1]["note"] == "=Gate log, Exhibit 4"


def test_import_lists_bad_rows(client, tr):
    text = ("from_page,from_line,to_page,to_line,memo,issues\n"
            "45,1,45,2,ok,TZ1\n45,x,45,2,bad,\n99,1,99,2,missing,\n45,3,45,4,unknown claim,ZZ9\n")
    body = client.post(url(tr, "/import"), {"file": csv_file(text)}, format="multipart").json()
    assert body["imported"] == 2
    assert [p["row"] for p in body["problems"]] == [3, 4, 5]
    bad = client.post(url(tr, "/import"), {"file": csv_file("a,b\n1,2\n")}, format="multipart")
    assert bad.status_code == 400 and "from_page" in bad.json()["detail"]


def test_imported_excerpts_are_read_only(client, tr):
    text = "from_page,from_line,to_page,to_line,memo,issues\n45,7,45,9,theirs,\n"
    client.post(url(tr, "/import"), {"file": csv_file(text)}, format="multipart")
    excerpt = Excerpt.objects.get()
    assert excerpt.imported
    resp = client.patch(f"/api/proceedings/C1/testimony/excerpts/{excerpt.id}", {"note": "changed"}, format="json")
    assert resp.status_code == 409
    excerpt.refresh_from_db()
    assert excerpt.note == "theirs"
    assert client.delete(f"/api/proceedings/C1/testimony/excerpts/{excerpt.id}").status_code == 204


def test_marked_pdf_builds(client, tr):
    add(client, tr, "45:3–45:5", issues=["TZ1"])
    client.post(url(tr, "/import"), {"file": csv_file("from_page,from_line,to_page,to_line,memo,issues\n"
                                                      "45,4,46,1,theirs,TZ2\n")}, format="multipart")
    resp = client.get(f"/api/proceedings/C1/testimony/{tr['id']}/marked.pdf")
    assert resp.status_code == 200 and resp["Content-Type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF")
    only = client.get(f"/api/proceedings/C1/testimony/{tr['id']}/marked.pdf", {"only": "marked"})
    assert only.content.count(b"/Type /Page\n") < resp.content.count(b"/Type /Page\n") or len(only.content) < len(
        resp.content)


def test_exhibits_link_through_court_exhibits(client, tr):
    t = Transcript.objects.get(id=tr["id"])
    proceeding = Proceeding.objects.get(code="C1")
    CourtExhibit.objects.create(proceeding=proceeding, designation="Exhibit 4", evidence_item=t.evidence_item,
                                status=CourtExhibit.Status.MARKED)
    rows = {r["name"]: r for r in client.get(f"/api/proceedings/C1/testimony/{tr['id']}/exhibits").json()}
    assert rows["Exhibit 4"]["evidence"]["label"] == t.evidence_item.label and rows["Exhibit 4"]["count"] == 1
    assert rows["Exhibit 2"]["evidence"] is None


def test_other_case_cannot_reach_excerpts(client, tr):
    assert client.get(f"/api/proceedings/C2/testimony/{tr['id']}/excerpts").status_code == 404


@pytest.mark.parametrize("encoding", ["utf-16", "utf-8-sig", "cp949"])
def test_excerpt_import_tracks_csv_records_and_korean_text(client, tr, encoding):
    text = ('from_page,from_line,to_page,to_line,memo,issues\r'
            '45,1,45,2,"계약\r내용",TZ1\r\r45,1_0,45,12,wrong,\r45,4,45,7,ok,TZ2,extra\r')
    file = SimpleUploadedFile("other.csv", text.encode(encoding), content_type="text/csv")
    resp = client.post(url(tr, "/import"), {"file": file}, format="multipart")
    assert resp.status_code == 201, resp.content
    assert resp.json()["imported"] == 1
    assert [p["row"] for p in resp.json()["problems"]] == [4, 5]
    item = Excerpt.objects.get()
    assert item.note.replace("\r", "\n") == "계약\n내용" and item.issues.get().claim.local_id == "TZ1"
    again = client.get(url(tr, ".csv")).content.decode()
    assert len(list(csv.reader(io.StringIO(again, newline="")))) == 2


@pytest.mark.parametrize("text", [
    "from_page,from_line,to_page,to_line,From_Line\n45,1,45,5,4",
    'from_page,from_line,to_page,to_line,memo\n45,1,45,5,ok\n45,2,45,5,"incomplete',
    "from_page,from_line,to_page,to_line,memo\n45,1,45,5,ab\x00cd",
])
def test_invalid_excerpt_files_are_rejected_as_a_whole(client, tr, text):
    response = client.post(url(tr, "/import"), {"file": csv_file(text)}, format="multipart")
    assert response.status_code == 400 and response.json()["detail"]
    assert not Excerpt.objects.exists()


def test_ambiguous_title_keeps_the_excerpt_without_a_guessed_link(client, tr):
    ClaimIssue.objects.create(proceeding=Proceeding.objects.get(code="C1"), local_id="TZ3", title="Loss (test)")
    text = "from_page,from_line,to_page,to_line,memo,issues\n45,1,45,3,＝1,Loss (test)\n"
    body = client.post(url(tr, "/import"), {"file": csv_file(text)}, format="multipart").json()
    assert body["imported"] == 1 and body["problems"][0]["row"] == 2
    assert not Excerpt.objects.get().issues.exists()
    assert "'＝1" in client.get(url(tr, ".csv")).content.decode()


def test_csv_supports_comma_separated_ids_and_a_quoted_title_with_commas(client, tr):
    ClaimIssue.objects.create(proceeding=Proceeding.objects.get(code="C1"), local_id="TZ3", title="Fees, early")
    text = ('from_page,from_line,to_page,to_line,memo,issues\n45,1,45,3,first,"Fees, early"\n'
            '45,4,45,6,second,"TZ1,TZ2"\n45,7,45,8,third,TZ2 wrong title\n')
    body = client.post(url(tr, "/import"), {"file": csv_file(text)}, format="multipart").json()
    assert body["imported"] == 3 and [p["row"] for p in body["problems"]] == [4]
    assert Excerpt.objects.get(note="first").issues.get().claim.local_id == "TZ3"
    assert Excerpt.objects.get(note="second").issues.count() == 2
    assert not Excerpt.objects.get(note="third").issues.exists()
