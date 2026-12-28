"""Suggested common origins end to end on synthetic mail and files: background check, review, counts, map, scope."""

import io
from email.message import EmailMessage as Mime

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import Segment, create_text_anchor
from caseorg_core.chronology.models import Event, EventAccount, EventLink, Precision
from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.review.models import Restriction

from .models import OriginCheck, OriginMatch, SourceOriginGroup
from .services import origin_scan, paths, projection
from .services.origins import count_sources
from .test_origin_text import DISCLAIMER, DISCLAIMER_KO, FOOTER, LETTER, SIGNATURE, contract

API = "/api/proceedings/C1/analysis"


@pytest.fixture
def case(user, monkeypatch):  # noqa: F811
    monkeypatch.setattr(origin_scan, "queue", lambda pk: None)
    return Proceeding.objects.get(code="C1")


def mail(user, case, key, text, *, sender="Mina Cho <mina@example.test>", date="Wed, 04 Mar 2026 23:12:40 +0000",  # noqa: F811
         reply_to=None):
    m = Mime()
    m["From"], m["To"], m["Date"], m["Subject"] = sender, "Site <site@example.test>", date, "Wall"
    m["Message-ID"] = f"<{key}@example.test>"
    if reply_to:
        m["In-Reply-To"] = f"<{reply_to}@example.test>"
    m.set_content(text)
    out = import_mail_file(user=user, stream=io.BytesIO(m.as_bytes()), filename=f"{key}.eml", request_id=f"origin-{key}",
                           options=MailOptions(proceeding=case, synthetic=True))
    return DocumentVersion.objects.get(evidence_item__label=out.label, evidence_item__proceeding=case)


def paper(user, name, text):  # noqa: F811
    version = ingest(user, text.encode(), name)
    process(version)
    return version


def scan(case):
    for _ in range(20):
        if not origin_scan.pending(case)[0]:
            return
        origin_scan.scan_case(case.pk)
    raise AssertionError("the check never finished")


def suggestions(client, *versions):  # noqa: F811
    ids = {v.evidence_item_id for v in versions}
    rows = client.get(f"{API}/source-origins").json()["candidates"]
    return [c for c in rows if {i["id"] for i in c["items"]} <= ids and not c["counted_once"]]


def cite(user, version, words):  # noqa: F811
    run = version.extraction_runs.order_by("-generation").first()
    block = next(b for b in run.blocks.order_by("order") if words in b.text)
    at = block.text.index(words)
    segment = (Segment(block=block.block_key, start=at, end=at + len(words)) if block.block_key
               else Segment(page=block.page, start=at, end=at + len(words)))
    return create_text_anchor(version=version, user=user, run=run, segments=[segment])


def event(user, case, name, anchor):  # noqa: F811
    row = Event.objects.create(precision=Precision.UNKNOWN, description=name, created_by=user)
    EventLink.objects.create(event=row, proceeding=case)
    EventAccount.objects.create(event=row, proceeding=case, anchor=anchor, created_by=user, precision=Precision.UNKNOWN)
    return row


def decide(client, key, answer, **extra):  # noqa: F811
    return client.post(f"{API}/origin-suggestions/decide", {"key": key, "answer": answer, **extra}, format="json")


QUOTE = "\n".join(f"> {row}" for row in LETTER.split("\n"))
REPLY = f"I was not told about this.\n\n2026년 3월 4일 (수) 오후 3:12, Mina Cho <mina@example.test>님이 작성:\n{QUOTE}\n"
LATER = "Fri, 06 Mar 2026 18:00:00 +0000"


@pytest.mark.parametrize("quoting_first", [True, False])
def test_quoted_email_is_suggested_whichever_arrives_first(user, client, case, quoting_first):  # noqa: F811
    def reply():
        return mail(user, case, "reply", REPLY.replace("Two anchors", "No anchors"), sender="Bo <bo@example.test>", date=LATER)

    first = reply() if quoting_first else None
    if first:
        scan(case)
    original = mail(user, case, "original", f"{LETTER}\n\n{SIGNATURE}\n\n{DISCLAIMER}")
    second = first or reply()
    unrelated = mail(user, case, "other", f"Lunch on Friday?\n\n{SIGNATURE}\n\n{DISCLAIMER}")
    scan(case)

    [found] = suggestions(client, original, second, unrelated)
    assert found["reason"] == "quoted_message" and found["comparable"] and found["group"] is None
    assert [i["label"] for i in found["items"]] == [second.evidence_item.label, original.evidence_item.label]
    shown = client.get(f"{API}/origin-suggestions/compare", {"key": found["key"]}).json()
    assert shown["kind"] == "quoted" and shown["own_words"] >= 5
    [passage] = shown["passages"]
    changed = [(s["left"].strip(), s["right"].strip()) for s in passage["segments"] if s["kind"] != "equal"]
    assert changed == [("No", "Two")]
    assert client.get(f"{API}/origin-suggestions/check").json()["failed"] == 0


