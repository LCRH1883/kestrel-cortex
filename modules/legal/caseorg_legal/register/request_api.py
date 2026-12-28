"""Request tracking through the existing correspondence register."""

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .correspondence_access import correspondence_ids
from .correspondence_models import CorrespondenceEntry, CorrespondenceEntryVersion
from .correspondence_services import create_correspondence_from_email
from .request_access import visible_entry, visible_source
from .request_models import CorrespondenceRequest, CorrespondenceRequestActivity

Kind = CorrespondenceRequestActivity.Kind
Status = CorrespondenceRequest.Status


class RequestInput(serializers.Serializer):
    subject = serializers.CharField(max_length=300)
    asked_by = serializers.ChoiceField(choices=CorrespondenceRequest.AskedBy.choices, required=False)
    responsible_party = serializers.CharField(max_length=240)
    asked_on = serializers.DateField()
    deadline = serializers.DateField(required=False, allow_null=True)
    deadline_source = serializers.CharField(max_length=300, required=False, allow_blank=True)

    def validate(self, attrs):
        # Changing one of the two is checked against the other as it is now.
        deadline, source = (attrs.get(name, getattr(self.instance, name, None)) for name in ("deadline", "deadline_source"))
        if bool(deadline) != bool(source):
            raise serializers.ValidationError("Enter both the deadline and its source.")
        return attrs


class EmailRequestInput(RequestInput):
    email_label = serializers.CharField(max_length=60)
    asked_by = serializers.ChoiceField(choices=CorrespondenceRequest.AskedBy.choices)


class ActivityInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=Kind.choices)
    request_id = serializers.IntegerField(min_value=1, required=False)
    entry_id = serializers.IntegerField(min_value=1, required=False)
    version_id = serializers.IntegerField(min_value=1, required=False)
    email_label = serializers.CharField(max_length=60, required=False)  # a source that is an email, tracked if it is not yet
    closes = serializers.BooleanField(required=False, default=False)  # a response that settles the request

    def validate(self, attrs):
        if attrs["closes"] and (attrs["kind"] != Kind.RESPONSE or "request_id" not in attrs):
            raise serializers.ValidationError("Only a response to one request can close it.")
        if "email_label" in attrs and (
            "entry_id" in attrs or attrs["kind"] not in (Kind.ACKNOWLEDGMENT, Kind.RESPONSE, Kind.PARTIAL)
        ):
            raise serializers.ValidationError("Give either an email or another entry as the reply.")
        return attrs


def request_row(record):
    return {
        "id": record.pk, "origin_id": record.origin_id, "origin_subject": record.origin.subject,
        # The email it was asked in, and which way that went; callers have checked that the origin is visible.
        "email_label": record.origin.source_email.label if record.origin.source_email_id else "",
        "origin_direction": record.origin.direction,
        "subject": record.subject, "asked_by": record.asked_by, "responsible_party": record.responsible_party,
        "asked_on": record.asked_on, "deadline": record.deadline,
        "deadline_source": record.deadline_source, "status": record.status,
        "status_label": record.get_status_display(),
        "actor": record.created_by.get_username(), "created_at": record.created_at,
    }


def activity_row(record, item_ids, version_ids):
    entry = record.source_entry
    version = record.source_version
    if not visible_source(record, item_ids, version_ids):
        return None
    source = None
    if entry:
        source = {"entry_id": entry.pk, "subject": entry.subject}
        if entry.source_email_id:
            source["email_label"] = entry.source_email.label
        if version:
            source["version_number"] = version.version_number
            source["version_id"] = version.pk
            if version.document_version_id:
                document = version.document_version
                source["evidence_label"] = document.evidence_item.label
                source["evidence_version"] = document.number
    return {
        "id": record.pk, "request_id": record.request_id, "kind": record.kind,
        "label": record.get_kind_display(), "source": source,
        "actor": record.created_by.get_username(), "created_at": record.created_at,
    }


@api_view(["GET"])
def outstanding_requests(request, code):
    proceeding = get_object_or_404(Proceeding, code=code)
    item_ids, _ = correspondence_ids(proceeding)
    records = (
        CorrespondenceRequest.objects.filter(origin__proceeding=proceeding)
        .exclude(status=Status.CLOSED).select_related("origin__source_email", "created_by")
        .order_by("deadline", "asked_on", "pk")
    )
    return Response([request_row(record) for record in records if visible_entry(record.origin, item_ids)])


@api_view(["GET", "POST"])
@transaction.atomic
def letter_requests(request, code, entry_id):
    proceeding = get_object_or_404(Proceeding, code=code)
    entries = CorrespondenceEntry.objects.filter(proceeding=proceeding)
    if request.method == "POST":
        entries = entries.select_for_update()
    origin = get_object_or_404(entries, pk=entry_id)
    item_ids, version_ids = correspondence_ids(proceeding)
    if not visible_entry(origin, item_ids):
        raise Http404
    records = CorrespondenceRequest.objects.filter(origin=origin)
    if request.method == "POST":
        form = RequestInput(data=request.data)
        form.is_valid(raise_exception=True)
        record = records.create(origin=origin, created_by=request.user, **form.validated_data)
        return Response(request_row(record), status=201)
    activities = CorrespondenceRequestActivity.objects.filter(origin=origin).select_related(
        "origin", "created_by", "source_entry__source_email", "source_version__document_version__evidence_item",
    ).order_by("created_at", "pk")
    return Response({
        "requests": [request_row(record) for record in records.select_related("created_by", "origin__source_email").order_by("pk")],
        "activity": [row for record in activities if (row := activity_row(record, item_ids, version_ids))],
    })


