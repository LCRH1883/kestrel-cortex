"""Check explicitly named references within the current authorized material only."""

import hashlib
import re
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Case, F, IntegerField, Max, Min, Q, Value, When
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatMediaLink, ChatMessage
from caseorg_core.chats.services import media_links
from caseorg_core.chats.services import visible as chat_scope
from caseorg_core.citations.api import anchor_in_scope
from caseorg_core.correspondence.models import EmailMessage
from caseorg_core.correspondence.services.visibility import child_links
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, EvidenceLink
from caseorg_core.review import policy
from caseorg_core.search import service as search
from caseorg_core.tasks.models import Task

from .api_reconciliation import Confirmation, Conflict, _confirmed, _log, _source

MAX_REFERENCES = 8
MAX_MATCHES = 6
MAX_CHAT_LINKS = 48
_REFERENCE = re.compile(
    r'\b(?P<kind>attach(?:ment|ed)|report|photo|(?:prior|previous|earlier) (?:message|email))'
    r'\s*[:\-]?\s*(?:named\s+|titled\s+)?'
    r'(?:"(?P<quoted>[^"\r\n]{3,100})"|(?P<filename>[\w][\w(). -]{0,90}\.[a-z0-9]{2,8})\b)',
    re.IGNORECASE,
)


def _key(anchor, text):
    digest = hashlib.sha256(text.casefold().encode()).hexdigest()[:24]
    return f"reference:{anchor.pk}:{digest}"


@dataclass
class NamedReference:
    kind: str
    name: str
    messages: set[tuple[int, str]] = field(default_factory=set)


def _named(anchor):
    found = {}
    for match in _REFERENCE.finditer(anchor.quote[:8192]):
        text = (match["quoted"] or match["filename"]).strip()
        if text:
            found.setdefault(_key(anchor, text), NamedReference(match["kind"].lower(), text))
    limited = len(anchor.quote) > 8192
    if anchor.version.kind == DocumentVersion.Kind.CHAT:
        block_ids = {segment["block_id"] for segment in anchor.segments}
        messages = ChatMessage.objects.filter(run_id=anchor.run_id, block_id__in=block_ids).order_by("seq")
        for seq, sha, refs in messages.values_list("seq", "raw_sha256", "media_refs").iterator():
            if not isinstance(refs, list):
                limited = True
                continue
            limited |= len(refs) > MAX_REFERENCES
            for ref in refs[:MAX_REFERENCES]:
                name = ref.get("name") if isinstance(ref, dict) else None
                if isinstance(name, str) and 3 <= len(name.strip()) <= 255:
                    name = name.strip()
                    row = found.setdefault(_key(anchor, name), NamedReference("chat attachment", name))
                    row.messages.add((seq, sha))
    return list(found.items())[:MAX_REFERENCES], limited or len(found) > MAX_REFERENCES


def _chat_matches(proceeding, anchor, ref):
    if not ref.messages:
        return [], False
    files = chat_scope.media(proceeding).filter(source__version_id=anchor.version_id, name__iexact=ref.name)
    links = list(ChatMediaLink.objects.filter(
        source__version_id=anchor.version_id, media__in=files, status=ChatMediaLink.Status.CONFIRMED,
        raw_sha256__in={sha for _, sha in ref.messages},
    ).select_related("media").order_by("seq", "pk")[:MAX_CHAT_LINKS + 1])
    at = media_links.resolve(links[:MAX_CHAT_LINKS], anchor.run_id)
    return [(link.media, at[link.pk]) for link in links[:MAX_CHAT_LINKS]
            if (at.get(link.pk), link.raw_sha256) in ref.messages], len(links) > MAX_CHAT_LINKS


