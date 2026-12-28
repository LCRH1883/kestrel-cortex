"""Load the permitted messages and passages that may belong together. Reads only what the caller allows."""

import re
from dataclasses import dataclass
from datetime import date

from django.db.models import Case, IntegerField, Q, Value, When
from django.utils import timezone

from caseorg_core.chats.models import ChatMessage
from caseorg_core.correspondence.models import CorrespondenceParticipant, EmailMessage
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from . import link_combination_values as values
from .link_combination_fact import Fact, Turn
from .link_combination_words import CONCEPTS

# Only standalone documents may be searched again from a translated or paraphrased clue.
DOCUMENT_KINDS = frozenset((
    DocumentVersion.Kind.PDF, DocumentVersion.Kind.DOCX, DocumentVersion.Kind.IMAGE,
    DocumentVersion.Kind.HTML, DocumentVersion.Kind.MARKDOWN,
))
MAX_SEEDS = 240
MAX_HOPS = 80
MAX_RUNS = 40
NEARBY = 12  # messages read on each side of a match
MAX_THREAD = 60
PASSAGE_LIMIT = 1000
_NOTES = ("footnote", "endnote", "comment", "sheet_row")
SPEAKER = re.compile(r"^(?P<who>[^\n:()]{2,60}) \((?P<day>\d{4}-\d{2}-\d{2})(?:[ T][\d:]{4,8})?\): ?", re.M)


@dataclass(frozen=True)
class Place:
    """Where a passage is, for citing it."""

    run: ExtractionRun
    block: SourceBlock
    start: int
    end: int


def _need_query(need) -> Q:
    if need.kind == "concept":
        return Q(search_text__regex=CONCEPTS[need.label][2].replace(r"\b", r"\y"))
    if need.kind == "amount":
        whole, units = need.value, need.value // 10_000 if need.value % 10_000 == 0 else 0
        forms = {f"{whole:,}", str(whole), *({f"{units:,}", str(units)} if units else ())}
        if units >= 10_000:
            forms |= {f"{units // 10_000}억"}
        return Q(search_text__regex=rf"(^|[^0-9,.])({'|'.join(sorted(forms))})($|[^0-9])")
    if need.kind == "word":
        return Q(search_text__regex=need.value.pattern)
    return Q(search_text__contains=need.label.casefold())


def _seed_blocks(fact: Fact, runs) -> list[dict]:
    """Blocks that say the most parts of the fact, then blocks that share a reference with them."""
    queries = [_need_query(need) for need in fact.needs]
    # Chat bodies need not repeat their sender. The normal block permission
    # and scope checks in _messages still apply to every candidate.
    writers = {n.label for n in fact.needs if n.kind == "word" and re.fullmatch(r"[가-힣]{2,}", n.label)}
    if writers:
        queries.append(Q(chat_message__sender__in=sorted(writers)))
    if not queries:
        return []
    either = Q()
    for query in queries:
        either |= query
    score = sum((Case(When(query, then=Value(1)), default=Value(0), output_field=IntegerField()) for query in queries),
                Value(0))
    blocks = SourceBlock.objects.filter(run_id__in=runs.values("pk")).exclude(block_type__in=_NOTES).exclude(text="")
    rows = list(blocks.filter(either).annotate(score=score).order_by("-score", "run_id", "order")
                .values("pk", "run_id", "order", "text")[:MAX_SEEDS])
    shared = sorted({ref for row in rows[:MAX_HOPS] for ref in values.identifiers(row["text"])
                     if re.search(r"-\d{2,}$|^[A-Z0-9]{7,}$", ref)})[:20]
    if shared:
        either = Q()
        for ref in shared:
            either |= Q(search_text__contains=ref.casefold())
        known = [row["pk"] for row in rows]
        rows += blocks.filter(either).exclude(pk__in=known).order_by("run_id", "order").values(
            "pk", "run_id", "order", "text")[:MAX_HOPS]
    return rows


def load_turns(fact: Fact, current: dict, reading_run_id, excluded, *, permitted_blocks) -> list[Turn]:
    runs = ExtractionRun.objects.filter(pk__in=current.values()).exclude(version__evidence_item__label__in=excluded)
    if reading_run_id is not None:
        runs = runs.filter(pk=reading_run_id)
    seeds: dict[int, list[int]] = {}
    for row in _seed_blocks(fact, runs):
        if row["run_id"] in seeds or len(seeds) < MAX_RUNS:
            seeds.setdefault(row["run_id"], []).append(row["order"])
    turns, mail = [], []
    for run in runs.filter(pk__in=seeds).select_related("version__evidence_item").order_by("version_id"):
        if run.version.kind == DocumentVersion.Kind.EMAIL:
            mail.append(run)
        else:
            turns.extend(_messages(run, seeds[run.pk], permitted_blocks))
    turns.extend(_mail(mail, runs, permitted_blocks))
    # The same words by the same writer on the same day are one passage, however many copies were received.
    # A repeat inside one thread stays: it may be a second request.
    seen, kept = {}, []
    for turn in turns:
        if turn.source is None or seen.setdefault((turn.author, turn.on, turn.text), turn.thread) == turn.thread:
            kept.append(turn)
    return kept


def _uncertain(block: SourceBlock) -> bool:
    return any(line.get("uncertain") for line in (block.geometry or {}).get("pdf_review", {}).get("lines", []))


