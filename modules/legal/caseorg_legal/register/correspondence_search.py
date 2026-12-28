"""Apply the correspondence list's filters to records written in this case."""

from caseorg_core.correspondence.services.search import ParsedMailQuery
from caseorg_core.extraction.pdf import normalize_for_search

from .correspondence_models import CorrespondenceEntry as Entry


def written_entries(entries, query: ParsedMailQuery):
    """Tracked messages already have a row in the mailbox, subject to its visibility checks."""
    if (query.notices or query.scopes or query.privilege or query.has_attachment is not None
            or any(role == "bcc" for role, _ in query.copied)):
        # No message metadata or evidence privilege assessment on a written entry.
        return entries.none()
    entries = entries.filter(source_email__isnull=True)
    if query.kind == "other":
        entries = entries.filter(channel__in=(Entry.Channel.MEMO, Entry.Channel.OTHER))
    elif query.kind:
        entries = entries.filter(channel=query.kind)
    if query.direction == "sent":
        entries = entries.filter(direction=Entry.Direction.OUTGOING, status=Entry.Status.SENT)
    elif query.direction == "received":
        entries = entries.exclude(direction=Entry.Direction.OUTGOING).filter(status=Entry.Status.RECEIVED)
    # A letter's date and its signature date do not establish when it was sent.
    if query.after:
        entries = entries.filter(sent_on__gte=query.after)
    if query.before:
        entries = entries.filter(sent_on__lte=query.before)
    return entries


def _people(entries):
    for person in entries:
        yield person.get("name", "")
        yield person.get("email", "")
        yield from person.get("member_names", [])


def _all_in(terms, values):
    if not terms:
        return True
    fields = [normalize_for_search(v) for v in values if v]
    return all(any(normalize_for_search(term) in field for field in fields) for term in terms)


def matches(row: dict, body: str, query: ParsedMailQuery) -> bool:
    """Search only the displayed participants and references, plus the letter's own full text."""
    if not _all_in(query.subject_terms, [row["subject"]]):
        return False
    if not _all_in(query.from_terms, _people(row["from_entries"])):
        return False
    if not _all_in(query.to_terms, _people(row["to_entries"] + row["cc_entries"])):
        return False
    if not _all_in([who for _, who in query.copied], _people(row["cc_entries"])):
        return False
    if not query.text:
        return True
    term = normalize_for_search(query.text.strip('"“”'))
    if not term:
        return False
    fields = [
        row["subject"], row["notes"], row["classification_label"],
        *(ref["label"] for ref in (row["source_email"], row["promoted_evidence"]) if ref),
        *_people(row["from_entries"] + row["to_entries"] + row["cc_entries"]),
        body,
    ]
    return any(term in normalize_for_search(text) for text in fields if text)
