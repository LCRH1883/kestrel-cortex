"""An amended pleading, compared, confirmed, relinked and undone: every link is moved, kept or listed."""

import pytest

from caseorg_core.cases.models import ClaimIssue, PleadingParagraph, PleadingVersion
from caseorg_core.drafts.models import NoteBlockLink, WorkingDocument
from caseorg_legal.analysis.models import ElementProposition, FactualProposition
from caseorg_legal.analysis.services.link_targets import read_claim_targets
from caseorg_legal.applications.models import Application, ApplicationRequest

from .amendment_match import similar_paragraphs
from .models import (
    DocumentClass, DocumentFamily, DocumentFamilyVersion, DocumentType, ParagraphAnchor, ParagraphClaimLink,
    ParagraphFactLink, ParagraphMapping, ResponseMatch, ReviewQueueItem,
)
from .tests import api_client, api_user, two_proceedings  # noqa: F401

pytestmark = pytest.mark.django_db

OLD = {
    "1": "The plaintiff is a supplier of roofing tiles based in Burnaby.",
    "2": "On March 3, 2024 the defendant ordered 400 pallets of slate tiles.",
    "3": "On March 9, 2024 the defendant agreed to pay a deposit of $12,500.",
    "4": "The plaintiff delivered the pallets on April 2, 2024 and the defendant refused to pay invoice 881.",
    "5": "The defendant told the plaintiff by telephone that the tiles were cracked.",
    "6": "The plaintiff also seeks damages for trespass to its storage yard.",
    "7": "The defendant acknowledged invoice 881 in writing on May 1, 2024.",
}
NEW = {
    "1": OLD["1"],
    # 2 and 3 joined
    "2": "On March 3, 2024 the defendant ordered 400 pallets of slate tiles, and on March 9, 2024 agreed to pay a "
         "deposit of $12,500.",
    # 4 split
    "3": "The plaintiff delivered the pallets on April 2, 2024.",
    "4": "The defendant refused to pay invoice 881.",
    # 5 reworded, 6 removed, 7 renumbered
    "5": "The defendant told the plaintiff by email, not by telephone, that some of the tiles were chipped.",
    "6": OLD["7"],
}


class Pleading:
    def __init__(self, case, user, respondent):
        self.case, self.user = case, user
        doc_type, _ = DocumentType.objects.get_or_create(
            code="nocc", defaults={"name": "Claim", "home_class": DocumentClass.PLEADINGS, "is_pleading": True})
        self.family = DocumentFamily.objects.create(
            proceeding=case, doc_type=doc_type, home_class=DocumentClass.PLEADINGS, display_label="Claim",
            created_by=user)
        legacy = PleadingVersion.objects.create(
            proceeding=case, author=respondent, doc_type=PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM, title="Claim",
            status=PleadingVersion.Status.FILED)
        self.v1 = DocumentFamilyVersion.objects.create(
            family=self.family, version_number=1, status="active", is_current=True, pleading_version=legacy,
            created_by=user)
        self.v2 = DocumentFamilyVersion.objects.create(
            family=self.family, version_number=2, status="proposed", role="amended", is_current=False,
            predecessor=self.v1, created_by=user)
        self.old, self.new, self.claims, self.facts = {}, {}, {}, {}
        for n, (label, text) in enumerate(OLD.items(), start=1):
            pp = PleadingParagraph.objects.create(version=legacy, label=label, text=text, order=n)
            self.old[label] = self._para(self.v1, label, text, n, pp)
            claim = ClaimIssue.objects.create(proceeding=case, local_id=f"A{label}", title=f"Claim {label}")
            fact = FactualProposition.objects.create(
                proceeding=case, local_id=f"P{label}", text=text, paragraph=pp, created_by=user)
            ElementProposition.objects.create(claim=claim, proposition=fact, created_by=user)
            ParagraphClaimLink.objects.create(paragraph=self.old[label], claim=claim, created_by=user)
            ResponseMatch.objects.create(
                source_paragraph=self.old[label], responding_party=respondent, reviewed_by=user,
                stance="admits" if label in "13" else "denies")
            self.claims[label], self.facts[label] = claim, fact
        for n, (label, text) in enumerate(NEW.items(), start=1):
            self.new[label] = self._para(self.v2, label, text, n)

    def _para(self, version, label, text, order, legacy=None):
        return ParagraphAnchor.objects.create(
            family_version=version, part="Part 1", label=label, text=text, order=order, pleading_paragraph=legacy,
            created_by=self.user)

    def url(self, rest=""):
        return f"/api/proceedings/{self.case.code}/documents/{self.family.id}/compare{rest}"

    def compare(self, api):
        res = api.get(self.url(f"?from_version_id={self.v1.id}&to_version_id={self.v2.id}"))
        assert res.status_code == 200, res.content
        return res.json()

    def confirm(self, api, rows, **extra):
        return api.post(self.url("/confirm"), {
            "from_version_id": self.v1.id, "to_version_id": self.v2.id, "mappings": rows, **extra}, format="json")

    def undo(self, api):
        return api.post(self.url("/undo"), {"from_version_id": self.v1.id, "to_version_id": self.v2.id}, format="json")

    def history(self):
        """Everything the earlier version holds; must never change."""
        return (
            sorted(ParagraphClaimLink.objects.filter(paragraph__family_version=self.v1).values_list(
                "paragraph_id", "claim_id", "role")),
            sorted(ResponseMatch.objects.filter(source_paragraph__family_version=self.v1).values_list(
                "source_paragraph_id", "responding_party_id", "stance", "basis_kind")),
            sorted(FactualProposition.objects.values_list("id", "paragraph_id", "text")),
        )


