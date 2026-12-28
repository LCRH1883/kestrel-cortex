"""Hints that a message may ask for something: which messages get one, what the list and the message are told, and
"Not a request" with its Undo. Made-up mail."""

from email.message import EmailMessage as Mail

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import Correspondence
from caseorg_core.correspondence.tests.test_mail import ingest
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.review.models import PrivilegeAssessment, Restriction
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_legal.register import request_hint_api, request_hints
from caseorg_legal.register.request_access import filter_not_requests
from caseorg_legal.register.request_models import CorrespondenceRequest, NotARequest

pytestmark = pytest.mark.django_db
BASE = "/api/proceedings/C1/case-correspondence"
ASK = "Could you send me the drawings?"


@pytest.fixture
def user():
    return get_user_model().objects.create_superuser("hint-owner", password="a-long-test-password")


@pytest.fixture
def client(user):
    api = APIClient()
    api.force_authenticate(user)
    return api


@pytest.fixture(autouse=True)
def case(monkeypatch):
    monkeypatch.setattr(request_hints, "ON", frozenset({"en", "ko"}))
    for code in ("C1", "C2"):
        case = Proceeding.objects.create(code=code, court_file_number=f"F-{code}", court="Test court", title=code)
    return case


def mail(user, body=ASK, n=1, direction="incoming", reply_to=None, code="C1", **headers) -> str:
    m = Mail()
    m["From"], m["To"], m["Subject"] = "Dana <dana@example.invalid>", "Jordan <jordan@example.invalid>", f"Message {n}"
    m["Date"], m["Message-ID"] = f"Mon, {n:02} Jun 2026 10:00:00 -0700", f"<m{n}@example.invalid>"
    if reply_to:
        m["In-Reply-To"] = m["References"] = f"<m{reply_to}@example.invalid>"
    for name, value in headers.items():
        m[name.replace("_", "-")] = value
    m.set_content(body)
    label = ingest(user, m.as_bytes(), code=code).label
    Correspondence.objects.filter(evidence_item__label=label).update(direction=direction)
    return label


def marks(client):
    return client.get(f"{BASE}/request-hints").json()["hints"]


def one(client, label):
    return client.get(f"{BASE}/request-hints/{label}").json()["hint"]


def test_the_list_says_who_seems_to_ask_and_the_message_gives_the_sentence(user, client):
    theirs, ours = mail(user, f"Hi Jordan,\n\nThanks. {ASK}"), mail(user, n=2, direction="outgoing")
    mail(user, "Thank you, noted.", n=3)
    mail(user, n=4, direction="")
    mail(user, n=5, direction="internal")
    answer = client.get(f"{BASE}/request-hints")
    assert answer.json() == {"on": True, "hints": {theirs: "them", ours: "you"}, "more": False}
    assert "drawings" not in answer.content.decode(), "the list is not told the words"
    assert one(client, theirs) == {"asked_by": "them", "quote": ASK, "copy": True}
    assert not CorrespondenceRequest.objects.exists(), "a hint makes no request"


def test_an_answered_message_and_a_mailing_get_none(user, client):
    mail(user, n=1)
    mail(user, "Here they are.", n=2, direction="outgoing", reply_to=1)
    mail(user, n=3, List_Unsubscribe="<https://example.invalid/out>")
    mail(user, n=4, Precedence="bulk")
    later = mail(user, "And please send the invoice.", n=5, reply_to=1)
    assert marks(client) == {later: "them"}


def test_an_answer_this_case_may_not_see_changes_nothing(user, client):
    asked, answer = mail(user, n=1), mail(user, "Here they are.", n=2, direction="outgoing", reply_to=1)
    assert marks(client) == {}
    UseGrant.objects.filter(acquisition__evidence_item__label=answer).update(status=UseGrant.Status.REVOKED)
    assert marks(client) == {asked: "them"}


def test_a_message_this_case_may_not_read_gives_no_hint(user, client):
    revoked, sealed, elsewhere = mail(user, n=1), mail(user, n=2), mail(user, n=3, code="C2")
    UseGrant.objects.filter(acquisition__evidence_item__label=revoked).update(status=UseGrant.Status.REVOKED)
    Restriction.objects.create(item=EvidenceItem.objects.get(label=sealed, proceeding__code="C1"), created_by=user,
                               category=Restriction.Category.SEALED, basis="Test")
    assert marks(client) == {}
    for label in (revoked, sealed, "COR-9999"):
        url = f"{BASE}/request-hints/{label}"
        assert client.get(url).status_code == client.post(url, {"dismissed": True}, format="json").status_code == 404
    assert not NotARequest.objects.exists() and elsewhere


def test_the_words_of_a_message_not_for_court_stay_with_it(user, client):
    label = mail(user)
    PrivilegeAssessment.objects.create(item=EvidenceItem.objects.get(label=label), state="asserted", reviewer=user,
                                       reviewed_at=timezone.now())
    assert marks(client) == {label: "them"}
    assert one(client, label) == {"asked_by": "them", "quote": ASK, "copy": False}


