"""Synthetic correspondence for the demo: a short thread with a fork, a forwarded invoice query,
a date that crosses UTC midnight and a small MBOX archive. Idempotent (fixed request ids)."""

import io

from django.db import transaction
from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Acquisition, EvidenceItem

from . import fixtures
from .models import (
    Conversation,
    ConversationLink,
    Correspondence,
    CorrespondenceParticipant,
    EmailMessage,
    MimePart,
    SourceMessageOccurrence,
)
from .services.ingest import MailOptions, import_mail_file

M = Acquisition.Method


def seed(user) -> list[str]:
    c1, c2 = Proceeding.objects.get(code="C1"), Proceeding.objects.get(code="C2")
    options = MailOptions(proceeding=c1, received_from="Jordan Lee's mailbox export", custodian=
                          "jordan.lee@example.invalid", method=M.OWN_RECORDS, synthetic=True)
    out, labels = [], {}
    for key, build in fixtures.ALL.items():
        res = import_mail_file(user=user, stream=io.BytesIO(build()), filename=f"email-{key}.eml",
                               request_id=f"seed-mail-{key}-c1", options=options)
        labels[key] = res.label
        out.append(f"{res.label}: email ({key}) in C1, {len(res.children)} attachment item(s)")

    res = import_mail_file(user=user, stream=io.BytesIO(fixtures.outlook_msg()), filename="consultant-reply.msg",
                           request_id="seed-mail-msg-c1", options=options)
    out.append(f"{res.label}: Outlook .msg in C1 ({res.parse_status}), {len(res.children)} attachment item(s)")

    # The reply (b), independently obtained for C2: separate per-case item, blob, acquisition and grant.
    res_b_c2 = import_mail_file(user=user, stream=io.BytesIO(fixtures.email_b()), filename="reply (own copy).eml",
                                request_id="seed-mail-b-c2",
                                options=MailOptions(proceeding=c2, received_from="Northgate, list of documents",
                                                    method=M.DOCUMENT_DISCLOSURE, synthetic=True))
    out.append(f"{res_b_c2.label}: independently acquired for C2 (its C1 copy {labels['b']} and parent stay C1-only)")

    res = import_mail_file(user=user, stream=io.BytesIO(fixtures.mbox_archive()), filename="site-visit.mbox",
                           request_id="seed-mail-mbox-c1", options=options)
    out.append(f"{res.label}: MBOX archive in C1 with {len(res.messages)} archive-derived message(s)")
    return out


@transaction.atomic
def remove_synthetic() -> int:
    items = EvidenceItem.objects.filter(is_synthetic=True)
    messages = EmailMessage.objects.filter(correspondence__evidence_item__in=items)
    ConversationLink.objects.filter(Q(source__in=messages) | Q(target__in=messages)).delete()
    MimePart.objects.filter(message__in=messages).update(parent=None)
    MimePart.objects.filter(message__in=messages).delete()
    MimePart.objects.filter(child_item__in=items).update(child_item=None)
    count = messages.count()
    messages.delete()
    CorrespondenceParticipant.objects.filter(correspondence__evidence_item__in=items).delete()
    Correspondence.objects.filter(evidence_item__in=items).delete()
    SourceMessageOccurrence.objects.filter(
        Q(acquisition__evidence_item__in=items) | Q(archive_acquisition__evidence_item__in=items)
    ).delete()
    Conversation.objects.filter(messages__isnull=True).delete()
    return count
