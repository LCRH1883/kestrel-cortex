"""Synthetic, in-memory OCR corrections through to proposed paragraph and claim links."""
from unittest import TestCase

from caseorg_core.extraction import pdf_marks, pdf_review_geometry, pdf_scan
from caseorg_core.extraction.pdf_review_runtime import ReviewUnavailable

from .models import DocumentFamily, DocumentFamilyVersion, ParagraphAnchor
from .paragraph_detect import detect_paragraphs
from .paragraph_marks import for_paragraphs
from .version_compare import match_paragraphs


class ScanAmendments(TestCase):
    def setUp(self):
        self.lines = ["Part 1: Facts", "5. The plaintiff shipped the goods.", "6- 7. 대금 due.",
                      "8. Payment was late.", "9. Interest accrued."]
        reading = pdf_review_geometry._ocr({"lines": [
            {"text": text, "confidence": .8,
             "polygon": [[0, y], [.8, y], [.8, y + .08], [0, y + .08]]}
            for y, text in zip([.1, .2, .3, .4, .5], self.lines, strict=True)
        ]})
        reading["tokens"] = [[{"text": word} for word in text.split()] for text in self.lines]
        reading["suggestions"] = [dict(line=2, word=0, kind="struck"), dict(line=2, word=1, kind="underlined")]
        self.reading = reading

    def test_correction_and_confirmed_numbers_drive_comparison(self):
        page = pdf_review_geometry.corrected(self.reading, {"0": "Part 1: Fact", "2": "6.  7. 대금 was due."})
        marks = {1: pdf_scan.apply_marks(page, [0, 1])}
        pages = [(1, page["text"])]
        found = detect_paragraphs(pages, marks)
        self.assertEqual([p.label for p in found], ["5", "7", "8", "9"])
        p = found[1]
        new = ParagraphAnchor(id=20, label=p.label, part=p.part, page=p.page, source_offset=p.offset,
                              page_spans=p.page_spans, text=p.text, kind=ParagraphAnchor.Kind.PARAGRAPH)
        new.marks = for_paragraphs([new], pages, marks)[new.id]
        self.assertEqual((new.marks["old_label"], new.marks["label_added"]), ("6", True))
        self.assertEqual(new.effective_text, "대금 was due.")
        # A different old paragraph contains identical boilerplate at the new number.
        sixth = ParagraphAnchor(id=6, label="6", part=p.part, text="대금 due.")
        seventh = ParagraphAnchor(id=7, label="7", part=p.part, text=new.text)
        proposals = match_paragraphs(DocumentFamily(), DocumentFamilyVersion(), DocumentFamilyVersion(),
                                      [sixth, seventh], [new])
        match, = [m for m in proposals if m.new_paragraph_id == new.id]
        self.assertEqual((match.old_paragraph_id, match.kind, match.carry_links), (6, "changed", True))

    def test_suffix_correction_and_unselected_number(self):
        page = pdf_review_geometry.corrected(self.reading, {"2": "추가 6- 7. 대금 due."})
        marks = pdf_scan.apply_marks(page, [1])
        self.assertEqual(marks["struck"], [])
        a, b = marks["underlined"][0]
        self.assertEqual(page["text"][a:b], "7.")

    def test_bad_number_and_ambiguous_edits_do_not_inherit_a_mark(self):
        for text in ("8. 7. 대금 due.", "6. 6. 7. 대금 due.", "7. 대금 due."):
            page = pdf_review_geometry.corrected(self.reading, {"2": text})
            with self.assertRaises(ReviewUnavailable):
                pdf_scan.apply_marks(page, [0])

    def test_wrapped_strike_survives_heading_correction_only_when_contiguous(self):
        old = "Title\n6. Removed\nsecond line\n7. New"
        span = pdf_marks.merge_ranges([[6, 16], [17, 28]], old)
        self.assertEqual(span, [[6, 28]])
        geom = {"marks": {"struck": span}}
        shifted = pdf_review_geometry.remap_marks(geom, old, old.replace("Title", "제목"))
        self.assertEqual(shifted["marks"]["struck"], [[3, 25]])
        self.assertEqual(geom["marks"]["struck"], [[6, 28]])
        for changed in ("inserted\nsecond line", "second line\nsecond line", "different"):
            with self.assertRaises(ReviewUnavailable):
                pdf_review_geometry.remap_marks(geom, old, old.replace("second line", changed))

    def test_repeated_label_uses_the_right_part_and_keeps_a_pure_renumbering(self):
        old = [ParagraphAnchor(id=i, part=f"Part {i}", label="6", text="Repeated wording.") for i in [1, 2]]
        new = ParagraphAnchor(id=3, label="7", text="Repeated wording.", part="Part 2",
                              marks={"old_label": "6", "label_added": True})
        proposals = match_paragraphs(DocumentFamily(), DocumentFamilyVersion(), DocumentFamilyVersion(), old, [new])
        pair, = [m for m in proposals if m.new_paragraph_id == new.id]
        self.assertEqual((pair.old_paragraph_id, pair.kind, pair.carry_links), (2, "renumbered", True))
        new.part = ""
        ambiguous = match_paragraphs(DocumentFamily(), DocumentFamilyVersion(), DocumentFamilyVersion(), old, [new])
        self.assertFalse(any(m.carry_links for m in ambiguous))

    def test_two_new_numbers_claiming_one_old_number_need_review(self):
        old = ParagraphAnchor(id=1, label="6", text="Repeated wording.")
        new = [ParagraphAnchor(id=i, label=str(i), text=old.text, marks={"old_label": "6", "label_added": True})
               for i in (7, 8)]
        proposals = match_paragraphs(DocumentFamily(), DocumentFamilyVersion(), DocumentFamilyVersion(), [old], new)
        self.assertFalse(any(m.carry_links for m in proposals))

    def test_correcting_punctuation_preserves_word_boxes_but_new_words_get_line_extent(self):
        for row in self.reading["tokens"]:
            for i, word in enumerate(row):
                word["box"] = [i / 10, .1, (i + 1) / 10, .2]
        page = pdf_review_geometry.corrected(self.reading, {"2": "6.  7. 대금 due."})
        text = page["text"]
        boxes = {text[a:b]: box for a, b, *box in pdf_scan.word_boxes(page)}
        self.assertEqual(boxes["7."], [.1, .1, .2, .2])
        page = pdf_review_geometry.corrected(page, {"2": "6. 7. 대금 was due."})
        self.assertIn(page["words"][2], pdf_scan.word_boxes(page))
        self.assertEqual(page["lines"][2]["reviewed_from"], self.lines[2])

    def test_excerpt_can_start_or_end_at_a_confirmed_renumbering(self):
        for pair in ("6.7.", "6- 7.", "6.  7."):
            text = f"5. First sentence.\n{pair} Payment was due."
            at = text.index(pair)
            marks = {1: {"struck": [[at, at + 2]]}}
            found = detect_paragraphs([(1, text)], marks)
            self.assertEqual([(p.label, p.said) for p in found],
                             [("5", "First sentence."), ("7", "Payment was due.")])
        self.assertEqual(detect_paragraphs([(1, "5. Amount due.\n7. Another amount.")]), [])