def _messages(run, orders, permitted_blocks) -> list[Turn]:
    """Messages around each match. A message the user may not read ends the thread, so nothing joins across it."""
    wanted = Q()
    for order in sorted(set(orders))[:60]:
        wanted |= Q(order__gte=order - NEARBY, order__lte=order + NEARBY)
    permitted = permitted_blocks(run).exclude(block_type__in=_NOTES)
    rows = {block.pk: block for block in permitted.filter(wanted)}
    chat = run.version.kind == DocumentVersion.Kind.CHAT
    written = {message.block_id: message for message in ChatMessage.objects.filter(run=run, block_id__in=rows)} if chat else {}
    around = run.blocks.filter(wanted).exclude(text="").exclude(block_type__in=_NOTES).order_by("order").values_list("pk", "order")
    turns, part, position, last = [], 0, 0, None
    for pk, order in around:
        block = rows.get(pk)
        if block is None or _uncertain(block):
            part += 1
            continue
        if chat and last is not None and order > last + 1:
            position += order - last - 1  # Messages not loaded still count as distance.
        last, thread = order, f"{run.pk}:{part}"
        if chat:
            message = written.get(pk)
            if message is None:
                part += 1
                continue
            position += 1
            readable = message.kind == ChatMessage.Kind.TEXT and not message.edited and message.body_text
            turns.append(Turn(
                thread, position, message.sender, _chat_day(message), block.text if readable else "",
                Place(run, block, 0, len(block.text)) if readable and len(block.text) <= PASSAGE_LIMIT else None,
                (f"{run.pk}:{message.reply_to_seq}",) if message.reply_to_seq else None, (f"{run.pk}:{message.seq}",),
            ))
            continue
        for start, end, who, day, begin in _spans(block, order in orders):
            position += 1
            turns.append(Turn(thread if who else f"{run.pk}:{block.pk}:{start}", position, who, day,
                              block.text[begin:end], Place(run, block, start, end)))
    return turns


def _chat_day(message) -> date | None:
    try:
        return date.fromisoformat(message.sent_local[:10])
    except ValueError:
        return timezone.localdate(message.sent_at) if message.sent_at else None


def _spans(block, matched):
    """(start, end, writer, day, where the words begin): transcript lines, or pieces of a page."""
    heads = list(SPEAKER.finditer(block.text))
    if heads:
        ends = [*(head.start() for head in heads[1:]), len(block.text)]
        for head, end in zip(heads, ends, strict=True):
            end = head.start() + len(block.text[head.start():end].rstrip())
            if end > head.end() and end - head.start() <= PASSAGE_LIMIT:
                try:
                    yield head.start(), end, head["who"].strip(), date.fromisoformat(head["day"]), head.end()
                except ValueError:
                    continue
        return
    if not matched:
        return
    start = 0
    pieces = [(0, len(block.text))] if len(block.text) <= PASSAGE_LIMIT else []
    if not pieces:
        for gap in [*re.finditer(r"\n\s*\n", block.text), None]:
            pieces.append((start, gap.start() if gap else len(block.text)))
            start = gap.end() if gap else start
    for start, end in pieces:
        if block.text[start:end].strip() and end - start <= PASSAGE_LIMIT:
            yield start, end, "", None, start


def _mail(runs, eligible, permitted_blocks) -> list[Turn]:
    """Emails of the matched threads, joined by the headers of readable messages only."""
    if not runs:
        return []
    seeds = [run.version_id for run in runs]
    talks = EmailMessage.objects.filter(native_version_id__in=seeds, conversation__isnull=False).values("conversation_id")
    messages = list(EmailMessage.objects.filter(
        Q(native_version_id__in=seeds) | Q(conversation_id__in=talks), native_version_id__in=eligible.values("version_id"),
    ).select_related("correspondence").order_by("correspondence__sent_at", "pk")[:MAX_THREAD * 4])
    by_version = {run.version_id: run for run in eligible.filter(
        version_id__in=[message.native_version_id for message in messages]).select_related("version__evidence_item")}
    writers = {}
    for row in CorrespondenceParticipant.objects.filter(
            correspondence_id__in=[message.correspondence_id for message in messages],
            role=CorrespondenceParticipant.Role.FROM).order_by("position"):
        writers.setdefault(row.correspondence_id, row.display_name or row.address)

    root: dict = {}

    def find(key):
        while root.setdefault(key, key) != key:
            key = root[key]
        return key

    for message in messages:
        for ref in (message.message_id, message.in_reply_to, *message.references):
            if ref:
                root[find(ref)] = find(f"v{message.native_version_id}")
    turns = []
    for order, message in enumerate(messages):
        run = by_version.get(message.native_version_id)
        if run is None:
            continue
        text, place = _mail_text(run, permitted_blocks(run))
        sent = message.correspondence
        try:
            on = date.fromisoformat(sent.sent_at_reported[:10])
        except ValueError:
            on = timezone.localdate(sent.sent_at) if sent.sent_at else None
        turns.append(Turn(
            f"mail:{find(f'v{message.native_version_id}')}", order, writers.get(message.correspondence_id, ""), on, text, place,
            (message.in_reply_to,) if message.in_reply_to else None, (message.message_id,) if message.message_id else (),
        ))
    return turns


def _mail_text(run, permitted) -> tuple[str, Place | None]:
    """The writer's own words, without quoted text, and their place on the fixed page."""
    blocks = list(permitted.order_by("order"))
    own = "\n".join(block.text.strip() for block in SourceBlock.objects.filter(
        run=run, block_type="body").order_by("order") if block.text.strip())
    if not own or len(own) > PASSAGE_LIMIT:
        return own[:PASSAGE_LIMIT], None
    pattern = re.compile(r"\s+".join(map(re.escape, own.split())))
    for block in blocks:
        found = pattern.search(block.text) if block.page is not None else None
        if found:
            return own, Place(run, block, *found.span())
    return own, None
