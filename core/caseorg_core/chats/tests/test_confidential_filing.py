"""Step 3 of the chat sections plan: Confidential is privileged, so it goes into evidence only when its section is
ticked in the filing dialog, and every such choice is logged; Ignored never goes in. Not-for-court marks on filed
chats get a name and show in the chat timeline list."""

import pytest

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.chats.models import ChatPrivilegeMarkLog, ChatReviewSectionLog

from .test_api import chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_marks import mark
from .test_review_sections import _change, _detail
from .test_timeline import CHAT_A, P, _review
from .test_translations import CHAT, VAN

pytestmark = pytest.mark.django_db


def _post(client, r, action, selection, **extra):
    revision = client.get(_detail(r)).json()["revision"]
    return client.post(_detail(r), {"revision": revision, "action": action, "selection": selection, **extra},
                       format="json")


def test_confidential_goes_in_only_when_ticked_and_the_choice_is_logged(client):
    r = _review(client, CHAT_A)
    _change(client, r, "confidential", [2, 3], name="Advice")
    _change(client, r, "ignore", [4], name="Small talk")
    sections = {s["status"]: s["id"] for s in client.get(_detail(r)).json()["sections"]}
    advice, small = sections["confidential"], sections["ignore"]

    # Not ticked: refused, for the preview and for filing.
    for action in ("preview", "file"):
        refused = _post(client, r, action, [1, 2, 3], title="With advice")
        assert refused.status_code == 409 and "not ticked" in refused.json()["detail"]
    # Ignored is never filed, ticked or not, and its section can't be ticked.
    assert "Ignored" in _post(client, r, "preview", [3, 4], include=[advice]).json()["detail"]
    assert _post(client, r, "preview", [1], include=[small]).status_code == 409
    # Ticked: the preview shows the Confidential text and counts it.
    shown = _post(client, r, "preview", [1, 2, 3], include=[advice])
    assert shown.status_code == 200 and "Budget draft attached" in shown.json()["text"]
    assert shown.json()["confidential"] == 2
    assert not ChatReviewSectionLog.objects.filter(action="filed").exists()  # a preview is not a choice to file

    filed = _post(client, r, "file", [1, 2, 3], include=[advice], title="With advice")
    assert filed.status_code == 200, filed.content
    label = filed.json()["label"]
    log = ChatReviewSectionLog.objects.get(action="filed")
    assert (log.section_id_at, log.name, log.status, log.ranges, log.evidence_label) == (
        advice, "Advice", "confidential", [[2, 3]], label)
    # The same request again (a double click, a retry) files nothing new and logs nothing new.
    again = _post(client, r, "file", [1, 2, 3], include=[advice], title="With advice")
    assert again.status_code == 200 and again.json()["label"] == label
    assert ChatReviewSectionLog.objects.filter(action="filed").count() == 1
    event = AuditEvent.objects.get(action=actions.CHAT_CONFIDENTIAL_FILED)
    assert event.detail == {"review": int(r.split(":")[1]), "sections": [advice], "messages": 2}
    # The section stays Confidential: still folded, still out of search; the filed copy is ordinary evidence.
    body = client.get(_detail(r)).json()
    assert body["marks"] == {"2": "confidential", "3": "confidential", "4": "ignore"}
    assert body["filed"][0]["label"] == label and body["filed"][0]["ranges"] == [[1, 3]]


def test_ticking_a_section_without_its_messages_files_nothing_extra(client):
    r = _review(client, CHAT_A)
    _change(client, r, "confidential", [2], name="Advice")
    sid = client.get(_detail(r)).json()["sections"][0]["id"]
    filed = _post(client, r, "file", [1], include=[sid], title="Morning")
    assert filed.status_code == 200, filed.content
    assert not ChatReviewSectionLog.objects.filter(action="filed").exists()
    assert not AuditEvent.objects.filter(action=actions.CHAT_CONFIDENTIAL_FILED).exists()
    # Marking still refuses messages that are already marked.
    assert _post(client, r, "ignore", [2]).status_code == 409


@pytest.fixture
def chat(client):
    result = upload(client, CHAT, timezone=VAN, self_name="Sam Lee")
    process(source_for(result["label"]))
    return result["label"]


def test_court_marks_are_named_renamed_and_listed(client, chat):
    made = mark(client, chat, 4, 6, name="Lawyer call", reason="Advice")
    assert made.status_code == 201, made.content
    (m,) = made.json()["marks"]
    assert m["name"] == "Lawyer call"
    unnamed = mark(client, chat, 9, 10).json()["marks"][1]

    url = f"{chat_base(chat)}/marks/{m['id']}"
    renamed = client.patch(url, {"name": "  Call with counsel "}, format="json")
    assert renamed.status_code == 200 and renamed.json()["marks"][0]["name"] == "Call with counsel"
    assert [(e.action, e.name) for e in ChatPrivilegeMarkLog.objects.filter(mark_id=m["id"]).order_by("id")] == [
        ("set", "Lawyer call"), ("renamed", "Call with counsel")]
    assert renamed.json()["log"][0]["name"] == "Call with counsel"
    assert AuditEvent.objects.filter(action=actions.CHAT_MARK_RENAMED, detail__mark=m["id"]).count() == 1

    entries = [e for e in client.get(f"{P}/index").json()["entries"] if e["kind"] == "court"]
    assert [(e["label"], e["name"], e["source"], e["count"], e["msg"], e["ranges"]) for e in entries] == [
        ("Call with counsel", "Call with counsel", chat, 3, 4, [[4, 6]]),
        ("Not for court · messages 9–10", "", chat, 2, 9, [[9, 10]]),
    ]
    assert entries[0]["start"] and entries[0]["start"] <= entries[0]["end"]

    # Removed: gone from the list; it can't be renamed any more.
    assert client.delete(url, {}, format="json").status_code == 200
    assert client.patch(url, {"name": "x"}, format="json").status_code == 409
    left = [e["id"] for e in client.get(f"{P}/index").json()["entries"] if e["kind"] == "court"]
    assert left == [unnamed["id"]]
    assert client.patch(f"{chat_base(chat)}/marks/999999", {"name": "x"}, format="json").status_code == 404
