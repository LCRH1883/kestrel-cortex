"""Record review decisions about names and dates a document scan found.

Only ids and choices come from the client. Quotes, offsets, names, terms and owners are always read on the server, from
the job's own rows, so a request can never cite text the scan did not find. Each request runs in one transaction.
"""

from django.db import transaction
from django.http import Http404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import api_documents
from .mention_models import MentionRow
from .services import mention_decisions as decisions

ID = {"min_value": 1, "max_value": 2**63 - 1}


class ReviewForm(serializers.Serializer):
    action = serializers.ChoiceField(list(decisions.ACTIONS))
    party = serializers.IntegerField(required=False, allow_null=True, default=None, **ID)
    reading = serializers.CharField(required=False, allow_blank=True, default="", max_length=10)
    never_match = serializers.ListField(child=serializers.IntegerField(**ID), required=False, default=list,
                                       max_length=50)


class BulkForm(serializers.Serializer):
    ids = serializers.ListField(child=serializers.IntegerField(**ID), min_length=1, max_length=200)
    action = serializers.ChoiceField(list(decisions.BULK_ACTIONS))
    party = serializers.IntegerField(**ID)


class WithdrawForm(serializers.Serializer):
    row = serializers.IntegerField(**ID)
    party = serializers.IntegerField(**ID)


def _mention_job(request, code, pk):
    """The job, if every source is visible here and every item finds names and dates."""
    job, items = api_documents._job(request, code, pk)
    if any(item.operation != "mentions" for item in items):
        raise Http404
    return job


def _form(form_class, request):
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"detail": "Choose what to record."})
    form = form_class(data=request.data)
    form.is_valid(raise_exception=True)
    return form.validated_data


def _run(write):
    """Run one write in its own transaction and turn refusals into responses. Any refusal saves nothing."""
    try:
        with transaction.atomic():
            return Response(write())
    except MentionRow.DoesNotExist:
        raise Http404 from None
    except decisions.Invalid as exc:
        return Response({"detail": str(exc)}, status=400)
    except decisions.Conflict:
        return api_documents.conflict()
    except decisions.LogUnavailable:
        raise api_documents.ReviewLogUnavailable() from None


@api_view(["POST"])
def review(request, code, pk, mid):
    job = _mention_job(request, code, pk)
    if mid > 2**63 - 1:
        raise Http404
    data = _form(ReviewForm, request)
    choice = decisions.Choice(action=data["action"], party=data["party"], reading=data["reading"],
                              never_match=tuple(dict.fromkeys(data["never_match"])))
    return _run(lambda: decisions.decide(job, mid, choice, request.user))


@api_view(["POST"])
def bulk(request, code, pk):
    job = _mention_job(request, code, pk)
    data = _form(BulkForm, request)
    return _run(lambda: decisions.bulk(job, data["ids"], data["action"], data["party"], request.user))


@api_view(["POST"])
def withdraw(request, code, pk):
    job = _mention_job(request, code, pk)
    data = _form(WithdrawForm, request)
    return _run(lambda: decisions.withdraw(job, data["row"], data["party"], request.user))
