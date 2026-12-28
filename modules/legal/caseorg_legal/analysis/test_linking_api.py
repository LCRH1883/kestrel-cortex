"""The worksheet uses the same permitted targets for retrieval and navigation."""
from caseorg_core.documents.models import UseGrant

from .models import ElementProposition
from .test_suggestions import w  # noqa: F401


def test_brief_joins_once_through_two_memberships_and_respects_revocation(w):
    for element in (None, w["l1"]):
        ElementProposition.objects.create(claim=w["a1"], proposition=w["p1"], element=element,
                                          created_by=w["user"], review_status="reviewed")
    url = "/api/proceedings/X1/claims/A1/brief"
    brief = w["client"].get(url).json()
    assert [p["local_id"] for p in brief["evidence_targets"]] == ["P1"]
    assert [u["id"] for u in brief["evidence_uses"]] == [w["use_open"].pk]
    assert brief["evidence_uses"][0]["anchor_id"] == w["open"].pk
    UseGrant.objects.filter(acquisition=w["use_open"].acquisition).update(status=UseGrant.Status.REVOKED)
    assert w["client"].get(url).json()["evidence_uses"] == []


def test_selected_search_refuses_foreign_targets_and_unknown_options(w, settings):
    url = "/api/proceedings/X1/intelligence/find-evidence"
    client = w["client"]
    data = {"claim_local_id": "A1", "proposition_local_id": "P7"}
    assert client.post(url, data, format="json").status_code == 404
    assert client.post(url, {**data, "override": True}, format="json").status_code == 400
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"evidence-linking"}
    assert client.post(url, data, format="json").status_code == 503


def test_mixed_worksheet_keeps_located_facts_separate_and_requires_selection(w):
    from caseorg_core.cases.models import ClaimParagraph, PleadingParagraph, PleadingVersion

    for fact, kind in ((w["p1"], PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM),
                       (w["p2"], PleadingVersion.DocType.COUNTERCLAIM)):
        version = PleadingVersion.objects.create(
            proceeding=w["x1"], author=w["a1"].advanced_by, doc_type=kind, title=kind.label,
        )
        paragraph = PleadingParagraph.objects.create(version=version, label="7", order=1, text=fact.text)
        ClaimParagraph.objects.create(claim=w["a1"], paragraph=paragraph)
        fact.paragraph = paragraph
        fact.save(update_fields=["paragraph"])
        ElementProposition.objects.create(claim=w["a1"], proposition=fact, created_by=w["user"])
    brief = w["client"].get("/api/proceedings/X1/claims/A1/brief").json()
    assert brief["evidence_requires_fact"]
    assert {row["local_id"]: row["branch_label"] for row in brief["evidence_targets"]} == {
        "P1": "Main action", "P2": "Counterclaim",
    }
    assert len(brief["evidence_uses"]) == 2
    url = "/api/proceedings/X1/intelligence/find-evidence"
    data = {"claim_local_id": "A1"}
    assert w["client"].post(url, data, format="json").status_code == 404
    for fact in ("P1", "P2"):
        selected = w["client"].post(url, {**data, "proposition_local_id": fact}, format="json")
        assert selected.status_code == 200
