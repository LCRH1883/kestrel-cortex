"""Search opens the exact stored text without creating a citation."""

import pytest

from caseorg_core.citations.models import Anchor
from caseorg_core.documents.detect import ODT_MEDIA, RTF_MEDIA
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun

from .service import search
from .test_advanced_search import make_text_source, world  # noqa: F401


@pytest.mark.django_db
@pytest.mark.parametrize("kind, media", [
    ("markdown", ""), ("html", ""), ("docx", ""), ("email", ""), ("other", ODT_MEDIA), ("other", RTF_MEDIA),
])
def test_section_search_offsets_pin_the_exact_words_without_making_an_anchor(world, kind, media):
    from urllib.parse import parse_qs, urlsplit

    user, case, _ = world
    text = "🏝 Straße. Damaged cartons on 14 March 2026. 운임을 지급했다."
    version = make_text_source(user, case, "EV-3756", [text])
    DocumentVersion.objects.filter(pk=version.pk).update(kind=kind)
    if media:
        type(version.blob).objects.filter(pk=version.blob_id).update(media_type=media)
    run = version.extraction_runs.get()
    assert run.status == ExtractionRun.Status.READY
    run.blocks.update(page=None, page_hint=4 if kind == "docx" else None,
                      block_key="p1" if kind != "email" else "", block_type="paragraph")
    block = run.blocks.get()
    for q, part in (("2026-03-14", "14 March 2026"), ('"Damaged cartons"', "Damaged cartons"),
                    ("cartons", "cartons"), ("지급", "지급")):
        hit, = search(user, case, q, kinds=["evidence_passage"])["results"]
        where = hit["locator"]
        assert where["kind"] == "section" and hit["quote"] == part
        start, end = text.index(part), text.index(part) + len(part)
        assert (where["block_id"], where["run_id"], where["start"], where["end"]) == (block.pk, run.pk, start, end)
        query = parse_qs(urlsplit(hit["url"]).query)
        assert query["hit"] == [f"{run.pk}.{block.pk}.{start}.{end}"]
        assert part not in hit["url"] and "anchor" not in query
        assert hit["page"] == (4 if kind == "docx" else None)
    assert not Anchor.objects.filter(version=version).exists()


def test_highlights_use_the_original_code_points_in_titles_and_edited_text():
    from unicodedata import normalize
    from .matching import _text_match, token_spans

    for source, query, expected in [
        ("🏝 Straße. Damaged cartons.", "cartons", "cartons"),
        ("서류 " + normalize("NFD", "지급완료"), "지급", normalize("NFD", "지급")),
        ("📦 ＡＢＣ 다음", "abc", "ＡＢＣ"),
        ("날짜 Cafe\u0301 문서", "café", "Cafe\u0301"),
        ("ﬃle Straße － 주소", "strasse", "Straße"),
    ]:
        for spans in (_text_match(source, "text", [query], None), token_spans(source, [query])):
            assert [source[a:b] for a, b in spans] == [expected]


@pytest.mark.django_db
def test_ordinary_search_follows_words_indexed_in_a_different_unicode_form(world):
    from unicodedata import normalize

    user, case, _ = world
    text = "🏝 Straße. ＡＢＣ " + normalize("NFD", "지급완료") + "."
    version = make_text_source(user, case, "EV-3798", [text])
    DocumentVersion.objects.filter(pk=version.pk).update(kind="markdown")
    version.extraction_runs.get().blocks.update(page=None, block_key="p1", block_type="paragraph")
    for q, original in (("strasse", "Straße"), ("abc", "ＡＢＣ"), ("지급", normalize("NFD", "지급"))):
        hit, = search(user, case, q, kinds=["evidence_passage"])["results"]
        assert hit["quote"] == original
        assert hit["locator"]["start"] == text.index(original)
        assert hit["locator"]["end"] == text.index(original) + len(original)
        assert any(hit["excerpt"][a:b] == original for a, b in hit["highlights"])


@pytest.mark.django_db
def test_exact_phrases_preserve_mixed_apostrophes_and_original_unicode(world):
    from unicodedata import normalize

    user, case, client = world
    samples = [
        ("O’Riley's note", "O'Riley's note"),
        ("Can't ﬁnd the Straße", "Can’t find the STRASSE"),
        ("Ｆｏｒｍ－５  " + normalize("NFD", "절차 변경"), "Form-5 절차 변경"),
        ("The owners’", "the owners'"),
        ("입금\n\t확인", normalize("NFD", "입금 확인")),
    ]
    for i, (written, _) in enumerate(samples):
        source = make_text_source(user, case, f"EV-{7540+i}", ["📬 Check " + written + "."])
        DocumentVersion.objects.filter(pk=source.pk).update(kind="docx")
        source.extraction_runs.get().blocks.update(page=None, block_type="paragraph")
    make_text_source(user, case, "EV-7599", ["📬 Check The owners."])
    for written, term in samples:
        hit, = search(user, case, f'"{term}"', kinds=["evidence_passage"])["results"]
        assert hit["quote"] == written
        assert (hit["locator"]["start"], hit["locator"]["end"]) == (8, 8 + len(written))
    title = "O’Riley's note about the Straße"
    result = client.post("/api/proceedings/C1/drafts", {"title": title, "format": "markdown"}, format="json")
    assert result.status_code == 201
    for query in ['"O\'Riley’s note"', '"the STRASSE"', "note"]:
        hit, = search(user, case, query, kinds=["draft"])["results"]
        assert hit["excerpt"] == title and hit["highlights"]