@pytest.fixture
def pleading(api_user, two_proceedings):  # noqa: F811
    case, _, _, respondent, _ = two_proceedings
    return Pleading(case, api_user, respondent)


def _row(m, **extra):
    return {k: m[k] for k in ("id", "old_paragraph_id", "new_paragraph_id", "kind", "carry_links", "summary")} | extra


def _everything(m):
    """A row with every link of the old paragraph ticked."""
    old = m["old_paragraph"]
    if old is None or m["new_paragraph_id"] is None:
        return _row(m)
    return _row(
        m, carry_claim_ids=[c["claim_id"] for c in old["claim_links"]],
        carry_fact_ids=[f["id"] for f in old["facts"]], carry_response_ids=[r["id"] for r in old["responses"]])


def _kinds(body):
    return {(m["old_paragraph"] and m["old_paragraph"]["label"], m["new_paragraph"] and m["new_paragraph"]["label"]):
            m["kind"] for m in body["mappings"]}


def test_joined_split_removed_reworded_and_renumbered_are_told_apart(pleading, api_client):  # noqa: F811
    body = pleading.compare(api_client)
    assert _kinds(body) == {
        ("1", "1"): "unchanged", ("2", "2"): "merged", ("3", "2"): "merged", ("4", "3"): "split", ("4", "4"): "split",
        ("5", "5"): "changed", ("6", None): "removed", ("7", "6"): "renumbered",
    }
    merged = [m for m in body["mappings"] if m["kind"] == "merged"]
    assert all(m["merged_from"] == ["¶ 2", "¶ 3"] and m["carry_links"] is False for m in merged)
    assert next(m for m in body["mappings"] if m["kind"] == "removed")["similar_new"] == []
    assert body["can_undo"] is False


