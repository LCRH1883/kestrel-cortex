"""The discrepancy report of a saved comparison as a PDF: what it states, notes in or out, Korean text and scope.
Every chat here is synthetic."""

import io
import shutil
import subprocess

import pdfplumber
import pytest

from caseorg_core.chats.services import compare_pdf

from .test_api import VAN, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_compare_api import pair  # noqa: F401  (fixture)
from .test_compare_store import BASE, one, review, row_of, save

pytestmark = pytest.mark.django_db
NB = " "


def pdf_text(resp) -> str:
    assert resp.status_code == 200, resp.content[:300]
    assert resp["Content-Type"] == "application/pdf" and resp.content.startswith(b"%PDF")
    with pdfplumber.open(io.BytesIO(resp.content)) as doc:
        return "\n".join(page.extract_text() or "" for page in doc.pages)


def gs_text(resp) -> str:
    """Ghostscript's reading of the text layer: pdfplumber can't decode the CJK font's (CFF) glyph names, a viewer
    and Ghostscript read its ToUnicode map."""
    done = subprocess.run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=txtwrite", "-sOutputFile=-", "-"],
                          input=resp.content, capture_output=True, check=True, timeout=60)
    return done.stdout.decode()


def flat(text: str) -> str:
    return " ".join(text.split())


def test_the_report_states_what_was_compared_every_difference_and_the_reviews(client, pair):
    a, b = pair
    cid = save(client, a, b, note="Their copy from disclosure").json()["id"]
    d = one(client, cid).json()
    review(client, cid, row_of(d, "a", 6), decision="confirmed", note="They changed lease to car")
    review(client, cid, row_of(d, "a", 4), decision="rejected", note="Check the backup")
    url = f"{BASE.format('C1')}/{cid}/report-pdf"
    text = flat(pdf_text(client.get(url)))
    for words in (f"Saved comparison {cid}", a, b, d["a"]["file_sha256"], "B is 16 h 00 m behind A", "Text differs",
                  "Only in A", "Confirmed by", "Rejected by", "They changed lease to car", "Review history",
                  "Their copy from disclosure", "not a conclusion", "[−lease]", "[+car]"):
        assert flat(words) in text, words
    assert f"2 of {d['total']} rows reviewed" in text
    sha = row_of(d, "a", 6)["a"]["sha256"]
    assert sha[:40] in text.replace(" ", "")  # each message's hash is printed (it may wrap)
    assert "Message 1 about the lease keys" not in text  # identical rows nobody reviewed are counted, not listed

    shared = flat(pdf_text(client.get(url, {"notes": "0"})))
    assert "Confirmed by" in shared and "They changed lease to car" not in shared
    assert "Their copy from disclosure" not in shared and "without review notes" in shared


def test_korean_text_prints_and_scope_is_kept(client):
    ours = (f"2024-10-13, 9:00{NB}a.m. - 김서연: 내일 열쇠 돌려줄게요\n"
            f"2024-10-13, 9:05{NB}a.m. - Alex Doe: 몇 시에요?\n")
    theirs = ours.replace("열쇠", "계약서")
    labels = [upload(client, text, name=name, timezone=VAN)["label"]
              for text, name in ((ours, "ours.txt"), (theirs, "theirs.txt"))]
    for label in labels:
        process(source_for(label))
    cid = save(client, *labels).json()["id"]
    resp = client.get(f"{BASE.format('C1')}/{cid}/report-pdf")
    pdf_text(resp)
    assert client.get(f"{BASE.format('C2')}/{cid}/report-pdf").status_code == 404
    if shutil.which("gs") is None:
        pytest.skip("Ghostscript is needed to read the Korean text back")
    text = gs_text(resp)
    assert "계약서" in text and "김서연" in text and "[+계약서]" in text


def test_a_report_too_long_for_a_pdf_says_to_use_the_csv(client, pair, monkeypatch):
    cid = save(client, *pair).json()["id"]
    monkeypatch.setattr(compare_pdf, "MAX_ROWS", 1)
    resp = client.get(f"{BASE.format('C1')}/{cid}/report-pdf")
    assert resp.status_code == 400 and "CSV report has every row" in resp.json()["detail"]


def test_offset_words():
    assert compare_pdf.offset_text(0) == "no offset (the same clock)"
    assert compare_pdf.offset_text(-16 * 3600) == "16 h 00 m behind A"
    assert compare_pdf.offset_text(192) == "3 m 12 s ahead of A"
