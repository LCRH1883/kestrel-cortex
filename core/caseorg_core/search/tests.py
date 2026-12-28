from unittest.mock import patch

import pytest
from django.db import connection

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts.testing import block, client_for, make_text_source, revoke, seed_evidence, setup_proceedings
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.search import service

SENTENCE = "The approval request is still pending."


@pytest.fixture
def user(db, monkeypatch):
    u = setup_proceedings(monkeypatch)
    seed_evidence(u)
    return u


@pytest.fixture
def client(user):
    return client_for(user)


def find(client, code, q, **params):
    resp = client.get(f"/api/proceedings/{code}/search", {"q": q, **params})
    assert resp.status_code == 200, resp.content
    return resp.json()


def passages(body):
    return [(r["label"], r["page"]) for r in body["results"] if r["kind"] == "evidence_passage"]


def test_shared_sentence_found_in_every_permitted_proceeding(client):
    for code in ("C1", "C2", "C3"):
        body = find(client, code, "still pending")
        hits = [r for r in body["results"] if r["kind"] == "evidence_passage"]
        assert ("EV-0042", 5) in passages(body), code
        hit = hits[0]
        assert hit["url"] == f"/c/{code}/read/EV-0042?v=1&page=5"
        assert hit["locator"]["kind"] == "pdf_page" and hit["locator"]["page"] == 5
        assert hit["match"] == ["keyword"]
        assert "binder_locations" in hit
        highlighted = [hit["excerpt"][s:e].lower() for s, e in hit["highlights"]]
        assert "still" in highlighted and "pending" in highlighted


def test_restricted_source_only_in_its_proceeding_without_leaks(client):
    c3 = find(client, "C3", "balcony membrane complaint")
    assert ("EV-0901", 1) in passages(c3)
    for code in ("C1", "C2"):
        for q in ("balcony membrane complaint", '"refer the complaint"', "EV-0901", "council minutes"):
            body = find(client, code, q)
            labels = {r.get("label") for r in body["results"]}
            assert "EV-0901" not in labels, (code, q)
            assert body["counts"].get("evidence_passage", 0) == 0
            assert "EV-0901" not in str(body["results"]) and "EV-0901" not in str(body["coverage"])
    # Coverage numbers are about this proceeding's own sources only.
    assert find(client, "C2", "x")["coverage"]["visible_versions"] == 1


def test_revoked_grant_removes_results_immediately(client):
    assert ("EV-0042", 5) in passages(find(client, "C2", "still pending"))
    revoke("EV-0042", "C2")
    body = find(client, "C2", "still pending")
    assert passages(body) == []
    assert find(client, "C2", "EV-0042")["results"] == []
    assert ("EV-0042", 5) in passages(find(client, "C1", "still pending")), "other grants unaffected"


def test_ocr_text_is_searchable(db, monkeypatch):
    u = setup_proceedings(monkeypatch)
    seed_evidence(u, ocr=True)
    body = find(client_for(u), "C1", "215 widgets")
    hits = [r for r in body["results"] if r["kind"] == "evidence_passage"]
    assert [(h["label"], h["page"]) for h in hits] == [("EV-0043", 2)]
    assert hits[0]["origin"] == "ocr" and hits[0]["origin_label"] == "OCR text"


def test_korean_substring_search(user, client):
    c1 = Proceeding.objects.get(code="C1")
    make_text_source(user, c1, "EV-0950", [
        "관리사무소 회의록 (합성 자료)\n승인요청은 아직 보류 중입니다.\n결정은 다음 회의로 연기되었습니다.",
    ])
    for q in ("보류", "승인요청", "아직 보류", "회의록"):
        body = find(client, "C1", q)
        assert ("EV-0950", 1) in passages(body), q
        hit = next(r for r in body["results"] if r["kind"] == "evidence_passage")
        assert hit["highlights"], q
    # "승인" is only part of the word "승인요청은": substring search still finds it.
    assert ("EV-0950", 1) in passages(find(client, "C1", "승인", mode="text"))
    assert passages(find(client, "C2", "보류")) == []


