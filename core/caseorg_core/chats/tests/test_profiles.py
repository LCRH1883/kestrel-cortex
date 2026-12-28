"""Format profile editor (C1b): built-ins read-only, copies with versions, live preview with checks,
sender names as an overlay, and "what moved" between two readings."""

import pytest

from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_core.chats.models import ChatFormatProfileVersion, ChatParseSettings, ParticipantMapping
from caseorg_core.chats.parsers import profiles as builtin
from caseorg_core.chats.parsers import spec as specs
from caseorg_core.chats.services import profiles as svc
from caseorg_core.extraction.models import ExtractionRun

from . import samples as S
from .test_anchors import note
from .test_api import android, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
PROFILES = "/api/chats/profiles"


def copy_of(client, source="whatsapp-android", label="My WhatsApp"):
    resp = client.post(PROFILES, {"source": source, "label": label}, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


@pytest.mark.parametrize("key", sorted(k for k, p in builtin.BUILT_IN.items() if p["layout"] in specs.LAYOUTS))
def test_built_in_profiles_pass_the_checks_unchanged(key):
    spec = svc.built_in_spec(key)
    cleaned = specs.clean(spec)
    assert set(spec) <= set(cleaned)
    assert all(cleaned[k] == spec[k] for k in spec)


def test_bad_rules_are_named_per_field():
    spec = svc.built_in_spec("whatsapp-android")
    spec.update(start="{date} {rest}", markers=[{"match": "(", "kind": "media"}, {"match": "x", "kind": "bogus"}],
                system=["(?P<who>.+) left"])
    with pytest.raises(specs.SpecError) as err:
        specs.clean(spec)
    assert set(err.value.errors) == {"start", "markers.0", "markers.1", "system.0"}
    assert "{time}" in err.value.errors["start"]
    blocks = svc.built_in_spec("sms-exporter")
    blocks["directions"] = {"Sent to": "outgoing"}
    with pytest.raises(specs.SpecError) as err:
        specs.clean(blocks)
    assert "directions" in err.value.errors


def test_built_ins_are_read_only_and_copies_keep_versions(client, user):
    listed = client.get(PROFILES).json()["profiles"]
    assert all(p["built_in"] for p in listed)
    assert client.patch(f"{PROFILES}/whatsapp-android", {"label": "x"}, format="json").status_code == 403
    made = copy_of(client)
    key = made["key"]
    assert made["derived_from"] == "whatsapp-android" and [v["number"] for v in made["versions"]] == [1]
    spec = made["spec"]
    spec["edited_marker"] = "<edited>"
    resp = client.patch(f"{PROFILES}/{key}", {"spec": spec, "note": "Shorter edited marker"}, format="json")
    assert resp.status_code == 200 and [v["number"] for v in resp.json()["versions"]] == [2, 1]
    # Saving the same rules again adds no version; a bad rule saves nothing.
    assert len(client.patch(f"{PROFILES}/{key}", {"spec": spec}, format="json").json()["versions"]) == 2
    bad = client.patch(f"{PROFILES}/{key}", {"spec": {**spec, "start": "{rest}"}}, format="json")
    assert bad.status_code == 400 and "start" in bad.json()["errors"]
    assert ChatFormatProfileVersion.objects.filter(profile_id=svc.custom_id(key)).count() == 2
    assert key in [p["key"] for p in client.get(PROFILES).json()["profiles"]]
    assert client.get(f"{PROFILES}/custom-999999").status_code == 404


def test_preview_of_rules_being_edited_reports_the_checks(client, android):
    base = chat_base(android["label"])
    spec = svc.built_in_spec("whatsapp-android")
    good = client.post(f"{base}/preview", {"spec": spec, "full": True}, format="json").json()
    r = good["report"]
    assert r["whole_file"] and r["found"] == 8 and r["unrecognised"] == 0 and r["coverage"] == 1
    assert r["first_local"].startswith("2024-10-13T00:06") and r["last_local"].startswith("2024-10-15T09:00")
    assert r["backwards"] == 0 and good["senders"] == {"Alex Doe": 3, "Sam Lee": 3}
    # Rules that miss the time format find nothing and list the lines they could not place.
    spec["start"] = "[{date} {time}] {rest}"
    bad = client.post(f"{base}/preview", {"spec": spec, "full": True}, format="json").json()["report"]
    assert bad["found"] == 0 and bad["unrecognised"] == 10 and bad["coverage"] == 0
    assert bad["unrecognised_lines"][0] == {"no": 1, "text": S.WHATSAPP_ANDROID_CA.split("\n")[0]}
    broken = client.post(f"{base}/preview", {"spec": {**spec, "start": "{date}"}}, format="json")
    assert broken.status_code == 400 and "start" in broken.json()["errors"]


def test_time_going_backwards_is_pointed_at(client):
    result = upload(client, S.WHATSAPP_KOREAN_12H, name="WhatsApp Chat with Alex.txt")
    body = client.post(f"{chat_base(result['label'])}/preview", {"full": True, "profile_key": "whatsapp-ios-nocomma"},
                       format="json").json()
    assert body["report"]["backwards"] == 1 and body["report"]["backwards_seqs"] == [2]


def test_reparse_with_a_copy_records_the_version_and_reports_what_moved(client, android):
    base = chat_base(android["label"])
    source = source_for(android["label"])
    first = source.current_run
    # A note on the "null" message, which the edited rules will read differently.
    anchor = client.post(f"{base}/anchor", {"from_seq": 4, "to_seq": 4}, format="json").json()["id"]
    note(client, android["label"], anchor, body="Media missing")
    keep = client.post(f"{base}/anchor", {"from_seq": 2, "to_seq": 2}, format="json").json()["id"]

    made = copy_of(client)
    spec = made["spec"]
    spec["markers"] = [m for m in spec["markers"] if m["kind"] != "media_missing"]
    client.patch(f"{PROFILES}/{made['key']}", {"spec": spec, "note": "null is text"}, format="json")
    assert client.patch(f"{base}/settings", {"profile_key": made["key"]}, format="json").status_code == 200
    run = process(source)
    assert run.status == ExtractionRun.Status.READY
    used = ChatParseSettings.objects.get(run=run)
    assert used.profile_key == made["key"] and used.profile_version.number == 2
    assert client.get(base).json()["parse"]["settings"]["profile_version"] == 2

    report = client.get(f"{base}/changes", {"anchors": str(keep)}).json()
    assert (report["old"]["generation"], report["new"]["generation"]) == (first.generation, run.generation)
    assert report["counts"] == {"same": 7, "changed": 1, "gone": 0, "new": 0}
    (row,) = report["rows"]
    assert row["status"] == "changed" and row["fields"] == ["kind"] and row["old"]["seq"] == 4
    work = {w["anchor_id"]: w for w in report["work"]}
    assert work[anchor]["notes"] == 1 and not work[anchor]["unchanged"]
    assert work[keep]["unchanged"] and (work[keep]["new_from_seq"], work[keep]["new_to_seq"]) == (2, 2)
    # A used version can't be deleted out from under the parse.
    assert ChatFormatProfileVersion.objects.get(id=used.profile_version_id).parses.exists()
    assert client.get(f"{base}/changes", {"to": first.generation}).status_code == 404
    # A new version of the profile in use is read with "reread", since the key itself doesn't change.
    spec["edited_marker"] = "<edited>"
    client.patch(f"{PROFILES}/{made['key']}", {"spec": spec}, format="json")
    assert client.patch(f"{base}/settings", {"reread": True}, format="json").status_code == 200
    assert ChatParseSettings.objects.get(run=process(source)).profile_version.number == 3


def test_sender_names_are_an_overlay(client, android):
    base = chat_base(android["label"])
    party = Party.objects.create(name="Alexandra Doe", kind=Party.Kind.PERSON)
    ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code="C1"), party=party,
                                   role=ProceedingParty.Role.DEFENDANT, side="opposing")
    listed = client.get(f"{base}/people").json()
    assert {p["name"] for p in listed["people"]} == {"Alex Doe", "Sam Lee"}
    assert party.id in [p["id"] for p in listed["parties"]]
    resp = client.put(f"{base}/people", {"name": "Alex Doe", "party": party.id}, format="json")
    alex = next(p for p in resp.json()["people"] if p["name"] == "Alex Doe")
    assert alex["shown"] == "Alexandra Doe" and alex["party"]["id"] == party.id
    filtered = client.get(f"{base}/messages", {"person": f"p{party.id}"}).json()
    assert filtered["messages"] and {m["sender"] for m in filtered["messages"]} == {"Alex Doe"}
    client.put(f"{base}/people", {"name": "Sam Lee", "party": party.id}, format="json")
    sam = next(p["id"] for p in client.get(base).json()["participants"] if p["name"] == "Sam Lee")
    mixed = client.get(f"{base}/messages", {"person": f"p{party.id},s{sam}"}).json()
    both = client.get(f"{base}/messages", {"person": f"p{party.id}"}).json()
    assert mixed["messages"] == both["messages"]
    assert {m["sender"] for m in both["messages"]} == {"Alex Doe", "Sam Lee"}
    client.put(f"{base}/people", {"name": "Sam Lee"}, format="json")
    msgs = client.get(f"{base}/messages").json()["messages"]
    assert {(m["sender"], m["name"]) for m in msgs if m["sender"] == "Alex Doe"} == {("Alex Doe", "Alexandra Doe")}
    line = client.get("/api/proceedings/C1/chats/timeline", {"sources": android["label"]}).json()["messages"]
    assert any(m["name"] == "Alexandra Doe" for m in line)
    client.put(f"{base}/people", {"name": "Sam Lee", "display_name": "Sam (owner)"}, format="json")
    assert client.put(f"{base}/people", {"name": "Nobody"}, format="json").status_code == 400
    other = Party.objects.create(name="Elsewhere", kind=Party.Kind.PERSON)
    assert client.put(f"{base}/people", {"name": "Sam Lee", "party": other.id}, format="json").status_code == 400
    # Clearing everything removes the mapping.
    client.put(f"{base}/people", {"name": "Sam Lee"}, format="json")
    assert list(ParticipantMapping.objects.values_list("name", flat=True)) == ["Alex Doe"]


