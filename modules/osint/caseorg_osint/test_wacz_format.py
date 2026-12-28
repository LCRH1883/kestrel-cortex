from unittest import TestCase
from unittest.mock import patch

from .wacz_fixture import sample_wacz
from .wacz_format import WaczError, read_wacz


class WaczFormatTests(TestCase):
    def test_same_url_keeps_two_visits_and_missing_visit_stays_missing(self):
        archive = read_wacz(sample_wacz())
        first, second = archive.pages
        self.assertEqual((first.number, second.number, first.url), (1, 2, second.url))
        self.assertIn(b"station opened", archive.page_response(first).body)
        self.assertIn(b"station closed", archive.page_response(second).body)
        flag = archive.lookup("https://survey.example.test/flag.png", first.captured_at)
        self.assertEqual((flag.status, flag.content_type, flag.body[:8]), (200, "image/png", b"\x89PNG\r\n\x1a\n"))
        self.assertIsNone(archive.lookup("https://survey.example.test/missing.png", first.captured_at))
        partial = read_wacz(sample_wacz(omit_second=True))
        self.assertIsNone(partial.page_response(partial.pages[1]))
        skew = read_wacz(sample_wacz(first_page_date="2024-05-01T09:59:59.125Z"))
        self.assertEqual(skew.page_response(skew.pages[0]).captured_at, first.captured_at)
        distant = read_wacz(sample_wacz(first_page_date="2024-04-21T10:00:00Z"))
        self.assertIsNone(distant.page_response(distant.pages[0]))
        derived = read_wacz(sample_wacz(list_pages=False))
        self.assertEqual((derived.inferred_page_count, derived.omitted_page_count), (2, 0))
        self.assertTrue(all(p.inferred for p in derived.pages))
        self.assertEqual(derived.page_response(derived.pages[1]).body, archive.page_response(second).body)
        self.assertEqual(read_wacz(sample_wacz(list_pages=False, include_html=False)).pages, ())

    def test_manifest_fixity_and_expanded_warc_limit(self):
        with self.assertRaisesRegex(WaczError, "manifest hash"):
            read_wacz(sample_wacz(wrong_hash=True))
        with patch("caseorg_osint.wacz_records.MAX_WARC", 256), self.assertRaisesRegex(WaczError, "expanded WARC"):
            read_wacz(sample_wacz())
