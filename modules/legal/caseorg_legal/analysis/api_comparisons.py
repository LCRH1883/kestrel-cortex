"""Case-scoped comparisons of recorded accounts and their evidence."""

import re
from difflib import SequenceMatcher

from django.db import transaction
from django.db.models import F, Prefetch, Q
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.chronology.models import EventRelation
from caseorg_core.chronology.services import View, _where
from caseorg_legal.binders.models import BinderPlacement

from .api import _error, _proceeding
from .models import Incident, StatementComparison, StatementPairAnswer
from .services import statement_ai_answer, statement_answers
from .services.common import AnalysisError
from .services.comparisons import accounts_in, exact_accounts, permitted, source_allowed
from .services.relations import _relations_qs
from .services.source_chain_rows import rows as source_chain_rows


def source_ref(record):
    anchor = record.evidence_use.anchor if record.evidence_use else record.anchor
    return {
        "anchor_id": anchor.pk, "label": anchor.version.evidence_item.label, "version": anchor.version.number,
        "page_start": anchor.page_start, "where": _where(anchor),
    } if anchor else None


def account_row(account, view, *, statement=False):
    result = {
        "id": account.pk,
        "event_id": account.event_id,
        "event": account.event.description,
        "event_date": account.date_label if account.precision != "unknown" else account.event.date_label,
        "statement_date": account.recorded_on,
        "party": account.party.name if account.party else "",
        "kind": account.get_relation_display(),
        "attribution": account.source_text,
        "source": source_ref(account),
    }
    if statement:
        anchor = account.evidence_use.anchor if account.evidence_use else account.anchor
        result["quote"] = anchor.quote
        result["quote_hash"] = statement_answers.fingerprint(anchor.quote)
        result["recipients"] = list(account.event.roles.filter(role="recipient").values_list("party__name", flat=True))
        placements = BinderPlacement.objects.filter(
            anchor=anchor, version=anchor.version, edition__binder__proceeding=view.proceeding,
        ).select_related("edition__binder", "leaf")
        result["binder"] = [
            {
                "id": p.edition_id, "leaf": p.leaf_id,
                "label": f"{p.edition.binder.title}, edition {p.edition.number}, volume {p.leaf.volume}, leaf {p.leaf.leaf}",
            }
            for p in placements
        ]
    return result


class GroupIn(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    accounts = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=2, max_length=20)
    explanation = serializers.CharField(max_length=5000, allow_blank=True, required=False, default="")


@never_cache
@api_view(["GET"])
def statement_choices(request, code):
    proceeding = _proceeding(code)
    view = View(proceeding)
    term = request.query_params.get("q", "").strip()[:200]
    accounts = exact_accounts(proceeding)
    if term:
        accounts = accounts.filter(
            Q(event__description__icontains=term) | Q(party__name__icontains=term)
            | Q(source_text__icontains=term) | Q(anchor__version__evidence_item__label__icontains=term)
            | Q(evidence_use__anchor__version__evidence_item__label__icontains=term),
        )
    rows = []
    for account in accounts.order_by("-pk").iterator():
        if permitted(account, view, request.user):
            rows.append(account_row(account, view))
        if len(rows) == 51:
            break
    return Response({"rows": rows[:50], "limited": len(rows) > 50})


