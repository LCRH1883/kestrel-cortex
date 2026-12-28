from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents import scope
from .models import Investigation


def word_file():
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    document = Document()
    document.add_heading("Harbour contract", 1)
    paragraph = document.add_paragraph("Delivery is due in May.")
    deleted = OxmlElement("w:del")
    run, text = OxmlElement("w:r"), OxmlElement("w:delText")
    text.text = "The price is secret."
    run.append(text)
    deleted.append(run)
    paragraph._p.append(deleted)
    table = document.add_table(rows=2, cols=2)
    for row, values in enumerate((("Supplier", "Amount"), ("Fir Example", "4,000"))):
        for column, value in enumerate(values):
            table.cell(row, column).text = value
    document.sections[0].header.paragraphs[0].text = "Draft header"
    out = BytesIO()
    document.save(out)
    return out.getvalue()


def workbook():
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Payments"
    sheet.append(["Payee", "Amount"])
    sheet.append([None, None])
    sheet.append(["Harbour Workshop", 4200])
    sheet.append(["Fir Example", 310])
    sheet["B6"] = "=B3+B4"
    hidden = book.create_sheet("Side account")
    hidden.append(["Quiet Holdings", 99])
    hidden.sheet_state = "hidden"
    out = BytesIO()
    book.save(out)
    return out.getvalue()


EMAIL = (b"From: Ada Reed <ada@example.test>\r\nTo: Records <records@example.test>\r\n"
         b"Date: Tue, 01 Dec 2026 09:30:00 +0900\r\nSubject: =?utf-8?b?7ZWt66eM?= notice\r\n"
         b"MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=b1\r\n\r\n"
         b"--b1\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nThe berth moved on Friday.\r\n"
         b"--b1\r\nContent-Type: text/plain\r\nContent-Disposition: attachment; filename=\"berths.txt\"\r\n\r\n"
         b"Berth 7\r\n--b1--\r\n")


class DocumentReadingTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(folder.name)))
        self.owner = get_user_model().objects.create_user(username="document-reader")
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Harbour")
        self.client.force_login(self.owner)
        self.base = f"/api/investigations/{self.inv.pk}/originals"

    def upload(self, data, filename):
        response = self.client.post(self.base, {"request_id": str(uuid4()), "file": SimpleUploadedFile(filename, data)})
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def page(self, receipt, number=1):
        return self.client.get(f"{self.base}/{receipt['id']}/pages/{number}").json()

    def cite(self, receipt, number, quote):
        start = self.page(receipt, number)["text"].index(quote)
        anchor = self.client.post(f"{self.base}/{receipt['id']}/anchors", {
            "kind": "text", "page": number, "start": start, "end": start + len(quote),
        }, content_type="application/json").json()
        self.assertEqual(anchor["quote"], quote)
        self.assertEqual(scope.verify_anchor(anchor["id"], self.inv, self.owner).quote, quote)
        return anchor["locator"]

    def test_assistant_filters_unmatched_quotes_and_rechecks_access(self):
        from unittest.mock import patch
        import json
        from . import local_assistant

        source = self.upload(b"Harbour Works bought Pier Services. Private appendix", "notice.txt")
        original = f"{self.base}/{source['id']}"
        anchor = self.client.post(original + "/anchors", {"kind": "text", "page": 1, "start": 0, "end": 13},
                                  content_type="application/json").json()
        url = f"/api/investigations/{self.inv.pk}/citations/{anchor['id']}/assist"
        def run():
            return self.client.post(url, {"task": "suggest"}, content_type="application/json")

        items = [{"kind": "entity", "quote": name, "label": name} for name in ("Harbour Works", "Other")]
        replies = [{"models": [{"name": local_assistant.MODELS[0]}]}, {"model_info": {"family": "qwen"}},
                   {"message": {"content": json.dumps({"items": items})}}]
        with patch.object(local_assistant, "call", side_effect=replies) as call:
            self.assertEqual(run().json()["items"], items[:1])
            self.assertEqual(call.call_args.args[1]["messages"][1]["content"], "Harbour Works")

        def revoke(*args):
            self.client.patch(original, {"read_allowed": False}, content_type="application/json")
            return {"items": items}
        with patch.object(local_assistant, "ask", side_effect=revoke) as ask:
            self.assertEqual(run().status_code, 404)
            self.assertEqual(run().status_code, 404)
            ask.assert_called_once()

    def test_word_text_tables_and_omissions(self):
        receipt = self.upload(word_file(), "contract.docx")
        self.assertEqual((receipt["text_status"], receipt["page_count"]), ("ready", 1))
        page = self.page(receipt)
        self.assertEqual(page["label"], "Document text")
        self.assertEqual(page["text"], "Harbour contract\n\nDelivery is due in May.\n\nSupplier\tAmount\nFir Example\t4,000\n")
        self.assertIn("leaves out 1 deletion", receipt["reading_note"])
        self.assertIn("headers or footers", receipt["reading_note"])
        self.assertTrue(self.cite(receipt, 1, "due in May").startswith("Document text, characters "))
        found = self.client.get(self.base + "?q=fir example").json()["originals"]
        self.assertEqual([row["match_page"] for row in found], [1])

    def test_workbook_rows_hidden_content_and_formulas(self):
        receipt = self.upload(workbook(), "payments.xlsx")
        self.assertEqual((receipt["text_status"], receipt["page_count"]), ("ready", 2))
        self.assertEqual([self.page(receipt, n)["label"] for n in (1, 2)], ["Sheet “Payments”", "Hidden sheet “Side account”"])
        text = self.page(receipt)["text"]
        self.assertIn("Harbour Workshop\t4200\nFir Example\t310\n", text)
        self.assertIn("1 hidden sheet", receipt["reading_note"])
        self.assertIn("1 formula had no saved result", receipt["reading_note"])
        self.assertNotIn("shown as the result", receipt["reading_note"])
        self.assertIn("Sheet “Payments”, row 3, characters ", self.cite(receipt, 1, "Harbour Workshop\t4200"))
        self.assertIn("rows 3–4, ", self.cite(receipt, 1, "4200\nFir Example"))
        self.assertIn("rows 3–4, ", self.cite(receipt, 1, "Harbour Workshop\t4200\nF"))
        self.assertIn("row 3, ", self.cite(receipt, 1, "Harbour Workshop\t4200\n"))
        self.assertIn("Hidden sheet “Side account”, row 1", self.cite(receipt, 2, "Quiet Holdings"))

    def test_email_headers_body_and_attachments(self):
        receipt = self.upload(EMAIL, "notice.eml")
        self.assertEqual(receipt["text_status"], "ready")
        self.assertEqual(self.page(receipt), {"number": 1, "label": "Email", "text": (
            "From: Ada Reed <ada@example.test>\nTo: Records <records@example.test>\n"
            "Date: Tue, 01 Dec 2026 09:30:00 +0900\nSubject: 항만 notice\n\nThe berth moved on Friday.\n")})
        self.assertIn("1 attachment not included in this reading: berths.txt (7 bytes)", receipt["reading_note"])
        self.assertTrue(self.cite(receipt, 1, "moved on Friday").startswith("Email, characters "))

    def test_outlook_message(self):
        from caseorg_core.correspondence.msg_builder import Msg, build

        data = build(Msg(subject="Berth list", body="Berth 7 is closed.", sender_name="Ada Reed",
                         sender_email="ada@example.test", to=[("Records", "records@example.test")],
                         sent=datetime(2026, 12, 1, 0, 30, tzinfo=timezone.utc)))
        receipt = self.upload(data, "berths.msg")
        self.assertEqual(receipt["text_status"], "ready", receipt["reading_note"])
        text = self.page(receipt)["text"]
        for expected in ("ada@example.test", "records@example.test", "Subject: Berth list", "Berth 7 is closed."):
            self.assertIn(expected, text)
        self.assertIn("no delivery headers", receipt["reading_note"])

    def test_unreadable_documents_are_still_preserved(self):
        cases = ((b"not a package", "broken.docx", "could not be read"), (b"not a workbook", "broken.xlsx", "workbook"),
                 (b"plain words only", "empty.eml", "no email headers"), (b"\xd0\xcf", "old.doc", ".docx"))
        for data, name, reason in cases:
            with self.subTest(name=name):
                receipt = self.upload(data, name)
                self.assertEqual((receipt["text_status"], receipt["page_count"]), ("unavailable", 0))
                self.assertIn(reason, receipt["reading_note"])
                stream = self.client.get(f"{self.base}/{receipt['id']}/file").streaming_content
                self.assertEqual(b"".join(stream), data)