def test_edited_note_is_searchable_by_new_words(user, client):
    anchor = draft_services.ensure_block_anchor(block=block("EV-0042", 5), quote=SENTENCE, user=user)
    doc = client.post("/api/proceedings/C1/drafts/from-source", {"anchor_ids": [anchor.id]}, format="json").json()
    assert not [r for r in find(client, "C1", "marmalade")["results"] if r["kind"] == "draft"]
    saved = client.put(
        f"/api/proceedings/C1/drafts/{doc['id']}/content",
        {"content": doc["content"] + "\nAsk about the marmalade invoice.\n", "parent_revision": 1,
         "idempotency_key": "search-key-01"},
        format="json",
    )
    assert saved.status_code == 200
    hits = [r for r in find(client, "C1", "marmalade")["results"] if r["kind"] == "draft"]
    assert [h["id"] for h in hits] == [doc["id"]]
    assert hits[0]["url"] == f"/c/C1/drafts/{doc['id']}" and hits[0]["head_revision"] == 2
    # Private notes can be left out, and they never show in another proceeding.
    assert not [r for r in find(client, "C1", "marmalade", include_notes="0")["results"] if r["kind"] == "draft"]
    assert find(client, "C2", "marmalade")["results"] == []


def test_claim_id_exact_hit(client):
    body = find(client, "C1", "A12")
    top = body["results"][0]
    assert top["kind"] == "claim" and top["local_id"] == "A12" and top["match"] == ["exact_label"]
    assert top["url"] == "/c/C1/claims/A12"
    assert find(client, "C1", "c1-a12")["results"][0]["local_id"] == "A12"
    assert not [r for r in find(client, "C1", "C2-A12")["results"] if r["kind"] == "claim"]
    exact = find(client, "C1", "A12", mode="exact")
    assert exact["effective_modes"] == ["exact"]


def test_quoted_literal_returns_only_exact_matches(client):
    quoted = find(client, "C1", f'"{SENTENCE[:-1]}"')
    assert quoted["effective_modes"] == ["exact", "literal"]
    [hit] = [r for r in quoted["results"] if r["kind"] == "evidence_passage"]
    assert hit["match"] == ["literal"] and hit["quote"] == SENTENCE[:-1]
    s, e = hit["locator"]["start"], hit["locator"]["end"]
    assert block("EV-0042", 5).text[s:e] == SENTENCE[:-1]
    # Same words, different order: keyword search finds it, literal does not.
    assert passages(find(client, "C1", '"request is pending"')) == []
    assert passages(find(client, "C1", "request is pending", mode="literal")) == []
    assert ("EV-0042", 5) in passages(find(client, "C1", "request pending", mode="text"))


def test_case_search_checks_versions_in_bulk_without_combining_grants(db, monkeypatch):
    user = setup_proceedings(monkeypatch)
    case = Proceeding.objects.get(code="C1")
    copies = [make_text_source(user, case, f"EV-{n:04d}", ["Statement"]) for n in range(10, 22)]
    # The case has access to both this item and these bytes, but never together.
    hidden = DocumentVersion.objects.create(
        evidence_item=copies[0].evidence_item, number=2, parent=copies[0], blob=copies[1].blob,
        original_name="unavailable.pdf", kind=DocumentVersion.Kind.PDF, created_by=user,
    )
    with patch.object(service.scope, "all_visible_versions", wraps=service.scope.all_visible_versions) as bulk:
        visible = service.Scope.build(case)
    bulk.assert_called_once_with(case)
    assert set(visible.versions) == {v.id for v in copies}
    assert hidden.id not in visible.versions and visible.coverage["visible_versions"] == len(copies)
    revoke(copies[-1].evidence_item.label, "C1")
    assert set(service.Scope.build(case).versions) == {v.id for v in copies[:-1]}


def test_only_newest_ready_run_is_searched(user, client):
    run = ExtractionRun.objects.get(version__evidence_item__label="EV-0042",
                                    version__evidence_item__proceeding__code="C1")
    newer = ExtractionRun.objects.create(version=run.version, generation=2, profile="test",
                                         status=ExtractionRun.Status.READY, page_count=1)
    newer.blocks.create(order=1, page=1, origin="embedded", text="Rewritten text only.",
                        search_text="rewritten text only.", words=[])
    assert passages(find(client, "C1", "still pending")) == []
    assert ("EV-0042", 1) in passages(find(client, "C1", "rewritten"))
    # A pending newer run doesn't hide the READY one, and shows as processing.
    newer.status = ExtractionRun.Status.PENDING
    newer.save()
    body = find(client, "C1", "still pending")
    assert ("EV-0042", 5) in passages(body)
    # (EV-0043's OCR run is left pending by the fixture, so it counts too.)
    assert body["coverage"]["processing_labels"] == ["EV-0042", "EV-0043"]


def test_service_is_callable_directly_and_paginates(user):
    c1 = Proceeding.objects.get(code="C1")
    everything = service.search(user, c1, "pending", mode="text", limit=100)
    assert everything["total"] >= 2
    first = service.search(user, c1, "pending", mode="text", limit=1)
    second = service.search(user, c1, "pending", mode="text", limit=1, offset=1)
    assert first["has_more"] and first["results"][0]["key"] != second["results"][0]["key"]
    only = service.search(user, c1, "pending", mode="text", kinds=["evidence_passage"])
    assert {r["kind"] for r in only["results"]} == {"evidence_passage"}


