"""Invented email fixtures for tests and the demo seed. Never real correspondence.

All addresses use the reserved .invalid top-level domain.
"""

import io
from email.message import EmailMessage

from PIL import Image, ImageDraw

from caseorg_core.documents.fixtures import text_pdf

NORTHGATE = "Northgate Approvals <approvals@northgate.example.invalid>"
JORDAN = "Jordan Lee <jordan.lee@example.invalid>"
CONSULTANT = "Envelope Consultant <consultant@harbour-envelope.example.invalid>"
SEOUL = "Min-ji Park <minji.park@seoul-design.example.invalid>"

ID_A = "<thread-a.20240503@northgate.example.invalid>"
ID_B = "<reply-b.20240506@example.invalid>"
ID_C = "<fork-c.20240507@harbour-envelope.example.invalid>"
ID_E = "<seoul-e.20240504@seoul-design.example.invalid>"
TRACKER = "https://tracker.example.invalid/p.gif"
CSS_URL = "https://tracker.example.invalid/bg.png"


def png(text: str = "site photo", size=(160, 60)) -> bytes:
    img = Image.new("RGB", size, (230, 240, 250))
    ImageDraw.Draw(img).text((8, 22), text, fill=(20, 40, 90))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def consultant_pdf() -> bytes:
    return text_pdf([["Consultant review of balcony membrane drawings (synthetic)",
                      "Finding: the drawings omit the drainage detail at the door sill.",
                      "Recommendation: request a revised drawing before approval."]],
                    title="Consultant review (synthetic)")


def schedule_pdf() -> bytes:
    return text_pdf([["Revised schedule of work (synthetic)", "Week 1: remove membrane", "Week 2: install drainage"]],
                    title="Revised schedule (synthetic)")


def invoice_pdf(n: int) -> bytes:
    return text_pdf([[f"Invoice {1000 + n} (synthetic)", f"Membrane repair stage {n}", f"Amount: ${n * 1100}"]],
                    title=f"Invoice {n} (synthetic)")


def email_a() -> bytes:
    """Plain + HTML alternatives, inline CID image, PDF attachment, remote pixel and CSS url()."""
    m = EmailMessage()
    m["From"] = NORTHGATE
    m["To"] = JORDAN
    m["Subject"] = "Renovation approval: consultant review"
    m["Date"] = "Fri, 03 May 2024 16:05:00 -0700"
    m["Message-ID"] = ID_A
    m.set_content(
        "Dear Jordan,\n\n"
        "Our consultant has reviewed the balcony membrane drawings. The review is attached.\n"
        "The approval request remains pending until a revised drawing is received.\n\n"
        "-- \nProperty Manager, Northgate (synthetic)\n"
    )
    m.add_alternative(
        "<html><head><style>body{background:url(" + CSS_URL + ")}</style></head><body>"
        "<p>Dear Jordan,</p>"
        "<p style=\"color:#123;background-image:url(" + CSS_URL + ")\">Our consultant has reviewed the "
        "balcony membrane drawings. The review is attached.</p>"
        "<p><img src=\"cid:site-photo@northgate.example.invalid\" alt=\"Site photo\"></p>"
        "<p>The approval request remains pending until a revised drawing is received.</p>"
        "<img src=\"" + TRACKER + "\" width=\"1\" height=\"1\">"
        "<script>document.title='x'</script>"
        "<form action=\"https://forms.example.invalid/\"><input name=\"q\"></form>"
        "<p><a href=\"https://portal.example.invalid/approvals\">Approval portal</a></p>"
        "</body></html>",
        subtype="html",
    )
    m.get_payload()[1].add_related(png(), "image", "png", cid="<site-photo@northgate.example.invalid>",
                                   filename="site-photo.png", disposition="inline")
    m.add_attachment(consultant_pdf(), maintype="application", subtype="pdf", filename="consultant-review.pdf")
    return bytes(m)


