"""The court-form guides, letters and privilege list as Word files: LibreOffice shows every line, and a change made and
saved as a draft loses nothing. Synthetic data only, English and Korean."""

import datetime
import io
import types

import docx
import pdfplumber
import pytest

from caseorg_core.drafts import word_contents, wordfile
from caseorg_core.drafts.models import WorkingDocument
from caseorg_legal.production.schedule_export import build_docx
from caseorg_legal.register.letter_templates import render_letter_docx

from . import form1, form2
from .content import Claim, Evidence, Form1Content, Party, Relief
from .tests import api, case, user  # noqa: F401 - fixtures

PLAINTIFF, DEFENDANT = Party("김민준", "", False), Party("Acme Holdings Ltd.", "", True)
HEAD = {"court": "Supreme Court of British Columbia", "registry": "Sample Registry", "file_number": "S-000000",
        "plaintiffs": [PLAINTIFF], "defendants": [DEFENDANT]}


def notice(proceeding) -> bytes:
    return form1.build("Notice of civil claim", Form1Content(
        **HEAD, defined_terms=["“Contract” means the sale (매매 계약)"],
        claims=[Claim("A1", "Breach of contract 계약 위반", "김민준", "Acme Holdings Ltd.",
                      [Evidence("EV-0001", "p. 2", "Supports", "승인 보류", False)])],
        relief=[Relief("R1", "General damages.", "from A1")], service_addresses=["1 Sample Street"],
        gaps=["No place of trial."],
    )).data


def response(proceeding) -> bytes:
    return form2.build("Response to civil claim", form2.Form2Content(
        **HEAD, answers_label="the notice", responding=["Acme Holdings Ltd."],
        facts={form2.FACT_HEADINGS[0][0]: ["1", "2"]}, relief={form2.RELIEF_HEADINGS[0][0]: (["1"], ["“비용”"])},
        service_addresses=["2 Sample Street"], gaps=[],
    )).data


def letter(proceeding) -> bytes:
    return render_letter_docx(proceeding, subject="Delivery 배송", letter_date=datetime.date(2026, 12, 1),
                              body_text="First paragraph.\nSecond line.\n\n승인 요청이 보류 중입니다.")


def privilege_list(proceeding) -> bytes:
    rows = [{"doc_number": n, "doc_date": None, "description": f"Letter {n} to counsel 자문", "grounds": "Advice",
             "listed_on": ""} for n in range(1, 41)]
    return build_docx(types.SimpleNamespace(is_approved=True, snapshot={"version": 1, "rows": rows},
                                            proceeding=proceeding))


def shown(data: bytes) -> tuple[int, str]:
    with pdfplumber.open(io.BytesIO(wordfile.freeze_pdf(data))) as pdf:
        return len(pdf.pages), "".join("".join((page.extract_text() or "").split()) for page in pdf.pages)


@pytest.mark.parametrize("build", [notice, response, letter, privilege_list])
def test_a_word_output_opens_changes_saves_and_reopens_whole(api, case, build):  # noqa: F811
    data = build(case[0])
    wordfile.validate(data)
    pages, words = shown(data)
    for paragraph in word_contents.paragraphs(data):
        if build is not privilege_list:  # a table cell wraps, which mixes its lines with its neighbours'
            assert "".join(paragraph.split()) in words, paragraph
    if build is privilege_list:
        assert pages > 1 and all(f"Letter{n}to" in words for n in range(1, 41))

    upload = io.BytesIO(data)
    upload.name = "output.docx"
    draft = api.post("/api/proceedings/acme/drafts", {"format": "docx", "file": upload}, format="multipart").json()
    document = docx.Document(io.BytesIO(data))
    document.paragraphs[-1].add_run(" Changed 수정.")
    out = io.BytesIO()
    document.save(out)
    changed = io.BytesIO(out.getvalue())
    changed.name = "output.docx"
    saved = api.put(f"/api/proceedings/acme/drafts/{draft['id']}/content",
                    {"file": changed, "parent_revision": 1, "idempotency_key": "word-output-1"}, format="multipart")
    assert saved.status_code == 200, saved.content
    revisions = WorkingDocument.objects.get(pk=draft["id"]).revisions.order_by("number")
    first, second = (r.blob.path.read_bytes() for r in revisions)
    assert first == data and word_contents.missing(data, second) == {}
    after_pages, after_words = shown(second)
    assert after_pages == pages and after_words.replace("Changed수정.", "") == words
