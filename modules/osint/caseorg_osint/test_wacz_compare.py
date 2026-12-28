from datetime import datetime, timedelta, timezone
from hashlib import sha256
from types import SimpleNamespace
from unittest import TestCase

from .wacz_compare import compare_captures
from .wacz_fixture import sample_wacz
from .wacz_format import WaczPage, read_wacz
from .wacz_records import WaczResponse


class CaptureComparisonTests(TestCase):
    def test_date_specific_text_link_and_same_url_resource_changes(self):
        base = "https://register.example.test/"
        old = WaczPage(1, "Survey", base, datetime(2024, 5, 1, tzinfo=timezone.utc))
        new = WaczPage(2, "Survey", base, old.captured_at + timedelta(days=1))
        records = {}
        for page, word, dest, color in ((old, "opened", "pier", "navy"), (new, "closed", "jetty", "teal")):
            html = (f'<link rel="stylesheet" href="/map.css"><p>{"Survey " * 1400}office {word}.</p>'
                    f'<a href="/{dest}">Details</a><a href="#{word}">Current section</a>').encode()
            records[base, page.captured_at] = WaczResponse(base, page.captured_at, 200, "text/html", html)
            css = f"p {{color:{color}}}".encode()
            records[base + "map.css", page.captured_at] = WaczResponse(base + "map.css", page.captured_at, 200, "text/css", css)
        archive = SimpleNamespace(pages=(old, new), lookup=lambda url, at: records.get((url, at)),
                                  page_response=lambda page: records.get((page.url, page.captured_at)))
        result = compare_captures(archive, old, archive, new)
        self.assertTrue(result["payload"]["changed"])
        self.assertEqual(result["text"]["status"], "changed")
        row, = result["text"]["changes"]
        self.assertIn("office opened.", row["before"])
        self.assertIn("office closed.", row["after"])
        asset, = result["resources"]["changes"]
        self.assertEqual(asset["url"], base + "map.css")
        self.assertEqual(asset["after"]["sha256"], sha256(b"p {color:teal}").hexdigest())
        self.assertNotEqual(asset["before"]["sha256"], asset["after"]["sha256"])
        self.assertEqual(result["links"]["added"], [base + "#closed", base + "jetty"])
        self.assertEqual(result["links"]["removed"], [base + "#opened", base + "pier"])

    def test_missing_visit_is_never_reported_as_removed_content(self):
        archive = read_wacz(sample_wacz(omit_second=True))
        old, missing = archive.pages
        result = compare_captures(archive, old, archive, missing)
        self.assertIsNone(result["payload"]["changed"])
        self.assertEqual(result["payload"]["after"]["state"], "missing")
        self.assertEqual((result["text"]["status"], result["text"]["changes"]), ("unavailable", []))
        self.assertEqual((result["resources"]["complete"], result["resources"]["changes"]), (False, []))
        self.assertFalse(result["links"]["complete"])
        self.assertTrue(result["limitations"]["after"])
