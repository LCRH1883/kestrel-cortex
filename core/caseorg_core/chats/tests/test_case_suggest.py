"""Case suggestions for chats in the Evidence Inbox: built locally (no AI), filed only through review.assign."""

import pytest
from rest_framework.test import APIClient

from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_core.chats.services import case_suggest
from caseorg_core.documents.models import Acquisition, UseGrant
from caseorg_core.review.models import InboxEntry, ReviewDecision

from . import samples as S
from .test_api import VAN, client, process, source_for, upload, user  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db

URL = "/api/chats/inbox-suggestions"
SMS_OTHER_NAME = S.SMS_EXPORTER.replace("Alex Doe (", "A. Doe (").replace(" Last\n", " Another export\n")
UNRELATED = (
    "[05/01/2024, 21:14:03] Robin Vale: hello\n"
    "[13/01/2024, 08:01:00] Kim Park: Day above twelve settles the order\n"
)


def imported(client, text, name, proceeding="C1", **fields):
    result = upload(client, text, name=name, proceeding=proceeding, timezone=VAN, **fields)
    process(source_for(result["label"]))
    return result["label"]


def suggestion_rows(client) -> dict:
    resp = client.get(URL)
    assert resp.status_code == 200, resp.content
    return {r["label"]: r for r in resp.json()["results"]}


def acquisition_id(label: str) -> int:
    return Acquisition.objects.get(evidence_item__label=label).id


def add_party(code: str, name: str) -> None:
    party = Party.objects.create(name=name, kind=Party.Kind.PERSON)
    ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code=code), party=party,
                                   role=ProceedingParty.Role.WITNESS, side=ProceedingParty.Side.NEUTRAL)


def test_same_phone_number_suggests_the_case_with_that_reason(client):
    in_c1 = imported(client, S.SMS_EXPORTER, "sms.txt")
    label = imported(client, SMS_OTHER_NAME, "sms_inbox.txt", proceeding="")
    rows = suggestion_rows(client)
    assert in_c1 not in rows  # a chat already in a case is not an Inbox chat
    row = rows[label]
    (best,) = row["suggestions"]
    assert best["proceeding"] == "C1" and best["strength"] == "strong" and best["score"] >= 10
    (reason,) = best["reasons"]
    assert reason["basis"] == "phone" and reason["strength"] == "strong" and reason["evidence"] == [in_c1]
    assert "+15550100000" in reason["text"] and in_c1 in reason["text"]
    assert row["produced_by"]["value"] == "owner"  # SMS Exporter marks what the phone owner sent
    assert row["suggested_title"]["basis"] == "export" and "A. Doe" in row["suggested_title"]["title"]
    assert {p["code"] for p in client.get(URL).json()["proceedings"]} >= {"C1", "C2"}


def test_same_name_only_is_a_weak_suggestion(client):
    in_c2 = imported(client, S.KAKAO_EN, "KakaoTalk_Alex.txt", proceeding="C2")
    label = imported(client, S.WHATSAPP_ANDROID_CA, "WhatsApp Chat with Sam Lee.txt", proceeding="",
                     self_name="Sam Lee")
    (best,) = suggestion_rows(client)[label]["suggestions"]
    assert best["proceeding"] == "C2" and best["strength"] == "weak" and best["score"] < 10
    (reason,) = best["reasons"]
    assert reason["basis"] == "name" and reason["strength"] == "weak" and reason["evidence"] == [in_c2]
    assert "Alex Doe" in reason["text"] and "Same name only" in reason["text"]


def test_party_name_as_sender_and_in_the_file_name(client):
    add_party("C2", "alex DOE")
    label = imported(client, S.WHATSAPP_IOS_DMY, "WhatsApp Chat with Alex Doe.txt", proceeding="")
    row = suggestion_rows(client)[label]
    (best,) = row["suggestions"]
    assert best["proceeding"] == "C2" and best["strength"] == "weak"
    assert [r["basis"] for r in best["reasons"]] == ["party_sender", "party_title"]
    assert all(r["strength"] == "weak" and "alex DOE" in r["text"] for r in best["reasons"])
    # No phone owner in this reading: who produced it is unknown, never guessed.
    assert row["produced_by"]["value"] == "unknown"
    assert row["suggested_title"] == {"title": "WhatsApp chat with Alex Doe, Sam Lee", "basis": "senders",
                                      "basis_label": "Made from the app and the other senders"}


