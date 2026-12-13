"""Seed the M7 browser walkthrough in a freshly migrated disposable database."""

import json
import os
from datetime import date
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.chronology.models import Event, EventAccount, EventLink, Precision
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.extraction.test_document_comparison import REPEATED, SHARED, _pdf
from caseorg_core.extraction.tests import ingest, process
from caseorg_legal.analysis.services import receipt_review, suggestion_accept, suggestions
from caseorg_legal.analysis.test_m7_review import passage
from caseorg_legal.analysis.test_reconciliation import invoice_anchor, payment


def seed():
    if Proceeding.objects.exists() or EvidenceItem.objects.exists() or get_user_model().objects.exists():
        raise RuntimeError("Start with an empty disposable database.")
    username, password = os.environ["DEMO_USERNAME"], os.environ["DEMO_PASSWORD"]
    call_command("seed_demo", "--no-files")
    actor = get_user_model().objects.get(username=username)
    case = Proceeding.objects.get(code="C1", is_synthetic=True)
    client = APIClient(HTTP_HOST="localhost")
    assert client.login(username=username, password=password)

    recorded = date(2026, 5, 5)
    person = Party.objects.create(name="Synthetic witness", kind=Party.Kind.PERSON)
    event = Event.objects.create(precision=Precision.DAY, date_start=recorded,
                                 description="Synthetic invoice delivery review", created_by=actor)
    EventLink.objects.create(event=event, proceeding=case)

    def account(anchor, party=None):
        return EventAccount.objects.create(event=event, proceeding=case, anchor=anchor, party=party,
                                           recorded_on=recorded, wording=anchor.quote, created_by=actor,
                                           precision=Precision.UNKNOWN)

    first = account(passage(actor, "I never received invoice INV-101.", "m7-first.md"), person)
    second = account(passage(actor, "I received invoice INV-101.", "m7-second.md"), person)
    ref = account(passage(actor, 'See attachment "m7-delivery-packet.csv".', "m7-reference.md"))
    hidden = ingest(actor, b"date,note\n2026-04-04,unshared fixture\n", "m7-delivery-packet.csv", code="C2")
    paid = payment(actor, client, "m7-statement.csv", "50", description="Synthetic payment INV-101")
    account(paid.anchor)
    candidate, = receipt_review.candidates(case, actor)
    suggestion, created = suggestions.propose(case, actor, candidate, origin="rule", rule="invoice_receipt")
    assert created
    kind, task, _, _ = suggestion_accept.accept(suggestion, actor)
    assert kind == "task"

    invoice = invoice_anchor(actor, reference="INV-101")
    original = ingest(actor, _pdf([SHARED, "Payment was due on 2026-10-21 for CAD 125.00.",
                                   "This paragraph was later removed.", REPEATED]), "m7-original.pdf")
    amended = ingest(actor, _pdf([SHARED, "Payment was due on 2026-10-22 for CAD 150.00.",
                                  REPEATED, REPEATED]), "m7-amended.pdf")
    assert process(original).status == "ready"
    amended_run = process(amended)
    assert amended_run.status == "ready"

    return {
        "event": event.pk,
        "account": first.pk,
        "statements": [{"label": a.anchor.version.evidence_item.label, "anchor": a.anchor_id, "quote": a.wording}
                       for a in (first, second)],
        "payment": paid.pk,
        "payment_anchor": paid.anchor_id,
        "task": task,
        "reference_anchor": ref.anchor_id,
        "hidden_label": hidden.evidence_item.label,
        "invoice_anchor": invoice.pk,
        "original": original.evidence_item.label,
        "amended": amended.evidence_item.label,
        "amended_reading": amended_run.pk,
    }


Path(os.environ["M7_FIXTURE"]).write_text(json.dumps(seed()), encoding="utf-8")