def test_paragraphs_that_only_share_vocabulary_are_not_joined(api_user, pleading, api_client):  # noqa: F811
    ParagraphMapping.objects.all().delete()
    for version, rows in (
        (pleading.v1, {"20": "The defendant failed to pay invoice 1 dated May 1, 2024.",
                       "21": "The defendant failed to pay invoice 2 dated May 2, 2024."}),
        (pleading.v2, {"20": "The defendant failed to pay invoice 1 dated May 3, 2024."}),
    ):
        for n, (label, text) in enumerate(rows.items(), start=20):
            pleading._para(version, label, text, n)
    body = pleading.compare(api_client)
    kinds = _kinds(body)
    # The real split of 4 must not claim the look-alike 20 either.
    assert {new for (old, new), kind in kinds.items() if kind == "split"} == {"3", "4"}
    assert kinds[("20", "20")] == "changed" and kinds[("21", None)] == "removed"
    # The removed one is still pointed out as looking alike.
    removed = next(m for m in body["mappings"] if m["old_paragraph"] and m["old_paragraph"]["label"] == "21")
    assert [p["label"] for p in removed["similar_new"]] == ["Part 1 ¶ 20"]


def test_every_link_is_moved_kept_or_listed(pleading, api_client):  # noqa: F811
    before = pleading.history()
    body = pleading.compare(api_client)
    res = pleading.confirm(api_client, [_everything(m) for m in body["mappings"]])
    assert res.status_code == 200, res.content
    assert pleading.history() == before

    count = res.json()["propagation"]["accounting"]
    # Paragraph 6 is removed. 2 and 3 were answered differently, so neither answer fits the joined paragraph.
    assert count["claims"] == {"before": 7, "moved": 6, "history": 0, "withdrawn": 0, "unresolved": 1}
    assert count["facts"] == {"before": 7, "moved": 6, "history": 0, "withdrawn": 0, "unresolved": 1}
    assert count["responses"] == {"before": 7, "moved": 4, "history": 0, "withdrawn": 0, "unresolved": 3}

    joined = pleading.new["2"]
    assert set(joined.claim_links.values_list("claim__local_id", flat=True)) == {"A2", "A3"}
    assert set(joined.fact_links.values_list("proposition__local_id", flat=True)) == {"P2", "P3"}
    assert not joined.response_matches.exists()
    # Same wording keeps its basis; changed wording says nobody has reviewed the match.
    assert pleading.new["6"].response_matches.get().basis_kind == "express"
    assert pleading.new["5"].response_matches.get().basis_kind == "unreviewed"

    queue = api_client.get(f"/api/proceedings/{pleading.case.code}/review-queue").json()["items"]
    left = {i["title"]: i["left_behind"] for i in queue if i["category"] == "allegation"}
    removed = next(v for t, v in left.items() if "¶ 6 (Removed)" in t)
    assert [c["local_id"] for c in removed["claims"]] == ["A6"] and [f["local_id"] for f in removed["facts"]] == ["P6"]


def test_facts_keep_being_matched_once_the_amended_version_is_current(pleading, api_client):  # noqa: F811
    def current(label):
        target = read_claim_targets(pleading.case, claim_local_id=f"A{label}")
        return [(p["local_id"], p["paragraph"]["version_number"], p["paragraph"]["label"])
                for p in target["propositions"]]

    assert current("1") == [("P1", 1, "1")]
    body = pleading.compare(api_client)
    rows = [_row(m) if m["kind"] in ("unchanged", "renumbered") else _everything(m) for m in body["mappings"]]
    assert pleading.confirm(api_client, rows, activate_version=True).status_code == 200
    assert current("1") == [("P1", 2, "1")]  # unchanged: follows without being asked
    assert current("7") == [("P7", 2, "6")]
    assert current("2") == [("P2", 2, "2")]
    split = read_claim_targets(pleading.case, claim_local_id="A4")["propositions"][0]
    assert [p["label"] for p in split["paragraphs"]] == ["3", "4"]


def test_unticked_links_are_taken_back_but_hand_made_ones_stay(pleading, api_client):  # noqa: F811
    by_hand = ParagraphClaimLink.objects.create(
        paragraph=pleading.new["5"], claim=pleading.claims["1"], created_by=pleading.user)
    body = pleading.compare(api_client)
    assert pleading.confirm(api_client, [_everything(m) for m in body["mappings"]]).status_code == 200
    changed = next(m for m in pleading.compare(api_client)["mappings"] if m["kind"] == "changed")
    res = pleading.confirm(api_client, [_row(changed, carry_claim_ids=[], carry_fact_ids=[], carry_response_ids=[])])
    assert res.status_code == 200, res.content
    assert list(pleading.new["5"].claim_links.all()) == [by_hand]
    assert not pleading.new["5"].fact_links.exists() and not pleading.new["5"].response_matches.exists()