def test_each_level_of_a_chain_goes_to_its_own_email(user, client, case):  # noqa: F811
    first = mail(user, case, "first", LETTER)
    middle_text = "The south side is dry and the crew can start there on Thursday if the lift arrives by then."
    middle = mail(user, case, "middle", middle_text, sender="Bo <bo@example.test>", date="Thu, 05 Mar 2026 17:00:00 +0000")
    nested = "\n".join(f">> {row}" for row in LETTER.split("\n"))
    last = mail(user, case, "last", (
        f"Noted.\n\nOn Mar 5, 2026, at 9:00 AM, Bo <bo@example.test> wrote:\n> {middle_text}\n>\n"
        f"> On Mar 4, 2026, at 3:12 PM, Mina Cho <mina@example.test> wrote:\n{nested}\n"),
        sender="Ann <ann@example.test>", date=LATER)
    scan(case)
    pairs = {tuple(i["id"] for i in c["items"]) for c in suggestions(client, first, middle, last)}
    assert pairs == {(last.evidence_item_id, middle.evidence_item_id), (last.evidence_item_id, first.evidence_item_id)}


def test_only_an_accepted_suggestion_changes_counts_and_the_map(user, client, case):  # noqa: F811
    original, copy = paper(user, "note.md", LETTER), paper(user, "copy.md", f"{LETTER}\n\nFiled by the site office.")
    scan(case)
    a, b = cite(user, original, "Two anchors had pulled out"), cite(user, copy, "Two anchors had pulled out")
    one, two = event(user, case, "Inspection", a), event(user, case, "Closure", b)

    def state():
        fresh = Proceeding.objects.get(pk=case.pk)
        proj = projection.build(fresh)
        found = paths.paths_payload(proj, f"event:{one.pk}", f"event:{two.pk}")["paths"]
        return count_sources(fresh, anchors=[a, b])["origins"], len(found)

    [found] = suggestions(client, original, copy)
    assert found["reason"] == "similar_text"
    assert state() == (2, 0)
    made = decide(client, found["key"], "same")
    assert made.status_code == 201 and made.json()["review_status"] == "reviewed"
    assert state() == (1, 1)
    edge = next(e for e in projection.build(case).edges.values() if e.kind == "SAME_SOURCE")
    assert {edge.source, edge.target} == {f"anchor:{a.pk}", f"anchor:{b.pk}"}
    assert decide(client, found["key"], "separate").status_code == 409  # answered already
    client.delete(f"{API}/source-origins/{made.json()['local_id']}")
    assert state() == (2, 0) and suggestions(client, original, copy)[0]["group"] is None


def test_separate_sources_are_not_suggested_again(user, client, case):  # noqa: F811
    first, second = paper(user, "one.md", LETTER), paper(user, "two.md", f"{LETTER}\n\nSeen by me.")
    scan(case)
    [found] = suggestions(client, first, second)
    assert decide(client, found["key"], "separate").json()["review_status"] == "independent"
    OriginCheck.objects.all().delete()
    scan(case)
    [again] = suggestions(client, first, second)
    assert again["group_status"] == "independent"
    gaps = client.get(f"{API}/gaps?type=provenance").json()["rows"]
    assert all(found["key"] not in row["key"] for row in gaps)


def test_joining_reviewed_groups_or_reversing_an_answer_asks_first(user, client, case):  # noqa: F811
    versions = [paper(user, f"copy{n}.md", f"{LETTER}\n\n{extra}".strip()) for n, extra in
                enumerate(["", "Received Monday.", "Printed twice."])]
    scan(case)
    keys = {frozenset(i["id"] for i in c["items"]): c["key"] for c in suggestions(client, *versions)}
    a, b, c = (v.evidence_item_id for v in versions)
    assert decide(client, keys[frozenset((b, c))], "separate").status_code == 201
    assert decide(client, keys[frozenset((a, b))], "same").status_code == 201
    asked = decide(client, keys[frozenset((a, c))], "same")
    assert asked.status_code == 409 and asked.json()["code"] == "confirm_join"
    assert SourceOriginGroup.objects.filter(proceeding=case, review_status="independent", members__evidence_item=b).exists()
    joined = decide(client, keys[frozenset((a, c))], "same", confirmed=True)
    assert {m["item"]["id"] for m in joined.json()["members"]} == {a, b, c}


