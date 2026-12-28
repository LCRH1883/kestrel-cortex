"""Cases and legislation in the citation check of a draft: warnings, quoted words, and one source named twice. Made up."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.citations.testing import make_source
from caseorg_core.drafts import services as draft_services
from caseorg_core.cases.models import Proceeding
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.review.models import Restriction
from caseorg_legal.authorities.models import Authority, AuthorityPinpoint
from caseorg_legal.research.models import CitingCaseReview

from .tests import client, draft_text, law, make_draft, toa, user  # noqa: F401 - pytest fixtures

SAID = {
    1: "The tenant asked for repairs in the spring and waited for an answer.",
    2: "The landlord did not answer the letter of the tenant for ninety days.",
    3: "Silence is not consent where the lease asks for an answer in writing.",
    4: "The appeal is allowed and the order of the judge below is set aside.",
    5: "Costs follow the event unless the parties agree on something else.",
}


@pytest.fixture
def copy(law, user):  # noqa: F811
    """Bhasin has a copy with numbered paragraphs, readable in C1 only."""
    item, *_ = make_source(user, law["c1"], "EV-9700", [("\n".join(f"[{n}] {t}" for n, t in SAID.items()), "embedded")])
    law["bhasin"].evidence_item = item
    law["bhasin"].save(update_fields=["evidence_item"])
    return item


def check(client, doc, code="C1"):  # noqa: F811
    body = client.get(f"/api/proceedings/{code}/drafts/{doc.id}/citations").json()
    assert sum(body["counts"].values()) == body["total"] == len(body["rows"])
    return body


def verdicts(body):
    return [(r["kind"], r["state"], r["reason"]) for r in body["rows"]]


def case(law, more="", code="C1", words="Bhasin"):  # noqa: F811
    return f"[*{words}*](/c/{code}/authorities?id={law['bhasin'].id}{more})"


def test_warnings_are_those_of_the_table(client, law, user):  # noqa: F811
    CitingCaseReview.objects.create(authority=law["other"], citation="2100 SCC 1", treatment="overruled")
    gone = f"\n[s 719](/c/C1/legislation?section={law['gone'].id}) [Rules](/c/C1/legislation?inst={law['rules'].id})\n"
    doc = make_draft(user, draft_text(law) + gone)
    body, table = check(client, doc), toa(client, doc.id)
    listed = {w for row in table["cases"] + table["legislation"] for w in row["warnings"]}
    assert {n for r in body["rows"] for n in r["notes"]} == listed and len(listed) == 5
    assert body["total"] == sum(r["cited_count"] for r in table["cases"] + table["legislation"]) + len(table["unresolved"])
    by_url = {r["open_url"]: r for r in body["rows"]}
    a = law["bhasin"].id
    first = by_url[f"/c/C1/authorities?id={a}&pin={law['pin93'].id}"]
    assert (first["state"], first["reason"], first["page_label"]) == ("to_check", "notes", "para 93")
    assert first["label"] == "Bhasin v Hrynew (synthetic test), 2099 SCC 71"
    verified = by_url[f"/c/C1/authorities?id={a}&pin={law['pin_page'].id}"]
    assert (verified["state"], verified["reason"], verified["notes"]) == ("checked", "found", [])
    unofficial = by_url[f"/c/C1/legislation?section={law['r2004'].id}"]
    assert unofficial["state"] == "checked" and unofficial["notes"], "an unofficial text is said, not a thing to settle"
    assert [r["label"] for r in body["rows"] if r["reason"] == "does_not_open"] == ["gone", "wrong pin", "other case"]


def test_an_inserted_table_is_not_counted(client, law, user):  # noqa: F811
    doc = make_draft(user, f"One {case(law)}.\n\n## Table of authorities\n\n- {case(law, '&toa=1')}\n")
    assert check(client, doc)["total"] == 1


@pytest.mark.parametrize(("text", "more", "expected", "place"), [
    ("“Silence is not consent where the lease asks”", "&para=3", ("checked", "same_words"), ""),
    ("“Silence is consent where the lease asks”", "&para=3", ("mismatch", "changed_words"), ""),
    ("“Silence is not consent where the lease asks”", "&para=1", ("mismatch", "other_page"), "para 3"),
    ("“Silence is not consent where the lease asks”", "&para=2-4", ("checked", "same_words"), ""),
    ("“Silence is not consent where the lease asks”", "&para=77", ("to_check", "place_unsure"), ""),
    ("“Silence is not consent where the lease asks”", "", ("checked", "same_words"), ""),
    ("“the moon was made of cheese by nine llamas”", "&para=3", ("to_check", "quote_not_found"), ""),
    ("the “duty of candour”", "&para=3", ("checked", "short_words"), ""),
])
def test_quoted_words_of_a_decision(client, law, copy, user, text, more, expected, place):  # noqa: F811
    row = check(client, make_draft(user, f"The court said {text} ({case(law, more)}).\n"))["rows"]
    assert [(r["kind"], r["state"], r["reason"], r["found_place"]) for r in row] == [("case", *expected, place)]


def test_words_of_a_copy_that_is_not_open_here_are_not_used(client, law, copy, user):  # noqa: F811
    text = "“Silence is consent where the lease asks” ({})"
    there = make_draft(user, text.format(case(law, "&para=3", code="C2")), code="C2")
    Restriction.objects.create(item=copy, category=Restriction.Category.SEALED, created_by=user)
    here = make_draft(user, text.format(case(law, "&para=3")))
    for doc, code in ((there, "C2"), (here, "C1")):
        body = check(client, doc, code)
        assert verdicts(body) == [("case", "to_check", "no_text")]
        assert body["rows"][0]["source_words"] == "" and "EV-9700" not in str(body)


def test_words_saved_with_a_pinpoint(client, law, copy, user):  # noqa: F811
    typed = AuthorityPinpoint.objects.create(
        authority=law["other"], start="8", proposition="x", quote="Each side bears its own costs of this motion.",
        verified_on="2099-01-01", created_by=user)
    url = f"(/c/C1/authorities?id={law['other'].id}&pin={typed.id})"
    same = check(client, make_draft(user, f"“Each side bears its own costs of this motion” [Aardvark]{url}\n"))
    assert verdicts(same) == [("case", "checked", "same_words")]
    more = check(client, make_draft(user, f"“Each side bears the costs of the other one” [Aardvark]{url}\n"))
    assert verdicts(more) == [("case", "to_check", "no_text")], "a short saved quotation does not say what else is there"


def test_quoted_words_of_a_section(client, law, user):  # noqa: F811
    url = f"[s 718](/c/C1/legislation?section={law['s7181'].id})"
    wrong = check(client, make_draft(user, f"“A sentence must be fair to the gravity of the offence” {url}\n"))
    assert verdicts(wrong) == [("legislation", "mismatch", "changed_words")]
    right = check(client, make_draft(user, f"“A sentence must be proportionate to the gravity” {url}\n", code="C1"))
    assert right["rows"][0]["notes"] == ["Section text changed since it was pinned"]
    assert (right["rows"][0]["state"], right["rows"][0]["page_label"]) == ("to_check", "s 718.1")


# ------------------------------------------------------------------ one source, named more than once


def passage(item, user, text, quote):  # noqa: F811
    version = item.versions.get()
    return draft_services.create_document(
        proceeding=Proceeding.objects.get(code="C1"), user=user, title="Zephyr", content=text,
        origin=WorkingDocument.Origin.BLANK, links=[{
            "position": 1, "version": version, "page_start": 1, "page_end": 1, "origin": "embedded",
            "original_quote": quote, "run": version.extraction_runs.first()}])


def test_a_decision_and_its_copy_are_one_citation(client, law, copy, user):  # noqa: F811
    quote, para = "Silence is not consent where the lease asks for an answer", case(law, "&para=3")
    both = check(client, make_draft(user, f"“{quote}” ({para}, EV-9700 p. 1).\n"))
    assert verdicts(both) == [("label", "checked", "same_words")]
    assert both["rows"][0]["cited_as"] == "Bhasin v Hrynew (synthetic test), 2099 SCC 71"
    for text in (f"> {quote}\n\n— {para}\n", f"> {quote}\n\n— EV-9700 v1, PDF p. 1, {para}\n", f"“{quote}” ({para})\n"):
        body = check(client, passage(copy, user, text, quote))
        assert verdicts(body) == [("passage", "checked", "same_words")], text
        assert body["rows"][0]["cited_as"].startswith("Bhasin")


def test_the_worst_of_the_two_counts(client, law, copy, user):  # noqa: F811
    quote = "Silence is not consent where the lease asks for an answer"
    wrong = check(client, passage(copy, user, f"> {quote}\n\n— {case(law, '&para=1')}\n", quote))
    assert verdicts(wrong) == [("passage", "mismatch", "other_page")] and wrong["rows"][0]["found_place"] == "para 3"
    unverified = check(client, passage(copy, user, f"“{quote}” ({case(law, '&pin=%d' % law['pin93'].id)})\n", quote))
    assert unverified["counts"]["to_check"] == unverified["total"] == 1


def test_another_decision_beside_a_passage_is_its_own_citation(client, law, copy, user):  # noqa: F811
    quote = "Silence is not consent where the lease asks for an answer"
    text = f"“{quote}” (EV-9700 p. 1); see also [Aardvark](/c/C1/authorities?id={law['other'].id})\n"
    assert verdicts(check(client, passage(copy, user, text, quote))) == [
        ("passage", "checked", "same_words"), ("case", "checked", "found")]


def test_queries_do_not_grow(client, law, copy, user):  # noqa: F811
    def count(n):
        lines = []
        for k in range(n):
            a = Authority.objects.create(style_of_cause=f"Q{n} v. R{k}", neutral_citation=f"20{n} QC {k}", created_by=user)
            a.evidence_item = make_source(user, law["c1"], f"EV-{9000 + 100 * n + k}", [
                ("\n".join(f"[{i}] {t}" for i, t in SAID.items()), "embedded")])[0]
            a.save()
            lines.append(f"“Silence is not consent where the lease asks” [Q](/c/C1/authorities?id={a.id}&para=3), "
                         f"[s](/c/C1/legislation?section={law['s718'].id})")
        doc = make_draft(user, "\n\n".join(lines))
        with CaptureQueriesContext(connection) as q:
            body = check(client, doc)
        assert body["counts"]["checked"] == body["total"] == 2 * n
        return len(q)

    count(1)
    assert count(3) == count(12)
