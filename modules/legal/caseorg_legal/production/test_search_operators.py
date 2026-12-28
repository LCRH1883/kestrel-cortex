"""Scoped operators through both user-facing search APIs."""

import pytest

from caseorg_core.correspondence.models import Conversation, Correspondence, EmailMessage, MimePart
from caseorg_core.correspondence.services.ingest import AREA, TEXT_PROFILE
from caseorg_core.correspondence.services.search import parse_query
from caseorg_core.documents.models import FamilyLink, UseGrant
from caseorg_core.review.models import ItemTag, Tag
from caseorg_legal.binders.models import Binder, BinderEdition, BinderLeaf, BinderPlacement

from . import services


@pytest.mark.parametrize(("operator", "value"), [
    ("thread", "7"), ("messageid", "<Unique@example.invalid>"), ("tag", "Review tag"),
    ("production", "P-0001"), ("binder", "Trial binder"), ("bates", "AB-0001"),
])
def test_parser(operator, value):
    parsed = parse_query(f'{operator}:"{value}" after:2020 "say tag:literal"')
    assert parsed.scopes == [(operator, value)]
    assert parsed.after == "2020-01-01"
    assert parsed.text == '"say tag:literal"'
    assert not parsed.notices


def test_operator_searches(client, world):
    conversation = Conversation.objects.create()
    other_conversation = Conversation.objects.create()
    item, version = world.item(title="Monthly report", area=AREA)
    similar, other_version = world.item(title="Monthly report", area=AREA)
    for record, copy, thread, header in [
        (item, version, conversation, "Shared@example.invalid"),
        (similar, other_version, other_conversation, "Shared@example.invalid"),
    ]:
        correspondence = Correspondence.objects.create(evidence_item=record, subject="Monthly report")
        EmailMessage.objects.create(
            correspondence=correspondence, native_version=copy, conversation=thread, message_id=header,
        )
    shared_grant = UseGrant.objects.get(proceeding=world.case, acquisition__evidence_item=similar)
    UseGrant.objects.create(proceeding=world.other, acquisition=shared_grant.acquisition, status="approved")
    tag = Tag.objects.create(name="Review tag")
    ItemTag.objects.create(item=item, tag=tag, proceeding=world.case, added_by=world.user)
    ItemTag.objects.create(item=similar, tag=tag, proceeding=world.other, added_by=world.user)
    for case, copy in [(world.case, version), (world.other, other_version)]:
        production = services.create_production(case, title="Production")
        entry = services.add_entry(production.editions.get(), copy)
        services.set_bates_pages(entry.edition, entry, [{"page": 1, "identifier": "AB-0001"}])
        entry.production_seq, entry.production_number = 1, "P-0001"
        entry.save(update_fields=["production_seq", "production_number"])
        binder = Binder.objects.create(proceeding=case, title="Trial binder")
        edition = BinderEdition.objects.create(binder=binder, number=1)
        leaf = BinderLeaf.objects.create(edition=edition, volume=1, leaf=1, version=copy, source_page=1)
        BinderPlacement.objects.create(edition=edition, leaf=leaf, version=copy, page_start=1, page_end=1)

    path = f"/api/proceedings/{world.case.code}"

    def labels(query):
        mailbox = client.get(f"{path}/correspondence", {"q": query})
        global_search = client.get(f"{path}/search", {"q": query, "kinds": "correspondence"})
        assert mailbox.status_code == global_search.status_code == 200
        local = {row["label"] for row in mailbox.json()["results"]}
        global_mail = {row["label"] for row in global_search.json()["results"] if row["kind"] == "correspondence"}
        assert local == global_mail
        return local

    queries = [
        f"thread:{conversation.pk}", 'tag:"Review tag"', "production:draft", "production:P-0001",
        'binder:"Trial binder"', "bates:AB-0001",
    ]
    for query in queries:
        assert labels(f'{query} subject:Monthly report') == {item.label}
    assert labels("messageid:<Shared@EXAMPLE.invalid> subject:Monthly report") == {item.label, similar.label}
    assert not labels("messageid:<shared@example.invalid>")
    assert not labels("bates:AB-000")
    assert not labels("production:approved")
    assert not labels(f"case:{world.other.code} production:P-0001")

    attachment, attachment_version = world.item(title="Report attachment")
    family = FamilyLink.objects.create(
        parent_version=other_version, child_item=attachment, child_version=attachment_version,
        role=FamilyLink.Role.ATTACHMENT, locator="1.2",
    )
    MimePart.objects.create(
        message=similar.correspondence.email, child_item=attachment, path=family.locator,
        role=MimePart.Role.ATTACHMENT, filename="report.pdf",
    )
    production = services.create_production(world.case, title="Attachment production")
    entry = services.add_entry(production.editions.get(), attachment_version)
    entry_url = f"{path}/production-editions/{entry.edition_id}/entries/{entry.pk}"
    assert client.patch(entry_url, {"bates_pages": [{"page": 2, "identifier": "AB-0002"}]}, format="json").status_code == 400
    assert client.patch(entry_url, {"bates_pages": [{"page": 1, "identifier": "AB-0002"}]}, format="json").status_code == 200
    assert labels("bates:AB-0002 has:attachment report") == {similar.label}
    file_hits = client.get(f"{path}/search", {"q": "bates:AB-0002 attachment", "kinds": "evidence_item"}).json()
    assert [row["label"] for row in file_hits["results"]] == [attachment.label]
    UseGrant.objects.filter(proceeding=world.case, acquisition__evidence_item=attachment).update(
        status=UseGrant.Status.REVOKED,
    )
    assert not labels("bates:AB-0002")

    UseGrant.objects.filter(proceeding=world.case, acquisition__evidence_item=item).update(status=UseGrant.Status.REVOKED)
    for query in queries:
        assert not labels(query)


def test_tagged_search_only_finds_words_in_the_current_reading(client, world):
    from caseorg_core.extraction.models import ExtractionRun, SourceBlock

    item, version = world.item(title="Revised schedule", area=AREA, kind="email", run=None)
    message = Correspondence.objects.create(evidence_item=item, subject=item.title)
    EmailMessage.objects.create(correspondence=message, native_version=version)
    tag = Tag.objects.create(name="Updates")
    ItemTag.objects.create(item=item, tag=tag, proceeding=world.case, added_by=world.user)
    path = f"/api/proceedings/{world.case.code}"

    def reading(n, text, profile=TEXT_PROFILE, status="ready"):
        run = ExtractionRun.objects.create(version=version, generation=n, profile=profile, status=status)
        if text:
            SourceBlock.objects.create(run=run, order=1, block_key="b1", block_type="paragraph", text=text, search_text=text)

    def check(word, expected):
        query = f"tag:Updates {word}"
        for url, params in [
            ("correspondence", {"q": word}), ("correspondence", {"q": query}),
            ("search", {"q": query, "kinds": "correspondence"}),
            ("search", {"q": query, "kinds": "evidence_item"}),
        ]:
            result = client.get(f"{path}/{url}", params).json()
            assert [hit["label"] for hit in result["results"]] == expected, (url, params, result)

    reading(1, "placeholder")
    reading(2, "", status="pending")
    check("placeholder", [item.label])
    reading(3, "확정시간")
    reading(4, "", profile="email-dispatch")
    check("placeholder", [])
    check("확정시간", [item.label])