def test_withdrawing_needs_a_look_at_similar_wording_first(pleading, api_client):  # noqa: F811
    body = pleading.compare(api_client)
    # The user (wrongly) marks a joined paragraph as removed.
    joined = next(m for m in body["mappings"] if m["kind"] == "merged")
    row = {"id": joined["id"], "old_paragraph_id": joined["old_paragraph_id"], "new_paragraph_id": None,
           "kind": "removed", "removed_disposition": "withdraw_orphaned_claims"}
    refused = pleading.confirm(api_client, [row])
    assert refused.status_code == 400 and "still in Part 1 ¶ 2" in refused.json()["detail"]
    claim = ClaimIssue.objects.get(proceeding=pleading.case, local_id=joined["old_paragraph"]["claim_links"][0]["local_id"])
    assert claim.status == "open"

    assert pleading.confirm(api_client, [{**row, "similar_checked": True}]).status_code == 200
    claim.refresh_from_db()
    assert claim.status == "withdrawn"
    # Changing the answer gives the claim back.
    assert pleading.confirm(api_client, [{**row, "removed_disposition": "review"}]).status_code == 200
    claim.refresh_from_db()
    assert claim.status == "open"


def test_relink_moves_the_links_or_refuses(pleading, api_client):  # noqa: F811
    body = pleading.compare(api_client)
    assert pleading.confirm(api_client, [_row(m) for m in body["mappings"]]).status_code == 200
    base = f"/api/proceedings/{pleading.case.code}/review-queue"
    items = api_client.get(base).json()["items"]
    item = next(i for i in items if i["category"] == "allegation" and "¶ 6 (Removed)" in i["title"])
    options = api_client.get(f"{base}/{item['id']}/relink").json()
    assert [t["label"] for t in options["targets"]] == [f"Part 1 ¶ {n}" for n in range(1, 7)]
    left = options["left"]
    target = pleading.new["3"].id

    def resolve(relink):
        return api_client.post(f"{base}/{item['id']}/resolve", {"status": "relinked", "relink": relink}, format="json")

    assert resolve(None).status_code == 400
    assert resolve({"to_paragraph_id": target}).status_code == 400
    assert resolve({"to_paragraph_id": pleading.old["1"].id, "claim_ids": [left["claims"][0]["id"]]}).status_code == 400
    assert not pleading.new["3"].claim_links.exists()

    # Part of it: the check stays open and says what is left.
    part = resolve({"to_paragraph_id": target, "claim_ids": [left["claims"][0]["id"]]})
    assert part.status_code == 200, part.content
    assert part.json()["status"] == "open" and part.json()["left_behind"]["claims"] == []
    assert [f["local_id"] for f in part.json()["left_behind"]["facts"]] == ["P6"]
    rest = resolve({"to_paragraph_id": target, "fact_ids": [left["facts"][0]["id"]],
                    "response_ids": [left["responses"][0]["id"]]})
    assert rest.status_code == 200 and rest.json()["status"] == "relinked"
    assert pleading.new["3"].claim_links.get().claim.local_id == "A6"
    assert pleading.new["3"].fact_links.get().proposition.local_id == "P6"
    assert pleading.new["3"].response_matches.get().basis_kind == "unreviewed"