def test_the_phone_owner_is_never_matched_by_name(client):
    add_party("C2", "Sam Lee")
    imported(client, S.KAKAO_EN.replace("Alex Doe", "Sam Lee").replace("Sam/Lee 🙂", "Pat Roe"), "kakao.txt",
             proceeding="C2")
    label = imported(client, UNRELATED.replace("Robin Vale", "Sam Lee"), "export.txt", proceeding="",
                     self_name="Sam Lee")
    assert suggestion_rows(client)[label]["suggestions"] == []


def test_unrelated_chat_has_no_suggestion(client):
    imported(client, S.SMS_EXPORTER, "sms.txt")
    label = imported(client, UNRELATED, "export.txt", proceeding="")
    row = suggestion_rows(client)[label]
    assert row["suggestions"] == []
    only = client.get(f"{URL}?acquisition={acquisition_id(label)}").json()
    assert [r["label"] for r in only["results"]] == [label]


def test_filing_goes_through_assign_and_the_chat_shows_in_the_case(client, user):
    imported(client, S.SMS_EXPORTER, "sms.txt")
    label = imported(client, SMS_OTHER_NAME, "sms_inbox.txt", proceeding="")
    acq = acquisition_id(label)
    listed = lambda: [s["label"] for s in client.get("/api/proceedings/C1/chats").json()["sources"]]  # noqa: E731
    assert label not in listed()

    preview = client.post(f"{URL}/{acq}/file?dry_run=1", {"proceeding": "C1"}, format="json")
    assert preview.status_code == 200, preview.content
    assert preview.json()["dry_run"] is True and preview.json()["items"][0]["action"] == "create_grant"
    assert isinstance(preview.json()["items"][0]["warnings"], list)
    assert not UseGrant.objects.filter(acquisition_id=acq).exists() and label not in listed()

    done = client.post(f"{URL}/{acq}/file", {"proceeding": "C1", "title": "Texts with A. Doe"}, format="json")
    assert done.status_code == 200, done.content
    assert done.json()["proceeding"] == "C1" and done.json()["title"] == "Texts with A. Doe"
    grant = UseGrant.objects.get(acquisition_id=acq)
    assert (grant.status, grant.proceeding.code, grant.purpose, grant.audience, grant.reviewed_by) == \
        (UseGrant.Status.APPROVED, "C1", UseGrant.Purpose.LITIGATION, UseGrant.Audience.PRIVATE, user)
    assert ReviewDecision.objects.filter(item__label=label, proceeding__code="C1").count() == 1
    assert InboxEntry.objects.get(acquisition_id=acq).intake_status == InboxEntry.Status.CLASSIFIED
    assert label in listed() and source_for(label).title == "Texts with A. Doe"
    assert label not in [s["label"] for s in client.get("/api/proceedings/C2/chats").json()["sources"]]
    # Filed: no longer an Inbox chat, so neither listed nor fileable here again.
    assert label not in suggestion_rows(client)
    assert client.post(f"{URL}/{acq}/file", {"proceeding": "C2"}, format="json").status_code == 404


def test_filing_is_refused_where_the_user_cannot_file(client):
    label = imported(client, UNRELATED, "export.txt", proceeding="")
    acq = acquisition_id(label)
    assert client.post(f"{URL}/{acq}/file", {"proceeding": "NOPE"}, format="json").status_code == 404
    assert client.post(f"{URL}/{acq}/file", {}, format="json").status_code == 400
    anonymous = APIClient()
    assert anonymous.post(f"{URL}/{acq}/file", {"proceeding": "C1"}, format="json").status_code in (401, 403)
    assert anonymous.get(URL).status_code in (401, 403)
    assert not UseGrant.objects.filter(acquisition_id=acq).exists()


def test_languages_by_script_share(client):
    label = imported(client, S.WHATSAPP_ANDROID_CA, "WhatsApp Chat with Sam Lee.txt", proceeding="",
                     self_name="Sam Lee")
    languages = suggestion_rows(client)[label]["languages"]
    by = {row["script"]: row for row in languages}
    assert by["hangul"]["letters"] == 5 and by["hangul"]["label"].startswith("Korean")  # 오늘 늦어요
    assert languages[0]["script"] == "latin" and abs(sum(r["share"] for r in languages) - 1) < 0.01
    assert case_suggest.script_shares(["오늘 늦어요"]) == [
        {"script": "hangul", "label": "Korean (Hangul letters)", "letters": 5, "share": 1.0}]
    assert case_suggest.script_shares(["12:30 !!"]) == []
