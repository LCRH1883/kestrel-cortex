"""No access to real documents, a signed app or Apple frameworks needed."""

import hashlib
import plistlib
from types import SimpleNamespace

import pytest

from . import pdf_review_geometry, pdf_vision


def test_vision_requires_pinned_binary_and_only_app_sandbox(tmp_path, settings, monkeypatch):
    binary = tmp_path / pdf_vision.BINARY
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"synthetic worker")
    settings.CASEORG_PDF_VISION_SHA256 = hashlib.sha256(binary.read_bytes()).hexdigest()
    entitlements = {}
    calls = []

    def codesign(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(stdout=plistlib.dumps(entitlements))

    monkeypatch.setattr(pdf_vision.subprocess, "run", codesign)
    assert not pdf_vision.verified_app(tmp_path)
    entitlements["com.apple.security.app-sandbox"] = True
    assert pdf_vision.verified_app(tmp_path)
    assert "--verify" in calls[-2] and "--strict" in calls[-2]
    entitlements["com.apple.security.network.client"] = True
    assert not pdf_vision.verified_app(tmp_path)
    entitlements.clear()
    entitlements["com.apple.security.app-sandbox"] = True
    binary.write_bytes(b"replaced")
    assert not pdf_vision.verified_app(tmp_path)


def observation(text, x, y):
    return {"text": text, "confidence": .9, "polygon": [
        [x, y], [x+.14, y], [x+.14, y+.025], [x, y+.025],
    ]}


@pytest.mark.parametrize("right,expected", [(.31, "AaBbCc"), (.55, "ABCabc")])
def test_aligned_columns_and_form_labels_have_distinct_reading_orders(right, expected):
    lines = [observation(letter, x, y) for y, pair in zip((.2, .4, .6), ("Aa", "Bb", "Cc"))
             for x, letter in zip((.1, right), pair)]
    result = pdf_review_geometry._ocr({"vision_sha256": "test", "lines": lines})
    assert result["text"] == "\n\n".join(expected)
    for letter, word, line in zip(expected, result["words"], result["lines"], strict=True):
        assert result["text"][line["start"]:line["end"]] == letter
        assert word[:2] == [line["start"], line["end"]]
        assert word[2] == (.1 if letter.isupper() else right)


def test_card_order_and_confidence_preserve_exact_offsets():
    cells = ["Lease", "Rent", "Signed in June", "Paid $450", "Keys", "Lock", "Two keys", "Not replaced"]
    lines = [observation(text, .1 + (i % 2)*.5, .1 + (i//2)*.18) for i, text in enumerate(cells)]
    result = pdf_review_geometry._ocr({"vision_sha256": "test", "lines": lines})
    assert result["text"].splitlines()[::2] == [cells[i] for i in [0, 2, 1, 3, 4, 6, 5, 7]]
    assert result["lines"][3]["uncertain"]


def test_multiscale_disagreement_is_visible_even_at_high_confidence():
    first = dict(observation("Due on 8 June.", .1, .2), confidence=1, disagreement=True)
    second = observation("A new paragraph.", .1, .231)
    result = pdf_review_geometry._ocr({"vision_sha256": "test", "lines": [first, second]})
    assert result["lines"][0]["uncertain"] and result["lines"][0]["score"] == 1
    assert result["text"] == "Due on 8 June.\n\nA new paragraph."
    assert result["text"][slice(*result["words"][1][:2])] == "A new paragraph."


def test_corrected_unicode_line_shifts_later_spans_without_moving_boxes():
    raw = pdf_review_geometry._ocr({"lines": [observation("x", .1, .1), observation("다음", .1, .4)]})
    fixed = pdf_review_geometry.corrected(raw, {"0": "📝 긴 문장"})
    assert raw["text"] == "x\n\n다음"
    assert fixed["text"] == "📝 긴 문장\n\n다음"
    for i, (start, end, *box) in enumerate(fixed["words"]):
        assert fixed["text"][start:end] == ["📝 긴 문장", "다음"][i]
        assert box == raw["words"][i][2:]


def test_second_reader_preserves_numbers_polarity_and_source():
    from . import pdf_handwriting
    raw = {"lines": [observation(t, .1, i * .1) for i, t in enumerate([
        "We pald for delivery.", "They paid 134 euros.", "I did not accept the price.",
    ])]}
    pdf_handwriting.compare(raw, "We paid for delivery.\n\nThey paid 135 euros.\nI did now accept the price.")
    assert raw["lines"][0]["original"] == "We pald for delivery."
    assert raw["lines"][0]["text"] == "We paid for delivery."
    assert raw["lines"][1]["text"] == "They paid 134 euros."
    assert raw["lines"][2]["text"] == "I did not accept the price."
    assert all(line["disagreement"] for line in raw["lines"])


def test_second_reader_rejects_remote_or_unpinned_model(monkeypatch):
    from . import pdf_handwriting
    def tags(port, path, body=None):
        assert path == "/api/tags"
        return {"models": [{"name": pdf_handwriting.MODEL, "digest": pdf_handwriting.DIGEST, "remote_model": "x"},
                           {"name": pdf_handwriting.MODEL, "digest": "different"}]}
    monkeypatch.setattr(pdf_handwriting, "_request", tags)
    raw = {}
    pdf_handwriting.refine(raw, "image", 11434)
    assert raw == {}


def test_reflow_uses_anchors_and_keeps_split_word_geometry():
    from . import pdf_handwriting

    lines = [observation(t, .1, i*.1) for i, t in enumerate([
        "Our letters reached a new nas", "tion, before the winter storms.",
        "My invoice is for 500.", "Do not send the packet.",
    ])]
    pdf_handwriting.compare({"lines": lines}, "Our letters reached a new nation, before the winter storms. "
                                             "My invoice is for 900. Do now send the packet.")
    assert lines[0]["text"] == "Our letters reached a new na-"
    assert lines[0]["original"].endswith("nas")
    assert lines[1]["text"].startswith("tion,")
    assert lines[2]["text"].endswith("500.")
    assert "not" in lines[3]["text"]


def test_correcting_another_word_does_not_capitalize_a_preposition():
    from . import pdf_handwriting

    line = observation("We agreed to send by I July.", .1, .1)
    pdf_handwriting.compare({"lines": [line]}, "We agreed To send by 7 July.")
    assert line["text"] == "We agreed to send by 7 July."
    assert line["disagreement"]


def test_retention_needs_the_same_recognition_and_position_on_the_current_page():
    def read(text="Paid ABC 100", x=.1):
        return pdf_review_geometry._ocr({"lines": [observation(text, x, .1)]})

    published = pdf_review_geometry.corrected(read(), {"0": "Paid CAD 100"})
    block = SimpleNamespace(geometry={"pdf_review": published}, text=published["text"])
    retained = pdf_review_geometry.retain_reviewed_lines(block, read())
    assert retained["text"] == published["text"]
    assert retained["lines"][0]["reviewed_from"] == "Paid ABC 100"
    for fresh in [read(x=.2), read("Paid ABC 101")]:
        assert pdf_review_geometry.retain_reviewed_lines(block, fresh) == fresh


def test_cursive_draft_stays_separate_and_rejects_truncation(monkeypatch):
    from . import pdf_handwriting

    def request(port, path, body=None):
        if path == "/api/tags":
            return {"models": [{"name": pdf_handwriting.MODEL, "digest": pdf_handwriting.DIGEST}]}
        calls.append(body["options"].get("repeat_penalty"))
        return {"model": pdf_handwriting.MODEL, "done_reason": next(reasons), "message": {"content": "Two\nlines"}}

    monkeypatch.setattr(pdf_handwriting, "_request", request)
    raw = {"lines": [], "fullPage": True}
    calls = []
    reasons = iter(["length", "length", "length", "stop"])
    pdf_handwriting.refine(raw, "image", 1234)
    assert "cursive" not in raw
    assert calls == [None, 1.16]
    pdf_handwriting.refine(raw, "image", 1234)
    assert raw["lines"] == [] and raw["cursive"] == "Two\nlines"


@pytest.mark.parametrize("first,second", [
    ("I did not approve or sign.", "I did approve or not sign."),
    ("The buyer cannot accept the order.", "The buyer can accept the order."),
    ("The seller did not send payment.", "The seller did send payment."),
    ("Payment was received.", "Payment was not received."),
    ("We didn’t receive the refund.", "We did receive the refund."),
    ("신청인은 그 계약을 승인하지 않았다.", "신청인은 그 계약을 승인했다."),
    ("그날 우리는 대금을 못 받았다.", "그날 우리는 대금을 잘 받았다."),
    ("회사는 해당 물품을 보낸 사실이 없다.", "회사는 해당 물품을 보낸 사실이 있다."),
])
def test_handwriting_disagreement_stays_in_preview(first, second):
    from . import pdf_handwriting

    page = {"lines": [observation(first, .1, .1)], "note_model": "test", "vision_sha256": "test"}
    pdf_handwriting.compare(page, second)
    reading = pdf_review_geometry._ocr(page)
    assert reading["text"] == first
    assert reading["lines"][0]["uncertain"]
    assert reading["alternatives"] == {"0": second}
    assert second not in str(reading["lines"])


@pytest.mark.parametrize("first,second", [
    ("Total CAD 125", "Total USD 125"),
    ("I paid CAD 125 today.", "I paid USD 125 today."),
    ("I paid CAD 125 today.", "I paid 125 today."),
    ("The balance was −125.00 yesterday.", "The balance was 125.00 yesterday."),
    ("The original price was $125.", "The original price was €125."),
    ("They promised a 10% discount.", "They promised a 10 discount."),
    ("The invoice was due May 7.", "The invoice was due March 7."),
    ("The contract dated 2025-02-01 was signed.", "The contract dated 2025/02/01 was signed."),
])
def test_second_reading_cannot_silently_change_financial_or_date_context(first, second):
    from . import pdf_handwriting

    entry = observation(first, .1, .1)
    pdf_handwriting.compare({"lines": [entry]}, second)
    assert entry["text"] == first
    assert entry["alternative"] == second
    assert entry["disagreement"]


def test_reflow_cannot_replace_a_line_with_a_rejected_alternative():
    from . import pdf_handwriting

    lines = [observation(t, .1, i * .1) for i, t in enumerate([
        "The buyer cannot accept the order.", "They paid CAD 125 today.",
        "The delivery arrived late yesterday.", "All goods were checked yesterday.",
    ])]
    pdf_handwriting.compare({"lines": lines}, "The buyer can accept the order.\nThey paid USD 125 today.\n"
                            "The delivery arrived late yesterday.\nAll goods were checked yesterday.")
    assert lines[0]["text"] == "The buyer cannot accept the order."
    assert lines[1]["text"] == "They paid CAD 125 today."
    assert all("alternative" in row for row in lines[:2])