def test_fulltext_query_can_use_gin_index(user):
    with connection.cursor() as cur:
        cur.execute("SELECT indexname FROM pg_indexes WHERE indexname LIKE 'search_%%_fts'")
        assert {r[0] for r in cur.fetchall()} == {"search_sourceblock_fts", "search_workingrevision_fts"}
        cur.execute("SET enable_seqscan = off")
        cur.execute(
            f"EXPLAIN SELECT id FROM extraction_sourceblock WHERE {service.TSV_BLOCK} @@ "
            "websearch_to_tsquery('simple'::regconfig, 'pending')"
        )
        plan = "\n".join(r[0] for r in cur.fetchall())
        cur.execute("SET enable_seqscan = on")
    assert "search_sourceblock_fts" in plan, plan


# ------------------------------------------------------------------ provider registry


def test_registered_provider_hits_are_merged_and_scoped_by_provider(client, user):
    from caseorg_core.search import providers

    calls = []

    def fake(*, user, proceeding, query, normalized, limit):
        calls.append((proceeding.code, query, normalized, limit))
        if proceeding.code != "C1":
            return []
        return [{"kind": "authority", "id": 7, "title": "Smith v Jones", "snippet": "pending approval", "url": "/c/C1/authorities/7", "score": 0.5}]

    def broken(**kwargs):
        raise RuntimeError("boom")

    providers.register("authority", fake)
    providers.register("chronology", broken)
    try:
        body = find(client, "C1", "still pending")
        hit = next(r for r in body["results"] if r["kind"] == "authority")
        assert hit["key"] == "authority:7" and hit["url"] == "/c/C1/authorities/7"
        assert hit["excerpt"] == "pending approval" and hit["match"] == ["keyword"]
        assert body["counts"]["authority"] == 1 and body["provider_errors"] == ["chronology"]
        assert calls[-1][0] == "C1" and calls[-1][2] == "still pending"
        # kinds filter selects only the provider kind
        only = find(client, "C1", "still pending", kinds="authority")
        assert {r["kind"] for r in only["results"]} == {"authority"}
        assert [r for r in find(client, "C2", "still pending")["results"] if r["kind"] == "authority"] == []
    finally:
        providers.unregister("authority")
        providers.unregister("chronology")


def test_docx_section_hit_uses_page_hint(user, client):
    from caseorg_core.documents.models import DocumentVersion
    from caseorg_core.extraction.models import ExtractionRun, SourceBlock
    from caseorg_core.extraction.pdf import normalize_for_search

    v = DocumentVersion.objects.get(evidence_item__proceeding__code="C1", evidence_item__label="EV-0042", number=1)
    run = ExtractionRun.objects.filter(version=v, status=ExtractionRun.Status.READY).order_by("-generation").first()
    b = SourceBlock.objects.create(
        run=run, order=99, page=None, page_hint=4, block_key="p99", block_type="paragraph",
        origin=SourceBlock.Origin.EMBEDDED,
        text="Unique docx section phrase zyxwvut.",
        search_text=normalize_for_search("Unique docx section phrase zyxwvut."),
    )
    body = find(client, "C1", "zyxwvut")
    hit = next(r for r in body["results"] if r["key"] == f"block:{b.id}")
    assert hit["page"] == 4
    assert hit["locator"]["page"] == 4
    assert hit["url"].endswith("?v=1&page=4")


def test_literal_ocr_wrap_retains_verbatim_quote_and_scope(user, client):
    from caseorg_core.citations.testing import make_source

    case = Proceeding.objects.get(code="C1")
    phrase = "new na-\n\ntion with writ‐\nten notes"
    _, version, _ = make_source(user, case, "EV-0947", [("See " + phrase + ".", "ocr"),
                                       ("new na- tion with written notes", "ocr"),
                                       ("new na-\ntion with written notes", "embedded")])
    for block in version.extraction_runs.get().blocks.all():
        block.search_text = service.normalize_for_search(block.text)
        block.save(update_fields=["search_text"])
    q = "new nation with written notes"
    result = find(client, "C1", q, mode="literal")
    assert passages(result) == [("EV-0947", 1)]
    assert next(r for r in result["results"] if r["kind"] == "evidence_passage")["quote"] == phrase
    assert not passages(find(client, "C2", q, mode="literal"))
    assert not service._wrapped_spans("USD 12-\n34", service.literal_pattern("1234"))