def email_b() -> bytes:
    m = EmailMessage()
    m["From"] = JORDAN
    m["To"] = NORTHGATE
    m["Subject"] = "Re: Renovation approval: consultant review"
    m["Date"] = "Mon, 06 May 2024 09:12:00 -0700"
    m["Message-ID"] = ID_B
    m["In-Reply-To"] = ID_A
    m["References"] = ID_A
    m.set_content(
        "Thank you. I will ask the designer for a revised drawing this week.\n\n"
        "On Fri, May 3, 2024 at 4:05 PM Northgate Approvals wrote:\n"
        "> Our consultant has reviewed the balcony membrane drawings.\n"
        "> The approval request remains pending until a revised drawing is received.\n"
    )
    return bytes(m)


def email_c() -> bytes:
    """A second reply to (a): a fork, carrying an attachment found nowhere else."""
    m = EmailMessage()
    m["From"] = CONSULTANT
    m["To"] = NORTHGATE
    m["Cc"] = JORDAN
    m["Subject"] = "Re: Renovation approval: consultant review"
    m["Date"] = "Tue, 07 May 2024 11:40:00 -0700"
    m["Message-ID"] = ID_C
    m["In-Reply-To"] = ID_A
    m["References"] = ID_A
    m.set_content("A revised schedule of work is attached for the drainage detail.\n\n-- \nEnvelope Consultant\n")
    m.add_attachment(schedule_pdf(), maintype="application", subtype="pdf", filename="revised-schedule.pdf")
    return bytes(m)


def email_d() -> bytes:
    """No Message-ID, two attachments with the same filename, and an attached message."""
    inner = EmailMessage()
    inner["From"] = NORTHGATE
    inner["To"] = "Accounts <accounts@harbour-envelope.example.invalid>"
    inner["Subject"] = "Invoice query"
    inner["Date"] = "Wed, 08 May 2024 10:00:00 -0700"
    inner["Message-ID"] = "<inner-invoice-query@northgate.example.invalid>"
    inner.set_content("Please confirm which invoice covers the drainage work.\n")
    inner.add_attachment(invoice_pdf(3), maintype="application", subtype="pdf", filename="invoice.pdf")

    m = EmailMessage()
    m["From"] = CONSULTANT
    m["To"] = JORDAN
    m["Subject"] = "Fwd: Invoice query"
    m["Date"] = "Thu, 09 May 2024 08:15:00 -0700"
    m.set_content("Forwarding the invoice query with both invoices.\n")
    m.add_attachment(invoice_pdf(1), maintype="application", subtype="pdf", filename="invoice.pdf")
    m.add_attachment(invoice_pdf(2), maintype="application", subtype="pdf", filename="invoice.pdf")
    m.add_attachment(inner)
    return bytes(m)


def email_e() -> bytes:
    """Sent 08:30 on May 4 in Seoul (+09:00) = 23:30 UTC on May 3."""
    m = EmailMessage()
    m["From"] = SEOUL
    m["To"] = JORDAN
    m["Subject"] = "Revised drawing for the sill detail"
    m["Date"] = "Sat, 04 May 2024 08:30:00 +0900"
    m["Message-ID"] = ID_E
    m.set_content("The revised drawing will be ready on Monday, Seoul time.\n\nMin-ji\n")
    return bytes(m)


def mbox_archive() -> bytes:
    """Two messages; the first body has a line escaped as '>From ' that must not split it."""
    one = (
        b"From jordan.lee@example.invalid Fri May 10 09:00:00 2024\n"
        b"From: Jordan Lee <jordan.lee@example.invalid>\n"
        b"To: Northgate Approvals <approvals@northgate.example.invalid>\n"
        b"Subject: Site visit notes\n"
        b"Date: Fri, 10 May 2024 09:00:00 -0700\n"
        b"Message-ID: <mbox-1@example.invalid>\n"
        b"\n"
        b"Notes from the site visit.\n"
        b">From the balcony the drain outlet is blocked.\n"
        b"\n"
    )
    two = (
        b"From approvals@northgate.example.invalid Fri May 10 15:30:00 2024\n"
        b"From: Northgate Approvals <approvals@northgate.example.invalid>\n"
        b"To: Jordan Lee <jordan.lee@example.invalid>\n"
        b"Subject: Re: Site visit notes\n"
        b"Date: Fri, 10 May 2024 15:30:00 -0700\n"
        b"Message-ID: <mbox-2@northgate.example.invalid>\n"
        b"In-Reply-To: <mbox-1@example.invalid>\n"
        b"\n"
        b"Thank you, noted.\n"
    )
    return one + two