def _matched(user, proceeding, anchor, ref, visible):
    name = ref.name
    chats, chat_limited = _chat_matches(proceeding, anchor, ref)
    allowed_media = set(chat_scope.media(proceeding).filter(
        pk__in={file.pk for file, _ in chats},
    ).values_list("pk", flat=True)) if chats else set()
    links = child_links(proceeding).filter(parent_version=anchor.version).filter(
        Q(child_acquisition__isnull=True) | Q(
            child_acquisition__in=scope.visible_acquisitions(proceeding),
            child_acquisition__evidence_item_id=F("child_item_id"),
            child_acquisition__blob_id=F("child_version__blob_id"),
        ),
    )
    family = links.filter(Q(filename__iexact=name) | Q(child_version__original_name__iexact=name))
    linked = EvidenceLink.objects.filter(proceeding=proceeding)
    item = anchor.version.evidence_item_id
    related = Q(evidence_item_id__in=linked.filter(first_id=item).values("second_id")) | Q(
        evidence_item_id__in=linked.filter(second_id=item).values("first_id"))
    messages = EmailMessage.objects.none()
    if ref.kind.endswith(("message", "email")):
        messages = EmailMessage.objects.filter(
            Q(correspondence__subject__iexact=name) | Q(message_id__iexact=name.strip("<>")),
            native_version__evidence_item_id=F("correspondence__evidence_item_id"),
        )
        sent = EmailMessage.objects.filter(native_version=anchor.version).values_list("correspondence__sent_at", flat=True).first()
        if sent is not None:
            messages = messages.filter(Q(correspondence__sent_at__lt=sent) | Q(correspondence__sent_at__isnull=True))
    message_match = Q(pk__in=messages.values("native_version_id"))
    query = (visible.exclude(pk=anchor.version_id)
             .filter(Q(pk__in=family.values("child_version_id")) | Q(original_name__iexact=name) | message_match)
             .select_related("evidence_item").annotate(rank=Case(
                 When(pk__in=family.values("child_version_id"), then=Value(0)),
                 When(related, then=Value(1)), When(message_match, then=Value(2)),
                 default=Value(3), output_field=IntegerField(),
             )).order_by("rank", "-pk"))
    matches, chat_keys = [], set()
    for file, seq in chats:
        if file.pk not in allowed_media or (file.pk, seq) in chat_keys:
            continue
        chat_keys.add((file.pk, seq))
        matches.append({"label": anchor.version.evidence_item.label, "version": anchor.version.number,
                        "basis": "Confirmed chat attachment",
                        "chat": {"generation": anchor.run.generation, "message": seq, "media": file.pk}})
        if file.added_item_id:
            query = query.exclude(evidence_item_id=file.added_item_id, blob__sha256=file.sha256)
        if len(matches) > MAX_MATCHES:
            return matches[:MAX_MATCHES], True

    remaining = MAX_MATCHES - len(matches)
    checked = list(query[:remaining + 1])
    for version in checked[:remaining]:
        if policy.decide(user, proceeding, version=version, destination=policy.UI).allowed:
            matches.append({"label": version.evidence_item.label, "version": version.number,
                            "basis": ("Source family", "Linked evidence", "Matching email header", "Same filename")[version.rank]})
    return matches, chat_limited or len(checked) > remaining


def _checks(user, proceeding, anchor):
    visible = scope.all_visible_versions(proceeding)
    named, limited = _named(anchor)
    tasks = {t.gap_key: t.pk for t in Task.objects.filter(
        proceeding=proceeding, review_anchor=anchor, gap_key__in=[key for key, _ in named],
    )}
    rows = []
    for key, ref in named:
        matches, more = _matched(user, proceeding, anchor, ref, visible)
        rows.append({"name": ref.name, "kind": ref.kind, "key": key, "matches": matches,
                     "more": more, "task": tasks.get(key)})
    return rows, limited, visible.aggregate(first=Min("created_at"), last=Max("created_at"))


class CheckInput(Confirmation):
    key = serializers.CharField(max_length=80)


@never_cache
@api_view(["GET", "POST"])
def references(request, code, anchor_id):
    proceeding = get_object_or_404(Proceeding, code=code)
    anchor = anchor_in_scope(proceeding, anchor_id)
    source = _source(request.user, proceeding, anchor)
    if request.method == "GET":
        rows, limited, coverage = _checks(request.user, proceeding, anchor)
        _source(request.user, proceeding, anchor)
        return Response({"source": source, "references": rows, "limited": limited, "coverage": coverage})

    key = _confirmed(CheckInput, request.data)["key"]
    with transaction.atomic():
        Proceeding.objects.select_for_update().get(pk=proceeding.pk)
        visible = scope.all_visible_versions(proceeding)
        named = dict(_named(anchor)[0])
        if key not in named:
            raise Conflict("Review the current references before creating a task.")
        ref = named[key]
        matches, more = _matched(request.user, proceeding, anchor, ref, visible)
        if matches:
            raise Conflict("A named source now matches. Review it before creating a search task.")
        if more:
            raise Conflict("The named source check exceeded its review limit. Narrow the cited passage first.")
        _source(request.user, proceeding, anchor)
        task, created = Task.objects.get_or_create(proceeding=proceeding, gap_key=key, defaults={
            "review_anchor": anchor, "created_by": request.user, "gap_type": Task.GapType.OTHER,
            "title": f"Check referenced material: {ref.name}",
            "description": "No named match in the reviewed material. Search again after new imports. "
                           "This is not a finding that the material is missing.",
            "source_kind": "reference", "source_label": "Recheck reviewed material",
            "source_url": f"/c/{code}/analysis/documents?view=references&anchor={anchor.pk}",
        })
        if created:
            _log(request.user, proceeding, "reference_task", task=task.pk, anchor=anchor.pk)
    return Response({"task": task.pk}, status=201 if created else 200)


@never_cache
@api_view(["GET"])
def reference_leads(request, code, anchor_id):
    proceeding = get_object_or_404(Proceeding, code=code)
    anchor = anchor_in_scope(proceeding, anchor_id)
    _source(request.user, proceeding, anchor)
    named = dict(_named(anchor)[0])
    key = request.query_params.get("key")
    if key not in named:
        raise Conflict("Review the current references before searching.")
    # Search deliberately remains a separate step: appearances of a name are not necessarily the referenced material.
    term = " ".join(re.findall(r"\w+", named[key].name))
    results = search.search(request.user, proceeding, term, mode="exact",
                            kinds=["evidence_passage", "evidence_item", "correspondence", "chat_transcript"],
                            limit=MAX_MATCHES, include_notes=False)
    _source(request.user, proceeding, anchor)
    return Response({"leads": [{"title": result["title"], "url": result["url"]}
                               for result in results["results"] if result.get("url")]})
