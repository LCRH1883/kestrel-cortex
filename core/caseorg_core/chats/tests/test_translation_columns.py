"""Translation columns in the side-by-side timeline and importing an earlier translation file (C5, plan §8).
Every file here is synthetic: the ``_trans.html`` is the Teams sample transcript with its wording changed."""

import hashlib

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from caseorg_core.chats.models import (ChatMessage, ChatSource, ChatTranslation, TranslationJob, TranslationLayer,
                                       TranslationReview)
from caseorg_core.documents import scope
from caseorg_core.documents.models import Blob, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.cases.models import Proceeding

from . import samples as S
from .test_api import chat_base, client, source_for, user  # noqa: F401  (fixtures)
from .test_timeline import CHAT_A, CHAT_B, _chat, tl

pytestmark = pytest.mark.django_db

# The sample transcript as a translation: same Teams message ids, other words. One more message that is not in the
# chat, and the third message without any text.
TRANS = (S.TEAMS_TRANSCRIPT.replace("Budget is approved", "Le budget est approuvé")
         .replace("Thanks &amp; noted", "Merci, c'est noté")
         .replace('<p class="message__content-paragraph">edited later</p>', "")
         .replace("</div>\n</body>", S._teams_message(
             "responder", "133725000000000009_1728899000000_1728899000000_ff99", S.ALEX, "10/14/2024", "9:00 AM",
             ["Message d'un autre fil"], {"CreatedDateTime": "2024-10-14T09:00:00Z", "SkypeItemId": "1728899000000"})
             + "</div>\n</body>"))
NAME = "Chat with Alex Doe_trans.html"


@pytest.fixture
def two(client):
    return _chat(client, CHAT_A, "WhatsApp Chat with Ana Park.txt"), _chat(client, CHAT_B, "WhatsApp Chat - Cy.txt")


@pytest.fixture
def teams(client):
    return _chat(client, S.TEAMS_TRANSCRIPT, "Chat with Alex Doe.html")


