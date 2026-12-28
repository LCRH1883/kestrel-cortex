"""Cross-links based only on existing, reviewed accounts and passages."""

from collections import defaultdict

from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import Event, EventAccount
from caseorg_core.chronology.services import View
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope
from caseorg_core.review import policy
from caseorg_core.tasks.services import review_links, scoped_tasks

from .api_reconciliation import _payments
from .api_transactions import _accepted
from .mention_models import MentionDecision
from .services.decision_anchors import mention_block
from .services.origins import OriginIndex

LIMIT = 40


@never_cache
@api_view(["GET"])
def event_links(request, code, event_id):
    proceeding = get_object_or_404(Proceeding, code=code)
    event = get_object_or_404(Event, pk=event_id, links__proceeding=proceeding)
    user = request.user
    allowed = scope.all_visible_versions(proceeding)
    query = (EventAccount.objects.filter(event=event)
             .filter(Q(proceeding=proceeding) | Q(proceeding__isnull=True))
             .filter(Q(anchor__version__in=allowed) | Q(evidence_use__anchor__version__in=allowed))
             .select_related("anchor__version", "evidence_use__anchor__version")
             .order_by("pk"))
    accounts = list(query[:LIMIT + 1])
    view = View(proceeding)
    by_anchor = {}
    for account in accounts[:LIMIT]:
        if not view.account_visible(account):
            continue
        anchor = account.anchor or account.evidence_use.anchor
        if policy.decide(user, proceeding, version=anchor.version, destination=policy.UI).allowed:
            by_anchor[anchor.pk] = anchor

    versions = {anchor.version_id for anchor in by_anchor.values()}
    decisions = list(_accepted(proceeding).filter(anchor_id__in=by_anchor).order_by("-pk").values_list("pk", flat=True)[:LIMIT + 1])
    payments = _payments(user, proceeding, decisions[:LIMIT])
    pairs = list(scoped_tasks(proceeding).filter(comparison_anchor__isnull=False).filter(
        Q(review_anchor_id__in=by_anchor) | Q(comparison_anchor_id__in=by_anchor),
    ).order_by("-pk")[:LIMIT + 1])
    tasks = []
    for task in pairs[:LIMIT]:
        if review_links(user, proceeding, task):
            tasks.append({"id": task.pk})

    segments = defaultdict(list)
    for anchor in by_anchor.values():
        for part in anchor.segments:
            if part.get("block_id") and part.get("start") is not None and part.get("end") is not None:
                segments[(anchor.run_id, part["block_id"])].append((part["start"], part["end"]))
    mentions = list(MentionDecision.objects.filter(
        proceeding=proceeding, outcome__in=MentionDecision.WITH_PERSON, anchor__version_id__in=versions,
        anchor__segments__0__block_id__in=[key[1] for key in segments],
    ).select_related("party", "anchor__version__evidence_item", "anchor__run").order_by("-pk")[:LIMIT + 1])
    names = []
    for mention in mentions[:LIMIT]:
        anchor = mention.anchor
        if not mention_block(anchor):
            continue
        loc = anchor.segments[0]
        if (type(loc.get("start")) is int and type(loc.get("end")) is int
                and any(start <= loc["start"] < loc["end"] <= end
                        for start, end in segments[(anchor.run_id, loc.get("block_id"))])):
            names.append({"id": mention.pk, "party": mention.party.display_name, "label": anchor.version.evidence_item.label,
                          "version": anchor.version.number, "page": anchor.page_start, "anchor": anchor.pk})
    item_ids = {anchor.version.evidence_item_id for anchor in by_anchor.values()}
    index = OriginIndex.for_request(proceeding) if item_ids else None
    origins = {}
    if index is not None:
        for candidate in index.candidates():
            if not candidate["counted_once"] and any(i["id"] in item_ids for i in candidate["items"]):
                group = candidate["group"]
                origins.setdefault(group or candidate["key"], {"key": candidate["key"], "group": group})
    if scope.all_visible_versions(proceeding).filter(pk__in=versions).count() != len(versions):
        raise Http404
    return Response({
        "payments": [{"id": row["id"], "date": row["date"], "amount": row["amount"], "currency": row["currency"]}
                     for row in payments.values()],
        "tasks": tasks, "mentions": names,
        "origins": list(origins.values())[:LIMIT],
        "references": [pk for pk, anchor in sorted(by_anchor.items()) if anchor.kind == Anchor.Kind.TEXT],
        "limited": any(len(rows) > LIMIT for rows in (accounts, decisions, pairs, mentions, origins))
                   or (index is not None and index.truncated),
    })
