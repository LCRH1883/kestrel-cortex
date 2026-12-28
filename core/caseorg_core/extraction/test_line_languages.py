"""Language choices for offline line suggestions, without loading an OCR model."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock, patch

from . import page_ocr


class LineLanguageTests(TestCase):
    def test_amount_crop_excludes_next_column_and_row(self):
        # The old crop read the leading 7 of the next column as part of 125.
        neighbours = [(163, 87, 210, 101), (60, 103, 180, 117)]
        for margin in (6, 8):
            crop = page_ocr.line_crop((800, 240), (60, 87, 162, 101), neighbours, padding=margin)
            self.assertEqual(crop, (60-margin, 87-margin, 163, 103))

    def test_crop_uses_nearest_edge_in_every_direction_regardless_of_order(self):
        neighbours = [(5, 10, 25, 19), (5, 12, 25, 15), (47, 20, 78, 30),
                      (0, 20, 18, 29), (40, 20, 44, 27), (0, 35, 30, 42)]
        for boxes in (neighbours, reversed(neighbours)):
            self.assertEqual(page_ocr.line_crop((90, 60), (20, 20, 40, 30), boxes, padding=8),
                             (18, 19, 40, 35))

    def test_overlapping_boxes_remove_only_the_margins_they_cross(self):
        target = (60, 87, 162, 101)
        for margin in (6, 8):
            left, top, right, bottom = 60-margin, 87-margin, 162+margin, 101+margin
            for neighbour, expected in [
                ((160, 87, 210, 101), (left, top, 162, bottom)),
                ((10, 87, 62, 101), (60, top, right, bottom)),
                ((60, 70, 162, 89), (left, 87, right, bottom)),
                ((60, 99, 162, 120), (left, top, right, 101)),
                ((80, 90, 100, 95), (left, top, right, bottom)),
                ((40, 70, 170, 120), target),
            ]:
                with self.subTest(margin=margin, neighbour=neighbour):
                    self.assertEqual(page_ocr.line_crop((800, 240), target, [neighbour], padding=margin), expected)

    def test_page_edges_and_overlapping_lines_never_trim_target(self):
        neighbours = [(0, 0, 10, 15), (5, 12, 36, 24), (60, 1, 70, 4)]
        self.assertEqual(page_ocr.line_crop((80, 24), (1, 2, 32, 17), [], padding=8), (0, 0, 40, 24))
        self.assertEqual(page_ocr.line_crop((80, 24), (1, 2, 32, 17), neighbours, padding=8),
                         (1, 2, 32, 17))
        with self.assertRaises(ValueError):
            page_ocr.line_crop((80, 24), (32, 2, 32, 17), [], padding=8)

    def test_temporary_border_never_moves_highlights_outside_the_original_crop(self):
        result = {"width": 62, "height": 32, "schema": 1, "language": "en+ko", "status": "read",
                  "words": [{"line": 0, "box": box, "confidence": .95, "text": text, "mark": None}
                            for text, box in [("Amount", [3, 4, 30, 24]), ("125", [33, 8, 61, 30])]]}
        reading = page_ocr.validate(deepcopy(result), (62, 32), 60, 87, border=6)
        self.assertEqual((reading["width"], reading["height"]), (50, 20))
        self.assertEqual([word["box"] for word in reading["words"]], [[60, 87, 84, 105], [87, 89, 110, 107]])
        self.assertEqual(page_ocr.bounds(reading["lines"][0]["words"]), (60, 87, 110, 107))
        result["words"][0]["box"] = [0, 6, 6, 24]
        with self.assertRaisesRegex(ValueError, "outside the selected area"):
            page_ocr.validate(result, (62, 32), 60, 87, border=6)

    @patch.object(page_ocr, "installed", return_value="/test/reader")
    def test_solid_crops_skip_ocr_but_a_single_channel_change_is_preserved(self, installed):
        page = Mock(size=(100, 80))
        crop = page.crop.return_value.convert.return_value
        crop.width, crop.height, crop.mode = 50, 20, "RGBA"
        crop.getextrema.return_value = ((255, 255),) * 4
        region = (5, 10, 55, 30)
        with patch.object(page_ocr.subprocess, "Popen", side_effect=OSError("worker reached")) as launch:
            for language in page_ocr.LINE_LANGUAGES:
                result = page_ocr.recognize(page, region=region, program="test", language=language)
                self.assertEqual(result["words"], [])
                self.assertEqual(page_ocr.line_suggestion(result), "")
            launch.assert_not_called()
            crop.getextrema.return_value = ((255, 255), (254, 255), (255, 255), (255, 255))
            with self.assertRaisesRegex(OSError, "worker reached"):
                page_ocr.recognize(page, region=region, program="test")

    def test_line_language_must_match_the_worker_response(self):
        result = {"width": 50, "height": 20, "schema": 1, "language": "ko", "status": "read",
                  "words": [{"line": 0, "box": [2, 1, 48, 19], "confidence": .9, "text": "주문", "mark": None}]}
        for language in ("en", "en+ko", "unknown"):
            with self.assertRaises(ValueError):
                page_ocr.validate(result, (50, 20), language=language)
        reading = page_ocr.validate(result, (50, 20), 10, 90, language="ko")
        self.assertEqual(reading["lines"][0]["words"][0]["box"], [12, 91, 58, 109])

    def test_language_override_requires_a_line_and_known_model(self):
        for language, region in [("ko", None), ("en", None), ("other", (1, 1, 10, 10))]:
            with self.assertRaisesRegex(ValueError, "supported language"):
                page_ocr.recognize(None, region=region, language=language)

    def test_join_only_close_korean_syllables_without_changing_source_words(self):
        tokens = [("회", 8, 46), ("사", 56, 146), ("는", 107, 139), ("대", 165, 302),
                  ("금", 220, 265), ("을", 265, 297), ("받지", 321, 406), ("않았다.", 428, 580)]
        words = [{"text": text, "box": [x, 12, r, 60]} for text, x, r in tokens]
        row = {"text": " ".join(t for t, _, _ in tokens), "words": words}
        before = deepcopy(row)
        self.assertEqual(page_ocr.line_suggestion({"language": "ko", "lines": [row]}), "회사는 대금을 받지 않았다.")
        self.assertEqual(row, before)
        for language in ("en+ko", "en"):
            self.assertEqual(page_ocr.line_suggestion({"language": language, "lines": [row]}), row["text"])

    def test_preserve_negatives_numbers_and_currency(self):
        words = [{"text": t, "box": [i * 20, 0, i * 20 + 19, 20]}
                 for i, t in enumerate(["안", "해", "못", "해", "50", "원", "USD", "6."])]
        result = {"language": "ko", "lines": [{"words": words}]}
        self.assertEqual(page_ocr.line_suggestion(result), "안 해 못 해 50 원 USD 6.")