@api_view(["POST"])
@transaction.atomic
def request_from_email(request, code):
    """Keep track of what an email asks for: tracks the email if it is not yet, and adds the request, or neither."""
    proceeding = get_object_or_404(Proceeding, code=code)
    form = EmailRequestInput(data=request.data)
    form.is_valid(raise_exception=True)
    values = dict(form.validated_data)
    origin = _email_entry(proceeding, request.user, values.pop("email_label"))
    record = CorrespondenceRequest.objects.create(origin=origin, created_by=request.user, **values)
    return Response(request_row(record), status=201)


@api_view(["PATCH"])
@transaction.atomic
def change_request(request, code, entry_id, request_id):
    """Correct what is asked, who asks, who has to answer, or the dates."""
    proceeding = get_object_or_404(Proceeding, code=code)
    record = get_object_or_404(
        CorrespondenceRequest.objects.select_for_update(of=("self",)).select_related("created_by"),
        pk=request_id, origin_id=entry_id, origin__proceeding=proceeding,
    )
    item_ids, _ = correspondence_ids(proceeding)
    if not visible_entry(record.origin, item_ids):
        raise Http404
    form = RequestInput(record, data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    for name, value in form.validated_data.items():
        setattr(record, name, value)
    record.save(update_fields=list(form.validated_data))
    return Response(request_row(record))


def _email_entry(proceeding, user, label):
    """The register entry of one email the case may see, made if there is none. The caller holds the transaction."""
    created = create_correspondence_from_email(proceeding, user, {"email_label": label})
    return CorrespondenceEntry.objects.select_related("source_email").get(pk=created["id"])


@api_view(["POST"])
@transaction.atomic
def record_request_activity(request, code, entry_id):
    proceeding = get_object_or_404(Proceeding, code=code)
    entries = CorrespondenceEntry.objects.filter(proceeding=proceeding)
    origin = get_object_or_404(entries.select_for_update(), pk=entry_id)
    item_ids, version_ids = correspondence_ids(proceeding)
    if not visible_entry(origin, item_ids):
        raise Http404

    form = ActivityInput(data=request.data)
    form.is_valid(raise_exception=True)
    values = form.validated_data
    kind = values["kind"]
    record = None
    source = None
    version = None
    if "request_id" in values:
        record = get_object_or_404(CorrespondenceRequest, origin=origin, pk=values["request_id"])
    if kind not in (Kind.DRAFT, Kind.DISPATCH, Kind.ACKNOWLEDGMENT) and record is None:
        raise serializers.ValidationError("Select the request this activity belongs to.")
    if kind in (Kind.DRAFT, Kind.DISPATCH, Kind.ACKNOWLEDGMENT, Kind.RESPONSE) or (
        kind == Kind.PARTIAL and {"entry_id", "version_id", "email_label"} & set(values)
    ):
        if values["closes"] and record.status == Status.CLOSED:
            raise serializers.ValidationError("This request is already closed.")
        if "email_label" in values:
            source = _email_entry(proceeding, request.user, values["email_label"])
        else:
            source = get_object_or_404(entries, pk=values.get("entry_id", origin.pk))
        if not visible_entry(source, item_ids):
            raise Http404
        if "version_id" in values:
            version = get_object_or_404(CorrespondenceEntryVersion, entry=source, pk=values["version_id"])
            if version.document_version_id and version.document_version_id not in version_ids:
                raise Http404
        if kind in (Kind.DRAFT, Kind.DISPATCH):
            stage = CorrespondenceEntryVersion.Stage.DRAFT if kind == Kind.DRAFT else CorrespondenceEntryVersion.Stage.SENT_COPY
            if source != origin or not version or version.stage != stage:
                raise serializers.ValidationError("Select a matching version from this letter.")
            if kind == Kind.DISPATCH and not version.document_version_id:
                raise serializers.ValidationError("Select an uploaded dispatched copy.")
        elif source == origin:
            raise serializers.ValidationError("Select a separate acknowledgment or response entry.")
        elif not version and not source.source_email_id and source.versions.filter(document_version__isnull=False).exists():
            raise serializers.ValidationError("Select the source version for this correspondence.")
    elif "entry_id" in values or "version_id" in values:
        raise serializers.ValidationError("This activity does not take a source.")

    new_status = {Kind.PARTIAL: Status.PARTIAL, Kind.CLOSE: Status.CLOSED, Kind.REOPEN: Status.OPEN,
                  Kind.NOT_REQUEST: Status.CLOSED}.get(kind)
    if new_status:
        if record.status == new_status or (record.status == Status.CLOSED) != (kind == Kind.REOPEN):
            raise serializers.ValidationError("This action is unavailable in the current request status.")
        record.status = new_status
        record.save(update_fields=["status"])
    activity = CorrespondenceRequestActivity.objects.create(
        origin=origin, request=record, kind=kind, source_entry=source,
        source_version=version, created_by=request.user,
    )
    if values["closes"]:
        record.status = Status.CLOSED
        record.save(update_fields=["status"])
        CorrespondenceRequestActivity.objects.create(origin=origin, request=record, kind=Kind.CLOSE, created_by=request.user)
    return Response(activity_row(activity, item_ids, version_ids), status=201)
