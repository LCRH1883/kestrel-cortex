"""Investigation workspaces and their owner-scoped registers."""

from urllib.parse import urlsplit

from django.db import transaction
from django.db.models import Count
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.workspaces.models import Matter

from .analyst_models import Checklist, PageWatch
from .investigation_templates import CustomTemplate, catalogue, apply_template, create_starter_tasks
from .journal_service import entry_citations, readable_entries, replace_citations
from .models import EvidenceReference, Investigation, ResearchEntry
from .review import policy


class InvestigationSerializer(serializers.ModelSerializer):
    workspace_id = serializers.UUIDField(source="matter_id", read_only=True)
    template = serializers.CharField(max_length=40, required=False, write_only=True)
    task_keys = serializers.ListField(child=serializers.CharField(max_length=40), required=False, write_only=True,
                                     max_length=30)

    class Meta:
        model = Investigation
        fields = ("id", "workspace_id", "title", "question", "scope", "status", "created_at", "template", "task_keys")

    def validate(self, fields):
        if "template" in fields or "task_keys" in fields:
            if self.instance is not None:
                raise serializers.ValidationError("Templates are only available when creating an investigation.")
            apply_template(fields, catalogue(self.context["user"]))
        return fields

    def create(self, validated_data):
        tasks = validated_data.pop("starter_tasks", [])
        investigation = super().create(validated_data)
        if tasks:
            create_starter_tasks(investigation, tasks)
        return investigation


class RegisterSerializer(serializers.ModelSerializer):
    class Meta:
        fields = ("id", "title", "url", "notes", "created_at")

    def validate_url(self, value):
        if value and urlsplit(value).scheme.lower() not in {"https", "http"}:
            raise serializers.ValidationError("Use a web address beginning with https:// or http://.")
        return value


class EvidenceReferenceSerializer(RegisterSerializer):
    class Meta(RegisterSerializer.Meta):
        model = EvidenceReference


class ResearchSerializer(RegisterSerializer):
    anchor_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=12,
                                       required=False, write_only=True)
    citation_count = serializers.IntegerField(read_only=True)
    revision = serializers.IntegerField(min_value=1, required=False)

    class Meta(RegisterSerializer.Meta):
        model = ResearchEntry
        fields = (*RegisterSerializer.Meta.fields, "query", "outcome", "next_step", "revision",
                  "anchor_ids", "citation_count")

    def validate_anchor_ids(self, ids):
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Choose each citation once.")
        return sorted(ids)


class RemoveResearch(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1, required=False)


def _investigation(user, pk, *, lock=False):
    rows = policy.open_investigations(user)
    return get_object_or_404(rows.select_for_update() if lock else rows, pk=pk)


@never_cache
@api_view(["GET", "POST", "DELETE"])
def investigation_templates(request):
    if request.method == "POST":
        form = CustomTemplate(data=request.data)
        form.is_valid(raise_exception=True)
        fields = dict(form.validated_data)
        name = fields.pop("name")
        _, created = Checklist.objects.get_or_create(owner=request.user, name=name, defaults=fields)
        if not created:
            raise serializers.ValidationError({"name": "Choose a different template name."})
    elif request.method == "DELETE":
        form = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
        pk = form.run_validation(request.query_params.get("id"))
        get_object_or_404(Checklist, owner=request.user, pk=pk).delete()
    return Response({"templates": catalogue(request.user)})


@never_cache
@api_view(["GET", "POST"])
def investigations(request):
    if request.method == "GET":
        rows = policy.open_investigations(request.user)
        return Response({"investigations": InvestigationSerializer(rows, many=True).data})
    form = InvestigationSerializer(data=request.data, context={"user": request.user})
    form.is_valid(raise_exception=True)
    with transaction.atomic():
        form.save(owner=request.user, matter=Matter.objects.create())
    return Response(form.data, status=201)


@never_cache
@api_view(["GET", "PATCH"])
def investigation(request, investigation_id):
    if request.method == "GET":
        return Response(InvestigationSerializer(_investigation(request.user, investigation_id)).data)
    return update_investigation(request, investigation_id)


@transaction.atomic
def update_investigation(request, investigation_id):
    row = _investigation(request.user, investigation_id, lock=True)
    form = InvestigationSerializer(row, data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    form.save()
    if row.status == "closed":
        PageWatch.objects.filter(source__investigation=row).update(active=False)
    return Response(form.data)


def _journal_detail(row, citations):
    return {**ResearchSerializer(row).data, "citation_count": len(citations), "citations": citations}


@transaction.atomic
def _change_journal(request, investigation_id, record_id=None):
    inv = _investigation(request.user, investigation_id, lock=True)
    row = (get_object_or_404(readable_entries(inv, request.user), pk=record_id)
           if record_id is not None else None)
    removing = request.method == "DELETE"
    form = (RemoveResearch(data=request.query_params) if removing else
            ResearchSerializer(row, data=request.data, partial=row is not None))
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    # Older register clients only submit title, URL and notes.
    revision = fields.pop("revision", None)
    if row is not None and revision is not None and revision != row.revision:
        return Response({"detail": "This entry changed. Reopen it before saving."}, status=409)

    ids = fields.pop("anchor_ids", None)
    citations = entry_citations(inv, request.user, row, ids, lock=True)
    if removing:
        try:
            row.delete()
        except ProtectedError:
            return Response({"detail": "This research entry is still in use."}, status=409)
        return Response(status=204)
    if row is None:
        row = ResearchEntry.objects.create(investigation=inv, **fields)
    else:
        for field, value in fields.items():
            setattr(row, field, value)
        row.revision += 1
        row.save()
    if ids is not None:
        replace_citations(row, ids)
    return Response(_journal_detail(row, citations), status=201 if record_id is None else 200)


@never_cache
@api_view(["GET", "POST"])
def records(request, investigation_id, serializer, collection):
    if serializer is ResearchSerializer:
        if request.method == "POST":
            return _change_journal(request, investigation_id)
        inv = _investigation(request.user, investigation_id)
        rows = (readable_entries(inv, request.user).annotate(citation_count=Count("citations"))
                .order_by("-created_at", "-pk"))
        return Response({collection: serializer(rows, many=True).data})
    investigation = _investigation(request.user, investigation_id)
    if request.method == "GET":
        rows = serializer.Meta.model.objects.filter(investigation=investigation)
        return Response({collection: serializer(rows, many=True).data})
    form = serializer(data=request.data)
    form.is_valid(raise_exception=True)
    form.save(investigation=investigation)
    return Response(form.data, status=201)


@never_cache
@api_view(["GET", "PATCH", "DELETE"])
def record(request, investigation_id, record_id, serializer):
    if serializer is ResearchSerializer:
        if request.method != "GET":
            return _change_journal(request, investigation_id, record_id)
        inv = _investigation(request.user, investigation_id)
        row = get_object_or_404(readable_entries(inv, request.user), pk=record_id)
        return Response(_journal_detail(row, entry_citations(inv, request.user, row)))
    row = get_object_or_404(
        serializer.Meta.model,
        investigation=_investigation(request.user, investigation_id),
        pk=record_id,
    )
    if request.method == "GET":
        return Response(serializer(row).data)
    if request.method == "DELETE":
        try:
            row.delete()
        except ProtectedError:
            return Response({"detail": "A preserved original uses this reference. It may be in the Trash."}, status=409)
        return Response(status=204)
    form = serializer(row, data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    form.save()
    return Response(form.data)