def test_not_a_request_and_its_undo(user, client):
    label = mail(user)
    url = f"{BASE}/request-hints/{label}"
    for _ in range(2):
        assert client.post(url, {"dismissed": True}, format="json").status_code == 200
        assert marks(client) == {} and one(client, label) is None
    assert client.post(url, {"dismissed": False}, format="json").status_code == 200
    assert marks(client) == {label: "them"}
    assert client.post(url, {}, format="json").status_code == 400
    row = NotARequest.objects.get()
    assert (row.dismissed, row.updated_by, row.proceeding.code) == (False, user, "C1")


def test_a_tracked_message_is_not_hinted_at_again(user, client):
    label = mail(user)
    asked = client.post(f"{BASE}/requests/from-email", {
        "email_label": label, "subject": "The drawings", "asked_by": "them", "responsible_party": "Jordan",
        "asked_on": "2026-06-01"}, format="json").json()
    assert marks(client) == {}
    client.post(f"{BASE}/{asked['origin_id']}/request-activity", {"kind": "not_request", "request_id": asked["id"]}, format="json")
    assert marks(client) == {}


def test_off_means_no_hint_and_no_reading(user, client, monkeypatch):
    label = mail(user)
    monkeypatch.setattr(request_hints, "ON", frozenset())
    assert client.get(f"{BASE}/request-hints").json() == {"on": False, "hints": {}, "more": False}
    assert one(client, label) is None


def test_the_number_of_queries_does_not_grow(user, client):
    def count():
        with CaptureQueriesContext(connection) as seen:
            marks(client)
        return len(seen)

    mail(user, n=1)
    count()
    few = count()
    for n in range(2, 8):
        mail(user, n=n)
    first = count()  # reads the new ones
    assert len(marks(client)) == 7 and count() == few < first
    for n in range(8, 12):
        mail(user, n=n)
    assert count() == first


def test_an_answer_about_a_hidden_message_is_not_sent_to_another_copy(user, client):
    label = mail(user)
    client.post(f"{BASE}/request-hints/{label}", {"dismissed": True}, format="json")
    ids = set(NotARequest.objects.values_list("pk", flat=True))
    assert filter_not_requests(ids) == ids
    UseGrant.objects.update(status=UseGrant.Status.REVOKED)
    assert filter_not_requests(ids) == set()


@pytest.fixture
def read(monkeypatch):
    """The runs whose text was read, one list per time."""
    seen = []
    real = request_hint_api.run_text
    monkeypatch.setattr(request_hint_api, "run_text", lambda ids, chars: seen.append(sorted(ids)) or real(ids, chars))
    return seen


def run_of(label) -> int:
    return ExtractionRun.objects.filter(version__evidence_item__label=label).latest("generation").pk


def test_a_message_is_read_once_and_everything_else_is_worked_out_each_time(user, client, read):
    asked, other = mail(user, n=1), mail(user, "Thank you, noted.", n=2)
    assert marks(client) == {asked: "them"} and len(read) == 1
    assert marks(client) == {asked: "them"} and len(read) == 1, "known, also that nothing was asked"
    # Permission, dismissal and an answer count at once, without reading the message again.
    grants = UseGrant.objects.filter(acquisition__evidence_item__label=asked)
    grants.update(status=UseGrant.Status.REVOKED)
    assert marks(client) == {}
    grants.update(status=UseGrant.Status.APPROVED)
    assert marks(client) == {asked: "them"}
    for dismissed in (True, False):
        client.post(f"{BASE}/request-hints/{asked}", {"dismissed": dismissed}, format="json")
        assert marks(client) == ({} if dismissed else {asked: "them"})
    assert len(read) == 1
    answer = mail(user, "Here they are.", n=3, direction="outgoing", reply_to=1)
    assert marks(client) == {} and read[1:] == [[run_of(answer)]] and other


def test_a_new_reading_of_a_message_is_read_again(user, client, read):
    label = mail(user, "Thank you, noted.")
    assert marks(client) == {}
    old = ExtractionRun.objects.get(pk=run_of(label))
    new = ExtractionRun.objects.create(version=old.version, generation=old.generation + 1, profile=old.profile, status="ready")
    SourceBlock.objects.create(run=new, order=0, origin="embedded", text=ASK, search_text=ASK, geometry={"segment": "body"})
    assert marks(client) == {label: "them"} and read == [[old.pk], [new.pk]]


def test_what_is_remembered_has_no_words_and_no_labels(user, client, monkeypatch):
    kept = {}
    monkeypatch.setattr(request_hint_api.cache, "set", lambda key, value, timeout: kept.update({key: value}))
    label = mail(user)
    marks(client)
    assert list(kept.values()) == [{run_of(label): "en"}]


def test_a_long_first_reading_comes_in_parts_newest_first(user, client, monkeypatch):
    labels = [mail(user, n=n) for n in (1, 2, 3)]
    monkeypatch.setattr(request_hint_api, "BUDGET", 0)
    monkeypatch.setattr(request_hint_api, "BATCH", 1)
    seen = [client.get(f"{BASE}/request-hints").json() for _ in range(4)]
    assert [list(answer["hints"]) for answer in seen] == [labels[2:], labels[:0:-1], labels[::-1], labels[::-1]]
    assert [answer["more"] for answer in seen] == [True, True, False, False]


def test_opening_one_message_reads_only_that_message(user, client, read):
    mail(user, n=1)
    label = mail(user, n=2)
    assert one(client, label)["quote"] == ASK
    assert read == [[run_of(label)]]