def test_shared_wording_makes_no_suggestion(user, client, case):  # noqa: F811
    tail = f"{SIGNATURE}\n\n{DISCLAIMER}\n\n{DISCLAIMER_KO}"
    bodies = ["Tuesday works for me.", "The invoice is attached.", "Please call the crane office.",
              "Rain is expected.", "The permit came back.", "Bring the drawings."]
    versions = [mail(user, case, f"tail{n}", f"{text}\n\n{tail}") for n, text in enumerate(bodies)]
    versions += [mail(user, case, f"foot{n}", f"{text}\n\n{FOOTER}") for n, text in enumerate(bodies)]
    versions += [paper(user, f"contract{n}.md", contract(*row)) for n, row in enumerate([
        ("Birch Roofing", "March 4, 2026", "18,500"), ("Delta Plumbing", "June 19, 2026", "7,250"),
        ("Cedar Electric", "August 2, 2025", "31,040")])]
    scan(case)
    assert origin_scan.status(case)["failed"] == 0
    ids = [v.pk for v in versions]
    assert not OriginMatch.objects.filter(version__in=ids, other__in=ids).exists()
    assert not suggestions(client, *versions)


def test_suggestions_stay_inside_the_case_and_what_it_may_see(user, client, case):  # noqa: F811
    first, second = paper(user, "seen.md", LETTER), paper(user, "hidden.md", f"{LETTER}\n\nSecond copy.")
    elsewhere = ingest(user, f"{LETTER}\n\nThird copy.".encode(), "elsewhere.md", code="C2")
    process(elsewhere)
    scan(case)
    assert not OriginMatch.objects.filter(proceeding=case, version=elsewhere).exists()
    assert not OriginMatch.objects.filter(proceeding=case, other=elsewhere).exists()
    [found] = suggestions(client, first, second)
    ask = {"key": found["key"]}
    grant = UseGrant.objects.filter(proceeding=case, acquisition__evidence_item=second.evidence_item)
    grant.update(status="revoked")
    assert not suggestions(client, first, second)
    assert client.get(f"{API}/origin-suggestions/compare", ask).status_code == 404
    assert decide(client, found["key"], "same").status_code == 409
    grant.update(status="approved")
    assert client.get(f"{API}/origin-suggestions/compare", ask).status_code == 200
    Restriction.objects.create(item=second.evidence_item, category=Restriction.Category.SEALED, created_by=user)
    assert client.get(f"{API}/origin-suggestions/compare", ask).status_code == 404
    # A sealed item is not read by a later check either.
    OriginCheck.objects.filter(version=second).delete()
    assert second.pk not in {v.pk for v, _ in origin_scan.pending(case)[0]}


def test_check_works_in_short_batches_and_counts_what_failed(user, client, case, monkeypatch):  # noqa: F811
    for n in range(3):
        paper(user, f"batch{n}.md", f"Separate note number {n} about ladder {n * 7}.")
    queued = []
    monkeypatch.setattr(origin_scan, "queue", queued.append)
    monkeypatch.setattr(origin_scan, "BATCH", 2)
    before = len(origin_scan.pending(case)[0])
    origin_scan.scan_case(case.pk)
    assert len(origin_scan.pending(case)[0]) == before - 2 and queued == [case.pk]

    def broken(*args):
        raise RuntimeError("synthetic failure")

    with monkeypatch.context() as m:
        m.setattr(origin_scan, "load", broken)
        origin_scan.scan_case(case.pk)
    assert origin_scan.status(case)["failed"] >= 1  # counted, and not retried for ever
    monkeypatch.setattr(origin_scan, "queue", lambda pk: queued.append("asked"))
    assert client.post(f"{API}/origin-suggestions/check").status_code == 202 and queued[-1] == "asked"
    scan(case)
    queued.clear()
    origin_scan.tick()
    assert not origin_scan.pending(case)[0]
