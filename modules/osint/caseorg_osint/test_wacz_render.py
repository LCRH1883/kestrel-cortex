from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase

from .wacz_render import read_wacz_page_text, render_wacz_page


class ArchiveRenderTests(TestCase):
    def test_relative_styles_and_local_navigation_in_a_static_capture(self):
        now = datetime(2024, 1, 1, tzinfo=timezone.utc)
        home = "https://archive.example.test/"
        page = SimpleNamespace(url=home, number=1, title="Survey", captured_at=now)
        next_page = SimpleNamespace(url=home + "reports/log", number=2, title="Station log", captured_at=now)
        css = SimpleNamespace(url=home + "reports/style.css", captured_at=now, status=200, unavailable="", content_type="text/css",
                              body=b".entry {color: navy; background-image: url(mark.png)}")
        body = ('<head><base href="/reports/"><link rel="stylesheet" href="style.css"></head>'
                '<body><p class="entry" style="font-weight:bold">Caf\xe9 record</p>'
                '<a href="log">Station log</a><form><button>Search log</button></form></body>')
        record = SimpleNamespace(url=home, captured_at=now + timedelta(seconds=1), status=200, unavailable="", content_type="text/html; charset=iso-8859-1",
                                 body=body.encode("latin1"))
        archive = SimpleNamespace(pages=(page, next_page), page_response=lambda p: record,
                                  lookup=lambda url, at: css if url == css.url and at == record.captured_at else None)
        replay = render_wacz_page(archive, page)
        self.assertIn("Café record", replay["html"])
        self.assertIn(".entry{color:navy}", replay["html"])
        self.assertIn('style="font-weight:bold"', replay["html"])
        self.assertIn("default-src 'none'", replay["html"])
        for omitted in ("href=", "<form", "url(", "<button"):
            self.assertNotIn(omitted, replay["html"])
        self.assertEqual(replay["links"], [{"page": 2, "url": next_page.url, "title": "Station log"}])
        self.assertEqual(replay["missing"], [home + "reports/mark.png"])
        self.assertEqual(replay["status"], "partial")
        self.assertEqual(replay["response_at"], record.captured_at.isoformat())
        reading, partial = read_wacz_page_text(archive, page)
        self.assertIn("Café record", reading)
        self.assertFalse(partial)
