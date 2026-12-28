"""Synthetic local embedding service and reindex access regressions."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.extraction.tests import client, user  # noqa: F401
from caseorg_core.review import policy

from .models import AiProfile, PassageEmbedding, Snippet
from .services import embeddings, local_embeddings

URL = "/api/proceedings/C1/ai/reindex-embeddings"


def _profile(base="http://127.0.0.1:11434", **fields):
    return AiProfile(**{
        "name": "Synthetic", "kind": "local_ollama", "embedding_base_url": base,
        "supports_embeddings": True, "embedding_model_id": "test-embed", **fields,
    })


@pytest.mark.parametrize("fields", [
    {"enabled": False}, {"supports_embeddings": False}, {"kind": "openai"},
    {"destination": "hosted_ai"}, {"embedding_model_id": "test:cloud"},
    {"embedding_model_id": "test-cloud:latest"}, {"embedding_model_id": embeddings.HASH_MODEL_ID},
    {"embedding_base_url": "http://localhost:0"}, {"embedding_base_url": "http://[::1]other.test"},
    {"embedding_base_url": "http://127.0.0.1:80@remote.invalid"},
    {"embedding_base_url": "https://localhost\n/path"}, {"embedding_base_url": "http://localhost:8080?x=1"},
])
def test_embedding_transport_refuses_unsafe_profiles(fields):
    profile = _profile(**fields)
    with patch.object(local_embeddings.client, "HTTPConnection") as connect:
        assert not embeddings.local_embedding_profile(profile)
        assert embeddings._remote_embed("offline", profile) is None
        assert embeddings.embed_text("offline", profile)[1] == embeddings.HASH_MODEL_ID
        connect.assert_not_called()


@pytest.fixture
def recording_endpoint(monkeypatch):
    calls, responses = [], []

    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            status, data = responses.pop(0)
            self.send_response(status)
            if status == 307:
                self.send_header("Location", "/new-location")
            self.end_headers()
            self.wfile.write(data)

    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("no_proxy", "")
    with HTTPServer(("127.0.0.1", 0), Server) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://localhost:{server.server_port}", calls, responses
        finally:
            server.shutdown()
            thread.join()


def test_loopback_transport_ignores_proxies_redirects_and_bad_vectors(recording_endpoint):
    url, calls, responses = recording_endpoint
    responses.append((200, b'{"embedding":[0.5,-1]}'))
    assert embeddings.embed_text("local", _profile(url)) == ([0.5, -1.0], "test-embed")
    assert calls[-1] == ("/api/embeddings", {"model": "test-embed", "prompt": "local"})
    compatible = _profile(url + "/v1/", kind="openai_compatible")
    responses.append((200, b'{"data":[{"embedding":[1,2]}]}'))
    assert embeddings.embed_text("query", compatible) == ([1.0, 2.0], "test-embed")
    assert calls[-1] == ("/v1/embeddings", {"model": "test-embed", "input": "query"})
    for bad in [
        b"invalid", b"[]", b'{"data":[null]}', b'{"embedding":[true]}',
        b'{"embedding":[NaN]}', b'{"embedding":[1e500]}', b'{"embedding":[0,0]}',
        b'{"embedding":["1"]}', b'{"embedding":[1]}' + b" " * local_embeddings.MAX_RESPONSE_BYTES,
    ]:
        responses.append((200, bad))
        assert embeddings.embed_text("query", compatible)[1] == embeddings.HASH_MODEL_ID
    responses.append((307, b""))
    assert embeddings.embed_text("query", compatible)[1] == embeddings.HASH_MODEL_ID
    assert all(path != "/new-location" for path, _ in calls)


def test_recording_endpoint_receives_only_permitted_passages(user, client, recording_endpoint):
    url, calls, responses = recording_endpoint
    profile = _profile(url)
    profile.save()
    proceeding = Proceeding.objects.get(code="C1")
    _, version, _ = make_source(user, proceeding, "EV-9991", [("visible", "embedded"), ("held", "embedded")])
    _, _, revoked = make_source(user, proceeding, "EV-9992", [("revoked", "embedded")])
    UseGrant.objects.filter(acquisition=revoked).update(status=UseGrant.Status.REVOKED)
    make_source(user, Proceeding.objects.get(code="C2"), "EV-9993", [("another case", "embedded")])
    blocked = version.extraction_runs.get().blocks.get(page=2)
    body = {"profile_id": profile.pk}
    responses.append((200, b'{"embedding":[1,2]}'))
    with patch.object(policy, "blocked_blocks", return_value={blocked.pk}):
        reply = client.post(URL, body, format="json")
        assert reply.json()["model_counts"] == {"test-embed": 1}
        assert all(hit["block_id"] != blocked.pk for hit in embeddings.hybrid_retrieve(user, proceeding, "held"))
    profile.enabled = False
    profile.save()
    assert client.post(URL, body, format="json").status_code == 400
    assert calls == [("/api/embeddings", {"model": "test-embed", "prompt": "visible"})]


def test_invalid_inputs_fail_before_read(client, user):
    with patch.object(embeddings.ai_scope, "permitted_version_ids") as read:
        for body in [[], {"profile": 1}, {"profile_id": 0}, {"profile_id": "bad"}, {"profile_id": 2**70}]:
            assert client.post(URL, body, format="json").status_code == 400
        with pytest.raises(ValueError):
            embeddings.reindex_proceeding_embeddings(user, Proceeding.objects.get(code="C1"),
                                                     destination=policy.REVIEW)
        stale = _profile()
        stale.save()
        AiProfile.objects.filter(pk=stale.pk).update(enabled=False)
        with pytest.raises(embeddings.InvalidEmbeddingProfile):
            embeddings.reindex_proceeding_embeddings(user, Proceeding.objects.get(code="C1"), stale)
        read.assert_not_called()


def test_reindex_mixed_results_then_explicit_offline(client, user):
    profile = _profile()
    profile.save()
    assert client.get("/api/ai/profiles").json()[0]["can_reindex"]
    proceeding = Proceeding.objects.get(code="C1")
    _, version, _ = make_source(user, proceeding, "EV-9991", [("test", "embedded")] * 4)
    offline = embeddings.upsert_block_embedding(version.extraction_runs.get().blocks.first())
    assert offline.model_id == embeddings.HASH_MODEL_ID
    with patch.object(embeddings, "_remote_embed", side_effect=[([1, 2], "test-embed"), None]) as send:
        reply = client.post(URL, {"profile_id": profile.pk}, format="json")
        assert reply.status_code == 200, reply.content
        result = reply.json()
        assert result["model_id"] == "mixed"
        assert result["model_counts"] == {"test-embed": 1, embeddings.HASH_MODEL_ID: 3}
        assert result["fallback_count"] == 3
        assert send.call_count == 2
        offline = client.post(URL, {"profile_id": None}, format="json").json()
        assert offline["model_counts"] == {embeddings.HASH_MODEL_ID: 4}
        assert offline["fallback_count"] == 0
        assert send.call_count == 2
    assert PassageEmbedding.objects.filter(model_id=embeddings.HASH_MODEL_ID).count() == 4


def test_reindex_discards_in_flight_results_after_revocation(user):
    profile = _profile()
    profile.save()
    proceeding = Proceeding.objects.get(code="C1")
    _, _, acquisition = make_source(user, proceeding, "EV-9991", [("test", "embedded")] * 2)

    def revoke(*args):
        UseGrant.objects.filter(acquisition=acquisition).update(status=UseGrant.Status.REVOKED)
        return [1, 2], "test-embed"

    with patch.object(embeddings, "_remote_embed", side_effect=revoke) as send:
        result = embeddings.reindex_proceeding_embeddings(user, proceeding, profile)
        assert result["blocks_indexed"] == 0
        assert send.call_count == 1
    assert not PassageEmbedding.objects.exists()


def test_reindex_discards_changed_snippet(user, client):
    profile = _profile()
    profile.save()
    proceeding = Proceeding.objects.get(code="C1")
    make_source(user, proceeding, "EV-9991", [("test", "embedded")])
    anchor = client.post("/api/proceedings/C1/anchors", {
        "label": "EV-9991", "version": 1, "page": 1, "start": 0, "end": 4,
    }, format="json").json()
    snippet = client.post("/api/proceedings/C1/snippets", {
        "anchor_ids": [anchor["id"]], "explanation": "test explanation",
    }, format="json").json()
    Snippet.objects.filter(pk=snippet["id"]).update(status=Snippet.Status.APPROVED)

    def withdraw(text, profile):
        if "explanation" in text:
            Snippet.objects.filter(pk=snippet["id"]).update(status=Snippet.Status.REJECTED)
        return [1, 2], "test-embed"

    with patch.object(embeddings, "_remote_embed", side_effect=withdraw) as send:
        result = embeddings.reindex_proceeding_embeddings(user, proceeding, profile)
        assert send.call_count == 2
        assert result["snippets_indexed"] == 0
    assert not PassageEmbedding.objects.filter(snippet_id=snippet["id"], model_id="test-embed").exists()


def test_partial_anchor_set_cannot_expose_retained_quote(user, client):
    proceeding = Proceeding.objects.get(code="C1")
    anchors = []
    for label, text in [("EV-9991", "first"), ("EV-9992", "sensitive")]:
        make_source(user, proceeding, label, [(text, "embedded")])
        anchor = client.post("/api/proceedings/C1/anchors", {
            "label": label, "version": 1, "page": 1, "start": 0, "end": len(text),
        }, format="json").json()
        anchors.append(anchor["id"])
    created = client.post("/api/proceedings/C1/snippets", {"anchor_ids": anchors}, format="json").json()
    snippet = Snippet.objects.get(pk=created["id"])
    snippet.status = Snippet.Status.APPROVED
    snippet.save(update_fields=["status"])
    assert embeddings.ai_scope.is_snippet_allowed(user, snippet, proceeding)
    from .services.answer_sources import citations

    passages = [hit for hit in embeddings.hybrid_retrieve(user, proceeding, "first") if hit["kind"] == "approved_snippet"]
    recorded = citations("First [EV-9991 v1 p.1]", passages)
    assert set(anchors) == {c["anchor_id"] for c in recorded}
    assert [c["anchor_id"] for c in recorded if c["cited"]] == anchors[:1]
    snippet.snippet_anchors.filter(order=1).delete()
    assert not embeddings.ai_scope.is_snippet_allowed(user, snippet, proceeding)
    assert not client.get("/api/proceedings/C1/snippets").json()
    assert embeddings.reindex_proceeding_embeddings(user, proceeding)["snippets_indexed"] == 0
    hits = embeddings.hybrid_retrieve(user, proceeding, "first")
    assert all(hit["kind"] != "approved_snippet" for hit in hits)


@pytest.mark.parametrize("change", ["revoke", "hold", "replace"])
def test_retrieval_rechecks_ranked_blocks_after_a_change_during_scoring(user, change):
    proceeding = Proceeding.objects.get(code="C1")
    _, version, acquisition = make_source(user, proceeding, "EV-9991", [("report restricted", "embedded")])
    make_source(user, proceeding, "EV-9992", [("report visible", "embedded")])
    original = embeddings._keyword_score
    held = set()

    def score(query, tokens, text):
        if "restricted" in text:
            if change == "revoke":
                UseGrant.objects.filter(acquisition=acquisition).update(status=UseGrant.Status.REVOKED)
            elif change == "hold":
                held.add(version.extraction_runs.get().blocks.get().pk)
            else:
                ExtractionRun.objects.create(version=version, generation=2, status="ready", profile="test")
        return original(query, tokens, text)

    with patch.object(embeddings, "_keyword_score", side_effect=score), patch.object(
        policy, "blocked_blocks", side_effect=lambda *args: held.copy(),
    ):
        result = embeddings.hybrid_retrieve(user, proceeding, "report", destination=policy.HOSTED_AI)
    assert [hit["label"] for hit in result] == ["EV-9992"]


@pytest.mark.parametrize("change", ["reject", "edit"])
def test_retrieval_drops_a_snippet_changed_during_ranking(user, client, change):
    proceeding = Proceeding.objects.get(code="C1")
    make_source(user, proceeding, "EV-9991", [("report", "embedded")])
    anchor = client.post("/api/proceedings/C1/anchors", {
        "label": "EV-9991", "version": 1, "page": 1, "start": 0, "end": 6,
    }, format="json").json()
    created = client.post("/api/proceedings/C1/snippets", {
        "anchor_ids": [anchor["id"]], "explanation": "report detail",
    }, format="json").json()
    snippets = Snippet.objects.filter(pk=created["id"])
    snippets.update(status=Snippet.Status.APPROVED)
    original = embeddings._keyword_score

    def score(query, tokens, text):
        if "detail" in text:
            if change == "reject":
                snippets.update(status=Snippet.Status.REJECTED)
            else:
                snippets.update(explanation="updated")
        return original(query, tokens, text)

    with patch.object(embeddings, "_keyword_score", side_effect=score):
        result = embeddings.hybrid_retrieve(user, proceeding, "report")
    assert [hit["kind"] for hit in result] == ["evidence_passage"]


def test_retrieval_keeps_the_same_tie_order_across_batches(user):
    proceeding = Proceeding.objects.get(code="C1")
    _, version, _ = make_source(user, proceeding, "EV-9991", [("report", "embedded")] * 103)
    ids = version.extraction_runs.get().blocks.values_list("pk", flat=True)
    wanted = sorted(f"block:{pk}" for pk in ids)[:7]
    with patch.object(embeddings.ai_scope, "filter_ranked_passages",
                      wraps=embeddings.ai_scope.filter_ranked_passages) as recheck:
        assert embeddings.hybrid_retrieve(user, proceeding, "report", limit=0) == []
        recheck.assert_not_called()
        hits = embeddings.hybrid_retrieve(user, proceeding, "report", limit=7)
    assert len(recheck.call_args.args[2]) == 7
    assert [hit["passage_id"] for hit in hits] == wanted


def test_chat_uses_loopback_without_proxy_or_redirect(recording_endpoint):
    from .services import providers

    url, calls, responses = recording_endpoint
    profile = AiProfile(kind="local_ollama", base_url=url, model_id="synthetic")
    responses.append((307, b""))
    with pytest.raises(providers.ProviderError):
        providers.LocalCompatibleAdapter().complete(profile, "system", "test", max_tokens=8)
    assert [path for path, _ in calls] == ["/api/chat"]


def test_late_keyword_and_selection_query_cost(user, django_assert_max_num_queries):
    proceeding = Proceeding.objects.get(code="C1")
    text = "Background. " * 300 + "Witnesses reported thunder."
    make_source(user, proceeding, "EV-9900", [(text, "embedded")])
    for n in range(10):
        make_source(user, proceeding, f"EV-98{n:02d}", [("Other", "embedded")])
    with django_assert_max_num_queries(24):
        hits = embeddings.hybrid_retrieve(user, proceeding, "thunder", labels=["EV-9900"])
    assert len(hits) == 1 and "thunder" in hits[0]["quote"]
    assert text[hits[0]["offset"]:][:1200] == hits[0]["quote"]


def test_meaning_search_bulk_policy_skips_restricted_versions(user, django_assert_max_num_queries):
    from caseorg_core.review.models import Restriction
    from caseorg_core.search import semantic

    case = Proceeding.objects.get(code="C1")
    for n in range(6):
        item, _, _ = make_source(user, case, f"EV-91{n:02d}", [("Visible", "embedded")])
    Restriction.objects.create(item=item, category="private", audience="all", created_by=user)
    with django_assert_max_num_queries(12):
        result = semantic.ranked(user, case, None, block_ids=None, limit=5)
    assert result[1]["eligible"] == 5


def test_case_wide_shortlist_has_a_fixed_query_budget(user, django_assert_max_num_queries):
    case = Proceeding.objects.get(code="C1")
    for n in range(12):
        make_source(user, case, f"EV-92{n:02d}", [("Hearing notice", "embedded")])
    with django_assert_max_num_queries(12):
        hits = embeddings.hybrid_retrieve(user, case, "hearing", limit=8)
    assert len(hits) == 8