def malformed() -> bytes:
    """Declares multipart but the boundary never appears; Date cannot be read."""
    return (
        b"From: Broken Sender <broken@example.invalid>\r\n"
        b"To: jordan.lee@example.invalid\r\n"
        b"Subject: Malformed structure\r\n"
        b"Date: someday soon\r\n"
        b"MIME-Version: 1.0\r\n"
        b"Content-Type: multipart/mixed; boundary=\"never-used\"\r\n"
        b"\r\n"
        b"This text sits outside any part.\r\n"
    )


def encrypted() -> bytes:
    return (
        b"From: Sender <s@example.invalid>\r\nTo: r@example.invalid\r\nSubject: Sealed\r\n"
        b"Message-ID: <sealed@example.invalid>\r\nMIME-Version: 1.0\r\n"
        b"Content-Type: application/pkcs7-mime; smime-type=enveloped-data; name=smime.p7m\r\n"
        b"Content-Transfer-Encoding: base64\r\n\r\nMIAGCSqGSIb3DQEHA6CAMIACAQAxggE=\r\n"
    )


def deeply_nested(levels: int = 30) -> bytes:
    msg = EmailMessage()
    msg["Subject"] = "level 0"
    msg.set_content("innermost")
    for i in range(1, levels + 1):
        outer = EmailMessage()
        outer["From"] = "nest@example.invalid"
        outer["Subject"] = f"level {i}"
        outer.set_content(f"wrapper {i}")
        outer.add_attachment(msg)
        msg = outer
    return bytes(msg)


def with_attachment(subject: str, message_id: str, data: bytes, filename: str) -> bytes:
    m = EmailMessage()
    m["From"] = JORDAN
    m["To"] = NORTHGATE
    m["Subject"] = subject
    m["Date"] = "Mon, 13 May 2024 10:00:00 -0700"
    m["Message-ID"] = message_id
    m.set_content(f"{subject}: see attached.\n")
    maintype, _, subtype = ("application/pdf" if filename.endswith(".pdf") else "text/plain").partition("/")
    m.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return bytes(m)


def outlook_msg() -> bytes:
    """A synthetic Outlook .msg replying to (b), with a PDF and an inline image (built, never real)."""
    from datetime import datetime, timezone

    from .msg_builder import Att, Msg, build

    return build(Msg(
        subject="RE: Renovation approval: consultant review",
        body="I can attend the site on Thursday to check the sill detail.\n\n"
             "On Mon, May 6, 2024 Jordan Lee wrote:\n> I will ask the designer for a revised drawing this week.\n",
        html=b'<html><body><p>I can attend the site on <b>Thursday</b> to check the sill detail.</p>'
             b'<p><img src="cid:sill-sketch" alt="Sill sketch"></p></body></html>',
        message_id="<outlook-reply@harbour-envelope.example.invalid>",
        in_reply_to=ID_B,
        sender_name="Envelope Consultant", sender_email="consultant@harbour-envelope.example.invalid",
        to=[("Jordan Lee", "jordan.lee@example.invalid")],
        sent=datetime(2024, 5, 8, 18, 0, tzinfo=timezone.utc),
        attachments=[
            Att(filename="site-visit-plan.pdf", data=text_pdf([["Site visit plan (synthetic)", "Thursday 10:00"]]),
                mime="application/pdf"),
            Att(filename="sill-sketch.png", data=png("sill sketch"), mime="image/png", content_id="sill-sketch",
                hidden=True),
        ],
    ))


ALL = {"a": email_a, "b": email_b, "c": email_c, "d": email_d, "e": email_e}