def test_drafts_and_open_applications_are_named(pleading, api_client):  # noqa: F811
    for title, status in (("Application to strike", "set"), ("Decided application", "decided")):
        app = Application.objects.create(
            proceeding=pleading.case, title=title, status=status, created_by=pleading.user)
        ApplicationRequest.objects.create(application=app, summary="Strike", claim=pleading.claims["5"])
    doc = WorkingDocument.objects.create(
        proceeding=pleading.case, title="Notes on the tiles", created_by=pleading.user)
    NoteBlockLink.objects.create(
        document=doc, block_excerpt="x", target_kind="claim", target_ref="A5", target_label="A5", target_url="/",
        created_by=pleading.user)
    body = pleading.compare(api_client)
    assert pleading.confirm(api_client, [_row(m) for m in body["mappings"]]).status_code == 200
    application = ReviewQueueItem.objects.get(category="application")
    draft = ReviewQueueItem.objects.get(category="draft")
    assert "Application to strike" in application.detail and "Decided" not in application.detail
    assert "Notes on the tiles" in draft.detail and application.mapping.old_paragraph.label == "5"
    refused = api_client.post(
        f"/api/proceedings/{pleading.case.code}/review-queue/{draft.id}/resolve", {"status": "relinked"}, format="json")
    assert refused.status_code == 400


def test_undo_restores_everything_until_the_version_is_current(pleading, api_client):  # noqa: F811
    before = pleading.history()
    body = pleading.compare(api_client)
    rows = [_everything(m) if m["kind"] != "removed" else _row(m, removed_disposition="withdraw_orphaned_claims")
            for m in body["mappings"]]
    assert pleading.confirm(api_client, rows).status_code == 200
    pleading.claims["6"].refresh_from_db()
    assert pleading.claims["6"].status == "withdrawn"
    by_hand = ParagraphClaimLink.objects.create(
        paragraph=pleading.new["5"], claim=pleading.claims["1"], created_by=pleading.user)
    assert pleading.compare(api_client)["can_undo"] is True

    assert pleading.undo(api_client).status_code == 200
    pleading.claims["6"].refresh_from_db()
    assert pleading.claims["6"].status == "open"
    assert list(ParagraphClaimLink.objects.filter(paragraph__family_version=pleading.v2)) == [by_hand]
    assert not ParagraphFactLink.objects.exists() and not ReviewQueueItem.objects.exists()
    assert not ResponseMatch.objects.filter(source_paragraph__family_version=pleading.v2).exists()
    assert pleading.history() == before
    assert pleading.undo(api_client).status_code == 400  # nothing left to undo

    again = pleading.compare(api_client)
    assert _kinds(again) == _kinds(body)
    assert pleading.confirm(api_client, [_everything(m) for m in again["mappings"]], activate_version=True).status_code == 200
    refused = pleading.undo(api_client)
    assert refused.status_code == 400 and "already current" in refused.json()["detail"]


def test_comparisons_confirmed_by_an_older_version_cannot_be_undone(pleading, api_client):  # noqa: F811
    body = pleading.compare(api_client)
    pleading.confirm(api_client, [_row(m) for m in body["mappings"]])
    ParagraphMapping.objects.update(outcome={})
    assert pleading.compare(api_client)["can_undo"] is False
    assert pleading.undo(api_client).status_code == 400


def test_merging_paragraphs_by_hand_keeps_carried_facts(pleading, api_client):  # noqa: F811
    from . import paragraph_edit

    body = pleading.compare(api_client)
    pleading.confirm(api_client, [_everything(m) for m in body["mappings"]])
    paragraph_edit.run(pleading.case, pleading.family.id, pleading.v2.id, pleading.user,
                       lambda edit: edit.merge(edit.get(pleading.new["3"].id), "next"))
    assert ParagraphFactLink.objects.filter(proposition=pleading.facts["4"]).count() == 1


def test_similar_wording_works_in_korean(pleading):
    old = pleading._para(pleading.v1, "30", "피고는 2024년 3월 3일 계약금 지급을 약속하였다", 30)
    new = pleading._para(pleading.v2, "30", "피고는 2024년 3월 3일 원고에게 계약금 지급을 약속하였다", 30)
    other = pleading._para(pleading.v2, "31", "원고는 창고 임대료 반환을 구한다", 31)
    assert similar_paragraphs(old, [new, other]) == [new]