def layer(client, label, code="C1", **body):
    resp = client.post(f"{chat_base(label, code)}/translations", {"target_language": "en", "method": "manual", **body},
                       format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()["id"]


def typed(client, label, layer_id, seq, text, code="C1"):
    resp = client.post(f"{chat_base(label, code)}/translations/{layer_id}/text", {"seq": seq, "text": text},
                       format="json")
    assert resp.status_code == 200, resp.content


def bring(client, label, text=TRANS, name=NAME, code="C1", **fields):
    data = {"file": SimpleUploadedFile(name, text.encode(), content_type="text/html"), "target_language": "fr",
            **fields}
    return client.post(f"{chat_base(label, code)}/translations/import", data, format="multipart")


def by_id(resp):
    assert resp.status_code == 200, resp.content
    return {m["id"]: m for m in resp.json()["messages"]}


# ------------------------------------------------------------------ timeline columns


def test_timeline_rows_carry_the_chosen_layer_of_each_column(client, two):
    a, b = two
    la, lb, spare = layer(client, a), layer(client, b, target_language="ko"), layer(client, b, target_language="de")
    typed(client, a, la, 1, "Plan for the morning")
    typed(client, a, la, 2, "First try")
    typed(client, a, la, 2, "Budget draft is attached")  # replaced: edited
    typed(client, b, lb, 3, "늦은 메모")
    typed(client, b, spare, 1, "Budget genehmigt")

    resp = tl(client, [a, b], layers=f"{la},{lb}")
    rows = by_id(resp)
    assert rows["0:1"]["body"] == "Morning plan"  # the original is always there
    assert rows["0:1"]["translation"] == {
        "id": rows["0:1"]["translation"]["id"], "layer": la, "target_language": "en", "text": "Plan for the morning",
        "status": "approved", "status_label": "Approved", "method_label": "Typed by hand", "note": ""}
    assert (rows["0:2"]["translation"]["text"], rows["0:2"]["translation"]["status"]) == ("Budget draft is attached",
                                                                                         "edited")
    assert rows["0:3"]["translation"] is None and rows["1:1"]["translation"] is None  # not the layer chosen
    assert rows["1:3"]["translation"]["text"] == "늦은 메모" and rows["1:3"]["translation"]["layer"] == lb
    cols = resp.json()["columns"]
    assert [c["translation"]["id"] for c in cols] == [la, lb]
    assert cols[0]["translation"]["method_label"] == "Typed by hand" and cols[0]["translation"]["imported_from"] is None
    assert [[x["id"] for x in c["translation_layers"]] for c in cols] == [[la], [spare, lb]]

    # One column only; and without ``layers`` nothing is translated but the choices are still offered.
    only = by_id(tl(client, [a, b], layers=f",{spare}"))
    assert only["0:1"]["translation"] is None and only["1:1"]["translation"]["text"] == "Budget genehmigt"
    plain = tl(client, [a, b])
    assert all(m["translation"] is None for m in plain.json()["messages"])
    assert [c["translation"] for c in plain.json()["columns"]] == [None, None]
    assert [len(c["translation_layers"]) for c in plain.json()["columns"]] == [1, 2]
    # The same pages and order with or without translations.
    assert list(by_id(tl(client, [a, b], layers=f"{la},{lb}", limit=3))) == list(by_id(tl(client, [a, b], limit=3)))


def test_timeline_shows_nothing_of_a_layer_that_is_not_this_columns(client, two):
    from caseorg_core.documents import numbering

    a, b = two
    c2 = Proceeding.objects.get(code="C2")
    for _ in range(2):
        numbering.next_label("", proceeding=c2)
    hidden = _chat(client, CHAT_A.replace("Morning", "Evening"), "WhatsApp Chat - Other.txt", proceeding="C2")
    lh = layer(client, hidden, code="C2")
    typed(client, hidden, lh, 1, "SECRET evening plan", code="C2")
    lb = layer(client, b)
    typed(client, b, lb, 1, "B only")

    # A layer of a chat C1 can't see, and the layer of the other column: the column has no translation.
    for wrong in (lh, lb, 999_999):
        resp = tl(client, [a, b], layers=str(wrong))
        assert all(m["translation"] is None for m in by_id(resp).values())
        assert resp.json()["columns"][0]["translation"] is None
        assert b"SECRET" not in resp.content
        assert lh not in [x["id"] for c in resp.json()["columns"] for x in c["translation_layers"]]
    # The chat itself still can't be put in a C1 timeline, with or without its layer.
    assert tl(client, [a, hidden], layers=f",{lh}").status_code == 404
    # In its own proceeding the layer shows.
    assert by_id(tl(client, [hidden], code="C2", layers=str(lh)))["0:1"]["translation"]["text"] == "SECRET evening plan"

    # A copy of the same chat sent to C2: a layer made in C2 is C2's work and is not shown in C1.
    from .test_api import process

    sent = client.post(
        "/api/proceedings/C1/send-evidence",
        {"case": "C2", "labels": [a]},
        format="json",
    )
    assert sent.status_code == 200, sent.content
    a_c2 = sent.json()["sent"][0]["to_label"]
    process(source_for(a_c2, proceeding="C2"))
    l2 = layer(client, a_c2, code="C2")
    typed(client, a_c2, l2, 1, "C2 wording", code="C2")
    assert by_id(tl(client, [a_c2], code="C2", layers=str(l2)))["0:1"]["translation"]["text"] == "C2 wording"
    here = tl(client, [a], layers=str(l2))
    assert by_id(here)["0:1"]["translation"] is None and here.json()["columns"][0]["translation_layers"] == []


def test_timeline_layers_must_be_numbers_and_no_more_than_the_columns(client, two):
    a, b = two
    assert tl(client, [a, b], layers="x").status_code == 400
    assert tl(client, [a, b], layers="1,2,3").status_code == 400
    assert tl(client, [a, b], layers=",").status_code == 200


def test_rejected_translation_keeps_its_status_in_the_timeline(client, two):
    a, _ = two
    la = layer(client, a)
    typed(client, a, la, 1, "Wrong")
    assert client.post(f"{chat_base(a)}/translations/{la}/decide", {"status": "rejected", "from_seq": 1, "to_seq": 1},
                       format="json").status_code == 200
    got = by_id(tl(client, [a], layers=str(la)))["0:1"]["translation"]
    assert (got["status"], got["status_label"]) == ("rejected", "Rejected")


# ------------------------------------------------------------------ importing an earlier translation file


def test_import_matches_by_teams_message_id_and_lists_the_rest(client, teams):
    before = list(ChatMessage.objects.filter(run=source_for(teams).current_run).order_by("seq")
                  .values_list("seq", "body_text", "raw_sha256", "external_id"))
    items = EvidenceItem.objects.count()
    resp = bring(client, teams)
    assert resp.status_code == 201, resp.content
    out = resp.json()
    assert (out["matched"], out["in_file"], out["unmatched_count"]) == (2, 4, 2)
    assert [(u["n"], u["message_id"], u["reason"]) for u in out["unmatched"]] == [
        (3, "1728820000000", "no_text"), (4, "1728899000000", "not_in_chat")]
    assert out["unmatched"][1]["sender"] == "Alex Doe"
    assert "No message of this chat" in out["unmatched"][1]["reason_label"]

    # The file is evidence of this proceeding, stored once, and is not a chat.
    sha = hashlib.sha256(TRANS.encode()).hexdigest()
    assert out["file"]["sha256"] == sha and out["file"]["name"] == NAME and out["file"]["already_stored"] is False
    version = DocumentVersion.objects.get(evidence_item__label=out["file"]["label"], number=out["file"]["version"])
    assert version.blob.sha256 == sha and Blob.objects.filter(sha256=sha).count() == 1
    assert version.kind != DocumentVersion.Kind.CHAT and not ChatSource.objects.filter(version=version).exists()
    assert version.original_name == NAME and EvidenceItem.objects.count() == items + 1
    assert scope.visible_items(Proceeding.objects.get(code="C1")).filter(pk=version.evidence_item_id).exists()
    assert out["file"]["label"] not in [s["label"] for s in client.get("/api/proceedings/C1/chats").json()["sources"]]

    # The layer: manual, labelled as an imported file, and it says which file and version it came from.
    made = out["layer"]
    evidence = f"{out['file']['label']} v{out['file']['version']}"
    assert (made["method"], made["method_label"], made["target_language"]) == ("manual", "Imported file", "fr")
    assert made["counts"] == {"candidate": 0, "approved": 2, "edited": 0, "rejected": 0}
    assert made["imported_from"]["name"] == NAME and made["imported_from"]["evidence"] == evidence
    assert made["imported_from"]["sha256"] == sha and made["imported_from"]["unmatched_count"] == 2
    listed = client.get(f"{chat_base(teams)}/translations").json()["layers"]
    assert [x["imported_from"]["unmatched"] for x in listed] == [out["unmatched"]]

    rows = client.get(f"{chat_base(teams)}/translations/{made['id']}/messages", {"from": 1, "to": 9}).json()
    assert rows["method_label"] == "Imported file"
    assert [(r["seq"], r["text"], r["status"]) for r in rows["translations"]] == [
        (1, "Le budget est approuvé\nsee attached [image: chart.png]", "approved"),
        (2, "Merci, c'est noté", "approved")]
    file = {"name": NAME, "evidence": evidence, "sha256": sha}
    assert all(r["provider"] == f"imported from {NAME}" and r["model"] == evidence and r["source_file"] == file
               for r in rows["translations"])
    stored = ChatTranslation.objects.filter(layer_id=made["id"])
    assert {t.input_sha256 for t in stored} == {sha}
    assert TranslationReview.objects.filter(translation__in=stored, old_status="", status="approved").count() == 2
    job = TranslationJob.objects.get(layer_id=made["id"])
    assert (job.status, job.destination, job.done, job.total, job.model_id) == ("done", "import", 2, 4, evidence)

    # Nothing of the chat changed, and the timeline labels the text as imported.
    assert before == list(ChatMessage.objects.filter(run=source_for(teams).current_run).order_by("seq")
                          .values_list("seq", "body_text", "raw_sha256", "external_id"))
    shown = by_id(tl(client, [teams], layers=str(made["id"])))
    assert shown["0:2"]["body"] == "Thanks & noted"
    assert shown["0:2"]["translation"]["method_label"] == "Imported file"
    assert shown["0:2"]["translation"]["note"] == f"imported from {NAME} ({evidence})"
    assert shown["0:3"]["translation"] is None

    # A translation typed into that layer afterwards is not the file's.
    typed(client, teams, made["id"], 3, "modifié plus tard")
    again = by_id(tl(client, [teams], layers=str(made["id"])))["0:3"]["translation"]
    assert (again["method_label"], again["note"]) == ("Typed by hand", "")

    # The same file again is refused and stores nothing more.
    assert bring(client, teams).status_code == 409
    assert EvidenceItem.objects.count() == items + 1 and TranslationLayer.objects.count() == 1


def test_import_stores_the_bytes_used_for_matching_even_on_a_single_pass_upload(teams, user):  # noqa: F811
    from caseorg_core.chats.services import translation_import

    class Upload:
        def read(self, size):
            return TRANS.encode()[:size]

    source = source_for(teams)
    result = translation_import.import_transcript(
        user=user, proceeding=Proceeding.objects.get(code="C1"), source=source, run_id=source.current_run_id,
        upload=Upload(), filename=NAME, target_language="fr",
    )
    layer = TranslationLayer.objects.get(pk=result["layer"]["id"])
    assert layer.imported_version.blob.sha256 == result["file"]["sha256"] == hashlib.sha256(TRANS.encode()).hexdigest()


def test_rejected_language_never_writes_a_translation_file(client, teams, monkeypatch):
    from caseorg_core.chats.services import translation_import

    def unexpected(**kwargs):
        pytest.fail("Import started before validating the language")

    monkeypatch.setattr(translation_import, "import_file", unexpected)
    response = bring(client, teams, target_language="English or French")
    assert response.status_code == 400
    assert not TranslationLayer.objects.exists()


def test_overlapping_imports_of_the_same_transcript_create_only_one_layer(client, teams, monkeypatch):
    from caseorg_core.chats.services import translation_import

    # Complete a second request during the slow part of the first one, before it stores anything.
    pair = translation_import.pair

    def while_reading(*args):
        monkeypatch.setattr(translation_import, "pair", pair)
        assert bring(client, teams, name="other-name_trans.html").status_code == 201
        return pair(*args)

    original_count = EvidenceItem.objects.count()
    monkeypatch.setattr(translation_import, "pair", while_reading)
    assert bring(client, teams).status_code == 409
    assert EvidenceItem.objects.count() == original_count + 1
    assert TranslationLayer.objects.count() == TranslationJob.objects.count() == 1
    assert ChatTranslation.objects.count() == 2


def test_translation_rechecks_access_after_matching_the_file(client, teams, monkeypatch):
    from caseorg_core.chats.services import translation_import

    pair = translation_import.pair
    item_id = source_for(teams).version.evidence_item_id
    original_count = EvidenceItem.objects.count()

    def during_match(*args):
        matched = pair(*args)
        EvidenceItem.objects.filter(pk=item_id).update(trashed_at=timezone.now())
        return matched

    monkeypatch.setattr(translation_import, "pair", during_match)
    assert bring(client, teams).status_code == 404
    assert EvidenceItem.objects.count() == original_count
    assert not TranslationLayer.objects.exists()


def test_import_can_arrive_to_review(client, teams):
    out = bring(client, teams, status="candidate").json()
    assert out["layer"]["counts"]["candidate"] == 2 and out["layer"]["counts"]["approved"] == 0
    assert bring(client, teams, text=TRANS.replace("Merci", "Grand merci"), status="rejected").status_code == 400


def test_import_never_guesses_a_repeated_message_id(client, teams):
    again = S._TEAMS_2.replace("Thanks &amp; noted", "Autre version")
    twice = TRANS.replace("</div>\n</body>", again + "</div>\n</body>")
    out = bring(client, teams, text=twice)
    assert out.status_code == 201, out.content
    assert out.json()["matched"] == 1
    assert [(u["n"], u["reason"]) for u in out.json()["unmatched"]] == [
        (2, "repeated_in_file"), (3, "no_text"), (4, "not_in_chat"), (5, "repeated_in_file")]


def test_import_is_refused_and_stores_nothing(client, teams, two):
    whatsapp, _ = two
    items, blobs = EvidenceItem.objects.count(), Blob.objects.count()

    def nothing_stored():
        now = (EvidenceItem.objects.count(), Blob.objects.count(), TranslationLayer.objects.count())
        return now == (items, blobs, 0)

    refused = bring(client, whatsapp)  # not a Teams chat
    assert refused.status_code == 400 and "Teams" in refused.json()["detail"] and nothing_stored()
    assert bring(client, teams, code="C2").status_code == 404 and nothing_stored()  # a chat C2 can't see
    assert bring(client, "EV-9999").status_code == 404 and nothing_stored()
    assert bring(client, teams, text="<html><body>hello</body></html>").status_code == 400 and nothing_stored()
    assert bring(client, teams, text=S.TEAMS_TRANSCRIPT).status_code == 400 and nothing_stored()  # the chat itself
    other_ids = TRANS.replace('"1728', '"1999')  # a translation of some other chat
    assert bring(client, teams, text=other_ids).status_code == 400 and nothing_stored()
    assert bring(client, teams, target_language="not a code").status_code == 400
    assert TranslationLayer.objects.count() == 0 and EvidenceItem.objects.count() == items
