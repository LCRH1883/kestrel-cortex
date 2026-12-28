"""Synthetic secondary readings. No model, documents or database required."""

from unittest import TestCase

from . import pdf_handwriting


class HandwritingUnitsTests(TestCase):
    def test_changed_units_are_review_only(self):
        cases = [
            ("Delivery by 9 a.m. today.", "Delivery by 9 p.m. today."),
            ("We agreed on 2 million dollars.", "We agreed on 2 billion dollars."),
            ("Pay within 30 days.", "Pay within 30 months."),
            ("The amount was 500 dollars.", "The amount was 500 euros."),
            ("The fee was 10 percent.", "The fee was 10 dollars."),
            ("회의는 오전 9 시입니다.", "회의는 오후 9 시입니다."),
            ("총 지급액은 5 만 원입니다.", "총 지급액은 5 억 원입니다."),
            ("2 days", "2 months"),
            ("10 AM", "10 PM"),
            ("계약 기간은 3 개월입니다.", "계약 기간은 3 년입니다."),
            ("Amount due 5 만원", "Amount due 5 억원"),
        ]
        for first, second in cases:
            with self.subTest(first=first):
                line = {"text": first}
                pdf_handwriting.compare({"lines": [line]}, second)
                self.assertEqual(line, {"text": first, "alternative": second, "disagreement": True})

    def test_wrapped_transcript_cannot_replace_a_unit(self):
        first = "Please return the completed form within 30 days."
        lines = [{"text": first}, {"text": "The original is attached."},
                 {"text": "Thanks for your time."}, {"text": "Please confirm on receipt."}]
        transcript = " ".join(line["text"] for line in lines).replace("days.", "months.")
        pdf_handwriting.compare({"lines": lines}, transcript)
        self.assertEqual(lines[0]["text"], first)

    def test_ambiguous_short_readings_are_not_paired(self):
        line = {"text": "2 days"}
        pdf_handwriting.compare({"lines": [line]}, "2 years\n2 years")
        self.assertEqual(line, {"text": "2 days"})

    def test_unrelated_spelling_corrections_still_work(self):
        for first, second in [
            ("We pald 30 dollars.", "We paid 30 dollars."),
            ("I an coming today.", "I am coming today."),
            ("We agreed to send by I July.", "We agreed to send by 7 July."),
        ]:
            with self.subTest(first=first):
                line = {"text": first}
                pdf_handwriting.compare({"lines": [line]}, second)
                self.assertEqual(line["text"], second)
                self.assertEqual(line["original"], first)