def test_other_cases_cannot_reach_a_chat_through_these_views(client, android):
    base = chat_base(android["label"], code="C2")
    assert client.get(f"{base}/people").status_code == 404
    assert client.get(f"{base}/changes").status_code == 404
    assert client.put(f"{base}/people", {"name": "Alex Doe", "display_name": "x"}, format="json").status_code == 404


def test_case_colours_and_private_owner(client, android):
    from django.core.files.uploadedfile import SimpleUploadedFile

    root = "/api/proceedings/C1/chats"
    party = Party.objects.create(name="Test person", kind="person")
    ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code="C1"), party=party,
                                   role="defendant", side="opposing")
    url = chat_base(android["label"]) + "/people"
    linked = client.put(url, {"name": "Alex Doe", "party": party.pk}, format="json").data
    assert next(p for p in linked["people"] if p["name"] == "Alex Doe")["resolved_party"] == party.pk
    for alias in ("First alias", "Second alias"):
        text = S.WHATSAPP_ANDROID_CA.replace("Alex Doe", alias)
        upload = SimpleUploadedFile("test.txt", text.encode())
        staged = client.post(root + "/reviews", {"file": upload}, format="multipart")
        detail = f"{root}/reviews/{staged.data['id']}"
        draft = client.get(detail).json()
        assert draft["owner_seq"] is None
        seq = draft["rows"][1]["sender_seq"]
        assert client.put(detail + "/people", {"sender_seq": 999}, format="json").status_code == 400
        assert client.put(detail + "/people", {"sender_seq": seq}, format="json").status_code == 200
        assert client.put(detail + "/people", {"sender_seq": seq, "party": party.pk}, format="json").status_code == 200
        saved = client.get(detail).json()
        assert saved["owner_seq"] == seq and saved["links"][str(seq)] == party.pk
        assert saved["rows"] == draft["rows"] and saved["revision"] == draft["revision"]
    def across(**filters):
        response = client.post(root + "/across", filters, format="json")
        assert response.status_code == 200 and "no-store" in response["Cache-Control"]
        return response.json()

    key = f"p{party.pk}"
    found = across(people=[key])
    assert found["matched"] == 3
    assert {row["sender"] for group in found["groups"] for row in group["rows"]} == {
        "First alias", "Second alias", "Alex Doe"}
    unlinked = [p for p in found["people"] if p["label"] == "Sam Lee"]
    assert len(unlinked) == 3 and all(p["chats"] == 1 for p in unlinked)
    assert across(people=[unlinked[0]["value"]])["matched"] == 1
    assert across(chats=[found["groups"][0]["key"]], people=[key])["matched"] == 1
    assert across(people=[key], q="First alias")["matched"] == 1
    assert across(people=[key, unlinked[0]["value"]])["total"] > found["total"]
    assert client.post(root.replace("C1", "C2") + "/across", {"people": [key]}, format="json").json()["total"] == 0
    for action, number in zip(["ignore", "confidential", "confidential"], [2, 4, 7], strict=True):
        revision = client.get(detail).json()["revision"]
        assert client.post(detail, {"revision": revision, "action": action, "selection": [number]},
                           format="json").status_code == 200
    assert across(people=[key])["matched"] == 2
    assert across(q="Second alias")["total"] == 0
    from django.contrib.auth import get_user_model
    from caseorg_core.chats.models import ChatReview

    other = get_user_model().objects.create_user(username="other-reviewer")
    ChatReview.objects.filter(pk=found["groups"][0]["review"]).update(owner=other)
    assert across(people=[key])["matched"] == 1
    assert across(q="First alias")["total"] == 0
    path = root + "/colours"
    data = {"party": party.pk, "colour": "mint"}
    assert client.put(path, data, format="json").status_code == 200
    assert next(p for p in client.get(path).json() if p["id"] == party.pk)["colour"] == "mint"
    assert client.put(path.replace("C1", "C2"), data, format="json").status_code == 400
    assert client.put(path, {**data, "colour": "invalid"}, format="json").status_code == 400


