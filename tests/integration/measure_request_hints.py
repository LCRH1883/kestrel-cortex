"""How long the hints of a large case take: 5,000 made-up emails, a fifth of them long (8,000 characters).

    dist/qa/t.sh pytest /app/tests/integration/measure_request_hints.py -s

A measurement, not a test of right or wrong. The mail goes straight into the tables, without files.
"""

import random
from datetime import datetime, timedelta, timezone
from time import perf_counter

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import Conversation, Correspondence, EmailMessage
from caseorg_core.correspondence.services.ingest import AREA, TEXT_PROFILE
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

MESSAGES = 5000
URL = "/api/proceedings/BIG/case-correspondence/request-hints"
PLAIN = ["The crew finished the north wall this morning and the scaffolding comes down later this week.",
         "I will send the drawings tomorrow.", "Thank you for sending the schedule.", "The report is attached.",
         "현장 점검은 어제 끝났고 확인서는 첨부했습니다.", "The invoice was paid on May 3 and the receipt is in the folder."]
ASKS = ["Could you send me the signed report?", "서명된 보고서를 보내 주세요."]


def body(n: int, rng: random.Random) -> str:
    size = 8000 if n % 5 == 0 else rng.choice([80, 300, 900, 2000])
    lines, total = ["Hi Jordan,", ""], 0
    while total < size:
        paragraph = " ".join(rng.choice(PLAIN) for _ in range(4))
        lines += [paragraph, ""]
        total += len(paragraph)
    if n % 4 == 0:
        lines.append(rng.choice(ASKS))
    return "\n".join(lines)


@pytest.fixture
def big(db):
    rng = random.Random(8)
    user = get_user_model().objects.create_superuser("big", password="a-long-test-password")
    case = Proceeding.objects.create(code="BIG", court_file_number="F-BIG", court="Test court", title="Big")
    span, start = range(MESSAGES), datetime(2020, 1, 1, tzinfo=timezone.utc)
    blobs = Blob.objects.bulk_create(Blob(sha256=f"{n:064x}", size=9, media_type="message/rfc822", relative_path=f"m/{n}.eml") for n in span)
    items = EvidenceItem.objects.bulk_create(EvidenceItem(
        proceeding=case, label=f"COR-{n:05}", title=f"Message {n}", created_by=user, area=AREA) for n in span)
    versions = DocumentVersion.objects.bulk_create(DocumentVersion(
        evidence_item=items[n], number=1, blob=blobs[n], kind="email", original_name=f"{n}.eml", created_by=user) for n in span)
    copies = Acquisition.objects.bulk_create(Acquisition(
        evidence_item=items[n], blob=blobs[n], original_filename=f"{n}.eml", method="other", origin_proceeding=case,
        request_id=f"req-{n:08}", created_by=user) for n in span)
    UseGrant.objects.bulk_create(UseGrant(acquisition=c, proceeding=case, status="approved", reviewed_by=user) for c in copies)
    threads = Conversation.objects.bulk_create(Conversation() for _ in range(MESSAGES // 2))
    mails = Correspondence.objects.bulk_create(Correspondence(
        evidence_item=items[n], subject=f"Message {n}", sent_at=start + timedelta(hours=n),
        direction="incoming" if n % 3 else "outgoing") for n in span)
    EmailMessage.objects.bulk_create(EmailMessage(
        correspondence=mails[n], native_version=versions[n], parser_version="test", conversation=rng.choice(threads),
        headers=[["Received", "from a.example.invalid by b.example.invalid"]] * 8 + [["Subject", f"Message {n}"]]) for n in span)
    runs = ExtractionRun.objects.bulk_create(ExtractionRun(
        version=v, generation=1, profile=TEXT_PROFILE, status="ready") for v in versions)
    SourceBlock.objects.bulk_create((SourceBlock(
        run=runs[n], order=0, origin="embedded", text=(text := body(n, rng)), search_text=text, geometry={"segment": "body"}) for n in span),
        batch_size=500)
    with connection.cursor() as cur:
        cur.execute("ANALYZE")
    api = APIClient()
    api.force_authenticate(user)
    return api


def timed(api, url: str, times: int = 1) -> tuple[list[float], dict]:
    took = []
    for _ in range(times):
        start = perf_counter()
        answer = api.get(url)
        took.append(round(perf_counter() - start, 3))
        assert answer.status_code == 200, answer.content[:300]
    return took, answer.json()


def test_measure(big):
    timed(big, URL.replace("request-hints", "requests"))  # the first request of a process loads the app
    first, answer = timed(big, URL)
    while answer.get("more"):
        took, answer = timed(big, URL)
        first += took
    again, _ = timed(big, URL, 5)
    one, _ = timed(big, f"{URL}/{next(iter(answer['hints']))}", 3)
    with CaptureQueriesContext(connection) as seen:
        timed(big, URL)
    print(f"\n{MESSAGES} emails, {len(answer['hints'])} hints")
    print(f"first reading: {len(first)} answers, {sum(first):.1f} s in all; each {first}")
    print(f"after that: {again} s, {len(seen)} queries; one message: {one} s")
