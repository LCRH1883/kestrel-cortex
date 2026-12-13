"""Case history and private export must survive reprocessing and fail closed on access changes."""

import csv
import io

import pytest

from caseorg_core.audit.models import AuditEvent
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.csv_export import text_cell
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.fixtures import statement_pdf, statement_xlsx
from caseorg_core.extraction.jobs import queue_extraction
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.review import policy

from . import api_transactions as api
from .document_models import DocumentJob, DocumentRow, TransactionDecision
from .services.document_jobs import execute
from .test_document_jobs import CSV, start

URL = "/api/proceedings/C1/intelligence/transactions"


def accepted(user, client, data=CSV, name="statement.csv", **overrides):
    source = ingest(user, data, name)
    process(source)
    url, items = start(client, source)
    execute(items.get().pk)
    row = client.get(url + "/results").json()["rows"][0]
    route = f"{url}/results/{row['id']}/review"
    response = client.post(route, {"action": "accept", "values": {**row["values"], **overrides}}, format="json")
    assert response.status_code == 200, response.content
    return source


def export(client, listing, **extra):
    return client.post(URL + "/csv", {"preview": listing["preview"], **extra}, format="json")


@pytest.mark.parametrize("action", ["accept", "reject", "needs_sources"])
def test_review_and_anchor_roll_back_when_activity_cannot_be_recorded(user, client, monkeypatch, action):
    source = ingest(user, CSV, "review-log.csv")
    process(source)
    url, items = start(client, source)
    execute(items.get().pk)
    row, = client.get(url + "/results").json()["rows"]
    endpoint = f"{url}/results/{row['id']}/review"
    body = {"action": action, "values": row["values"]}
    event = "analysis.documents_" + action
    original = api.audit.record

    def unavailable(actor, action, **kwargs):
        return None if action == event else original(actor, action, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(api.audit, "record", unavailable)
        failed = client.post(endpoint, body, format="json")
        assert failed.status_code == 503 and "No changes were saved" in failed.json()["detail"]
    assert not Anchor.objects.filter(version=source).exists()
    assert not TransactionDecision.objects.exists()
    assert not DocumentRow.objects.get(pk=row["id"]).needs_sources
    assert not AuditEvent.objects.filter(action=event).exists()
    saved = client.post(endpoint, body, format="json")
    assert saved.status_code == 200
    logged = AuditEvent.objects.get(action=event)
    item = items.get()
    assert logged.actor_label == user.get_username()
    key = {"decision": TransactionDecision.objects.get().pk} if action != "needs_sources" else {"row": row["id"]}
    assert logged.detail == {**key, "generation": 1, "reading": item.run_id, "version": source.pk, "rule": item.rule}
    if action != "needs_sources":
        assert saved.json()["reviewer"] == user.get_username()
        assert Anchor.objects.filter(version=source).count() == 1
        assert client.get(url + "/results").json()["rows"][0]["reviewer"] == user.get_username()


def test_failed_audit_never_returns_a_private_csv(user, client, monkeypatch):
    accepted(user, client)
    listing = client.get(URL).json()
    assert listing["rows"][0]["reviewer"] == user.get_username()
    with monkeypatch.context() as patch:
        patch.setattr(api.audit, "record", lambda *args, **kwargs: None)
        failed = export(client, listing)
        assert failed.status_code == 503 and "no-store" in failed["Cache-Control"]
        assert "Content-Disposition" not in failed and b"10.25" not in failed.content
    assert not AuditEvent.objects.filter(action="analysis.transactions_exported").exists()
    downloaded = export(client, listing)
    assert downloaded.status_code == 200
    assert user.get_username().encode() not in downloaded.content


@pytest.mark.parametrize("action", ["accept", "reject"])
def test_new_mapping_explains_changed_values_without_replacing_a_review(user, client, action):
    from .test_document_layouts import configured

    source = ingest(user, b"Date,Description,Debit,Credit,Currency\n03/04/2026,Travel,10.50,12.75,CAD\n", "date.csv")
    process(source)
    first = {"date_order": "dmy", "mapping": {"date": 0, "description": 1, "debit": 2, "currency": 4}}
    url, _, _ = configured(client, source, first)
    row, = client.get(url + "/results").json()["rows"]
    values = {**row["values"], "description": "Reviewer correction"}
    reviewed = client.post(f"{url}/results/{row['id']}/review", {"action": action, "values": values}, format="json")
    assert reviewed.status_code == 200
    assert reviewed.json()["proposal_changes"] == {}  # The reviewer's own edits are not a layout change.
    queue_extraction(source)
    process(source)
    second = {"date_order": "mdy", "mapping": {"date": 0, "description": 1, "credit": 3, "currency": 4}}
    url, _, _ = configured(client, source, second)
    changed, = client.get(url + "/results").json()["rows"]
    assert changed["original"] == row["values"]
    assert changed["proposal_changes"] == {"date": "2026-03-04", "amount": "12.75", "column": 3, "direction": "credit"}
    assert changed["anchor"] == reviewed.json()["anchor"]
    assert changed["status"] == reviewed.json()["status"] and changed["warnings"]
    assert client.post(f"{url}/results/{changed['id']}/review", {"action": "reject"}, format="json").status_code == 409
    assert TransactionDecision.objects.count() == 1
    if action == "accept":
        accepted_row, = client.get(URL).json()["rows"]
        assert accepted_row["description"] == "Reviewer correction"
        assert accepted_row["date"] == "2026-04-03" and accepted_row["quote"] == "10.50"
        assert accepted_row["generation"] == 1 and accepted_row["amount"] == "10.5000"
    else:
        assert not client.get(URL).json()["rows"]


def test_rows_with_reviewed_hidden_cells_require_confirmation_and_keep_the_export_warning(user, client):
    from caseorg_core.extraction.test_workbook_review import apply

    version = ingest(user, statement_xlsx(), "hidden-row.xlsx")
    assert process(version).status == "ready"
    apply(client, version, ["rows"])
    assert process(version).status == "ready"
    url, items = start(client, version)
    execute(items.get().pk)
    rows = client.get(url + "/results").json()["rows"]
    row, = [r for r in rows if r["locator"] == "s1:r4"]
    assert row["requires_check"] and any("hidden" in warning for warning in row["warnings"])
    assert not rows[0]["requires_check"]
    endpoint = f"{url}/results/{row['id']}/review"
    payload = {"action": "accept", "values": {**row["values"], "currency": "CAD"}}
    assert client.post(endpoint, payload, format="json").status_code == 400
    payload["values"]["confirmed"] = True
    assert client.post(endpoint, payload, format="json").status_code == 200
    apply(client, version, [])
    assert process(version).status == "ready"
    listing = client.get(URL).json()
    accepted_row, = listing["rows"]
    assert "Includes hidden workbook cells" in accepted_row["flags"]
    assert accepted_row["generation"] == 2
    download = export(client, listing)
    assert download.status_code == 200 and b"Includes hidden workbook cells" in download.content


def csv_rows(response):
    assert response.status_code == 200, response.content
    assert "no-store" in response["Cache-Control"] and "attachment" in response["Content-Disposition"]
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"), newline="")))


def test_case_history_survives_loss_of_local_jobs_and_old_generation(user, client, monkeypatch):
    version = accepted(user, client, account="00009", balance="-42.5000")
    original = version.extraction_runs.get()
    queue_extraction(version)
    process(version)
    accepted(user, client, statement_pdf(), "monthly.pdf", currency="USD")
    accepted(user, client, statement_xlsx(), "activity.xlsx")
    DocumentJob.objects.all().delete()
    monkeypatch.setattr(api, "PAGE", 2)
    first = client.get(URL).json()
    assert first["totals"] == [
        {"currency": "CAD", "count": 2, "credits": "10.2500", "debits": "10.2500"},
        {"currency": "USD", "count": 1, "credits": "500.0000", "debits": "0.0000"},
    ]
    assert [r["position"] for r in first["rows"]] == ["거래!C2", "PDF p. 1"]
    second = client.get(URL, {"before": first["next"]}).json()
    assert second["next"] is None and second["count"] == 3
    row, = second["rows"]
    assert row["position"] == "CSV!D2 (lines 2–3)" and row["generation"] == original.generation
    assert row["quote"] == "10.25"
    assert client.get(f"/api/proceedings/C1/anchors/{row['anchor']}").json()["alignment"]["status"] == "resolved"
    assert len(csv_rows(export(client, second))) == 3
    single = client.get(URL, {"version": version.pk}).json()
    assert len(single["rows"]) == 1
    record, = csv_rows(export(client, single))
    assert record["account"] == "00009" and record["balance"] == "-42.5000"
    assert record["source_hash"] == version.blob.sha256
    assert record["description"] == "Item,\nsecond line"
    assert record["position"] == row["position"]
    events = AuditEvent.objects.filter(action="analysis.transactions_exported")
    assert events.count() == 2 and all("Item" not in str(event.detail) for event in events)


def test_untrusted_text_is_safe_in_export_only(user, client):
    text = '=SUM(2, 3)\n"quoted"'
    accepted(user, client, description=text, account="@other")
    listing = client.get(URL).json()
    assert listing["rows"][0]["description"] == text
    row, = csv_rows(export(client, listing))
    assert row["description"] == "'" + text and row["account"] == "'@other"
    assert row["amount"] == "10.2500"
    assert TransactionDecision.objects.get().description == text


@pytest.mark.parametrize("raw", ["+1", "-1", "=2", "@x", " \nvalue", "\t1", "\ufeff ＋1", "\u200b=2"])
def test_formula_prefixes(raw):
    assert text_cell(raw) == "'" + raw


@pytest.mark.parametrize("value", ["=1+2", "-1+2", "NaN", "Infinity", "0.00001", [], None])
def test_invalid_balance_in_stored_metadata_is_never_written_to_csv(value):
    with pytest.raises(api.Changed):
        api._balance(value)


def test_private_export_size_limits(user, client, monkeypatch):
    accepted(user, client)
    listing = client.get(URL).json()
    monkeypatch.setattr(api, "MAX_BYTES", 10)
    assert export(client, listing).status_code == 400
    monkeypatch.setattr(api, "MAX_EXPORT", 0)
    assert client.get(URL).json()["preview"] is None
    assert export(client, listing).status_code == 409
    assert not AuditEvent.objects.filter(action="analysis.transactions_exported").exists()


def test_private_export_checks_preview_source_policy_and_case(user, client, monkeypatch):
    version = accepted(user, client)
    listing = client.get(URL).json()
    other = URL.replace("/C1/", "/C2/")
    assert client.get(other).json()["count"] == 0
    assert client.post(other + "/csv", {"preview": listing["preview"]}, format="json").status_code == 404
    assert export(client, listing, destination="export_shared").status_code == 400
    assert export(client, {"preview": listing["preview"] + "bad"}).status_code == 409
    real = policy.decide
    with monkeypatch.context() as denied:
        denied.setattr(policy, "decide", lambda *a, **kw: policy.Decision(False, "sealed")
                       if kw.get("destination") == policy.EXPORT_PRIVATE else real(*a, **kw))
        assert export(client, listing).status_code == 404
    UseGrant.objects.filter(acquisition__evidence_item=version.evidence_item).update(status="revoked")
    assert client.get(URL).json()["rows"] == []
    assert export(client, listing).status_code == 409


def test_preview_cannot_sign_more_rows_than_shown_in_totals(user, client, monkeypatch):
    accepted(user, client)
    later = accepted(user, client, CSV.replace(b"10.25", b"20.25"), "later.csv")
    grants = UseGrant.objects.filter(acquisition__blob=later.blob)
    grants.update(status=UseGrant.Status.REVOKED)
    signature = api._signature

    def approve_during_preview(query, expected_count):
        grants.update(status=UseGrant.Status.APPROVED)
        return signature(query, expected_count)

    with monkeypatch.context() as race:
        race.setattr(api, "_signature", approve_during_preview)
        assert client.get(URL).status_code == 409
    listing = client.get(URL).json()
    assert listing["count"] == len(csv_rows(export(client, listing))) == 2


def test_changed_approval_set_or_citation_aborts_download(user, client):
    accepted(user, client)
    listing = client.get(URL).json()
    accepted(user, client, statement_pdf(), "other.pdf", currency="CAD")
    assert export(client, listing).status_code == 409
    listing = client.get(URL).json()
    anchor = TransactionDecision.objects.first().anchor
    anchor.run.blocks.filter(pk=anchor.segments[0]["block_id"]).update(text="changed")
    assert export(client, listing).status_code == 409
    assert client.get(URL).status_code == 409
    assert not AuditEvent.objects.filter(action="analysis.transactions_exported").exists()