def test_add_person_from_sender_links_entire_export(client, android):
    from django.core.files.uploadedfile import SimpleUploadedFile

    base = chat_base(android["label"])
    name = "Synthetic case contact"
    invalid = client.put(base + "/people", {"name": "Unknown sender", "new_person": name}, format="json")
    assert invalid.status_code == 400 and not Party.objects.filter(name=name).exists()
    result = client.put(base + "/people", {"name": "Sam Lee", "new_person": name}, format="json")
    assert result.status_code == 200, result.content
    person = Party.objects.get(name=name)
    assert person.pk in [p["id"] for p in result.data["parties"]]
    msgs = client.get(base + "/messages").json()["messages"]
    assert [m["name"] for m in msgs if m["sender"] == "Sam Lee"] == [name] * 3
    assert all(m["name"] != name for m in msgs if m["sender"] != "Sam Lee")

    root = "/api/proceedings/C1/chats/reviews"
    file = SimpleUploadedFile("test.txt", S.WHATSAPP_ANDROID_CA.encode())
    pk = client.post(root, {"file": file}, format="multipart").data["id"]
    path = f"{root}/{pk}"
    rows = client.get(path).json()["rows"]
    seq = next(m["sender_seq"] for m in rows if m["sender"] == "Alex Doe")
    created = client.put(path + "/people", {"sender_seq": seq, "new_person": "Synthetic sender"}, format="json")
    assert created.status_code == 200, created.content
    draft = client.get(path).json()
    linked = Party.objects.get(name="Synthetic sender").pk
    assert draft["rows"] == rows and draft["links"] == {str(seq): linked}
    assert sum(m.get("sender_seq") == seq for m in rows) == 3