@never_cache
@api_view(["GET", "POST"])
def statement_groups(request, code):
    proceeding = _proceeding(code)
    view = View(proceeding)
    if request.method == "GET":
        groups = StatementComparison.objects.filter(proceeding=proceeding).prefetch_related(
            Prefetch("accounts", queryset=exact_accounts(proceeding), to_attr="scoped_accounts"),
        )
        available = {}
        rows = []
        for group in groups:
            if len(group.scoped_accounts) != group.account_count:
                continue
            for account in group.scoped_accounts:
                if account.pk not in available:
                    available[account.pk] = permitted(account, view, request.user)
            if all(available[account.pk] for account in group.scoped_accounts):
                rows.append({"id": group.pk, "title": group.title})
        return Response(rows)
    serializer = GroupIn(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    ids = set(data["accounts"])
    accounts = [a for a in exact_accounts(proceeding).filter(pk__in=ids) if permitted(a, view, request.user)]
    if len(accounts) < 2 or len(accounts) != len(ids):
        raise serializers.ValidationError({"detail": "Choose at least two distinct, available statements."})
    with transaction.atomic():
        group = StatementComparison.objects.create(
            proceeding=proceeding, title=data["title"], explanation=data["explanation"],
            created_by=request.user, account_count=len(accounts),
        )
        group.accounts.set(accounts)
    return Response({"id": group.pk}, status=201)


def diff_passages(left, right):
    if max(len(left), len(right)) > 8000:
        # Bound the work for long or highly repetitive passages. Keep their exact common
        # prefix and suffix; present all differences between those boundaries as one span.
        common = min(len(left), len(right))
        start = 0
        while start < common and left[start] == right[start]:
            start += 1
        end = 0
        while end < common - start and left[-1 - end] == right[-1 - end]:
            end += 1
        old = left[start:len(left) - end]
        new = right[start:len(right) - end]
        spans = []
        if start:
            spans.append({"kind": "equal", "left": left[:start], "right": right[:start]})
        if old or new:
            kind = "replace" if old and new else "delete" if old else "insert"
            spans.append({"kind": kind, "left": old, "right": new})
        if end:
            spans.append({"kind": "equal", "left": left[-end:], "right": right[-end:]})
        return spans
    a, b = (re.findall(r"\w+|[^\w\s]|\s+", text) for text in (left, right))
    return [
        {"kind": tag, "left": "".join(a[i:j]), "right": "".join(b[k:l])}
        for tag, i, j, k, l in SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    ]


@never_cache
@api_view(["GET"])
def statement_group(request, code, group_id):
    proceeding = _proceeding(code)
    group = get_object_or_404(StatementComparison, proceeding=proceeding, pk=group_id)
    view = View(proceeding)
    members = statement_answers.available_members(group, view, request.user)
    # A group can remain after the underlying passage is no longer visible. Avoid returning derived notes.
    if members is None:
        return Response({"unavailable": True})
    by_id = {str(a.pk): a for a in members}
    rows = [account_row(a, view, statement=True) for a in members]
    pair = [request.query_params.get(side, str(a.pk)) for side, a in zip(("left", "right"), members)]
    changes, can_suggest = None, False
    if len(pair) == 2 and pair[0] != pair[1] and all(key in by_id for key in pair):
        quotes = {str(row["id"]): row["quote"] for row in rows}
        changes = diff_passages(*(quotes[key] for key in pair))
        can_suggest = statement_ai_answer.enabled(*(quotes[key] for key in pair))
    given, suggested = statement_answers.answers(group, members), statement_ai_answer.waiting_for(group, members)
    refreshed = View(proceeding)
    if exact_accounts(proceeding).filter(pk__in=by_id).count() != len(members) or not all(
        permitted(account, refreshed, request.user) for account in members
    ):
        return Response({"unavailable": True})
    return Response({"rows": rows, "explanation": group.explanation, "pair": pair, "changes": changes,
                     "answers": given, "can_suggest": can_suggest, "suggested": suggested})


class AnswerIn(serializers.Serializer):
    first = serializers.IntegerField(min_value=1)
    second = serializers.IntegerField(min_value=1)
    answer = serializers.ChoiceField(StatementPairAnswer.Answer.choices)
    reason = serializers.CharField(max_length=500, allow_blank=True, required=False, default="")
    quote_hashes = serializers.ListField(child=serializers.CharField(max_length=64), min_length=2, max_length=2)


@never_cache
@api_view(["POST"])
def statement_answer(request, code, group_id):
    """A person's answer to "Do these two agree?". ``quote_hashes`` are the quotes as that person read them."""
    proceeding = _proceeding(code)
    group = get_object_or_404(StatementComparison, proceeding=proceeding, pk=group_id)
    serializer = AnswerIn(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        row = statement_answers.save(group, View(proceeding), request.user, **serializer.validated_data)
    except AnalysisError as exc:
        return _error(exc)
    return Response({"id": row.pk}, status=201)


class PairIn(serializers.Serializer):
    first = serializers.IntegerField(min_value=1)
    second = serializers.IntegerField(min_value=1)


@never_cache
@api_view(["POST"])
def suggested_answer(request, code, group_id):
    """Ask the on-device AI for a suggestion, or look again: ``{state: off|waiting|ready|none}``. It saves no answer."""
    group = get_object_or_404(StatementComparison, proceeding=_proceeding(code), pk=group_id)
    serializer = PairIn(data=request.data)
    serializer.is_valid(raise_exception=True)
    return Response(statement_ai_answer.ask(request.user, group, **serializer.validated_data))


@never_cache
@api_view(["GET"])
def incident_source_chain(request, code, local_id):
    proceeding = _proceeding(code)
    incident = get_object_or_404(Incident, proceeding=proceeding, local_id=local_id)
    view = View(proceeding)
    memberships = incident.memberships.filter(event__links__proceeding=proceeding).select_related("event")
    accounts = accounts_in(proceeding).filter(event_id__in=memberships.values("event_id"))
    chains = {}
    for account in accounts:
        if (account.anchor_id or account.evidence_use_id) and permitted(account, view, request.user):
            chains.setdefault(account.event_id, []).append(account_row(account, view))
    relations = _relations_qs().filter(
        from_event_id__in=memberships.values("event_id"), to_event_id__in=memberships.values("event_id"),
    ).exclude(review_status=EventRelation.ReviewStatus.REJECTED)
    edges = {}
    for relation in relations:
        sources = relation.sources.all()
        if view.relation_visible(relation, relation.to_event) and all(
            source_allowed(source, view, request.user) for source in sources
        ):
            edges.setdefault(relation.from_event_id, []).append({
                "id": relation.pk, "target_id": relation.to_event_id, "target": relation.to_event.description,
                "kind": relation.get_kind_display(), "proponent": relation.proponent.name if relation.proponent else "",
                "review": relation.get_review_status_display(), "dispute": relation.get_dispute_state_display(),
                "sources": [ref for source in sources if (ref := source_ref(source))],
            })
    return Response([
        {
            "event_id": m.event_id, "event": m.event.description, "date": m.event.date_label,
            "role": m.get_role_display(), "role_key": m.role, "accounts": chains.get(m.event_id, []),
            "relations": edges.get(m.event_id, []),
        }
        for m in memberships.order_by(F("event__date_start").asc(nulls_last=True), "event_id")
    ])


@never_cache
@api_view(["GET"])
def incident_source_chain_rows(request, code, local_id):
    """GET ?against=INC-2: the events of two incidents paired by what is recorded, with their marks. Without
    ``against``, the incident's main events beside its competing ones."""
    proceeding = _proceeding(code)
    incident = get_object_or_404(Incident, proceeding=proceeding, local_id=local_id)
    other = request.query_params.get("against")
    against = get_object_or_404(Incident, proceeding=proceeding, local_id=other) if other else None
    return Response(source_chain_rows(incident, against, View(proceeding), request.user))
