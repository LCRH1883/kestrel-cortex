"""Durable work. The broker only carries job IDs and progress counters."""
from datetime import timedelta
from functools import partial
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryFile
from uuid import uuid4

from django.core.files import File
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import acquisitions, recognition, recognition_api, speech_models, transcription_api
from .api import _investigation
from .audit import record
from .documents import scope
from .evidence_analysis import READINGS, _pages, candidates
from .models import Acquisition, Investigation, TextRecognition, Transcription
from .recordings import media_type
from .workspace_models import PendingChunk, ProcessingJob


def enqueue(pk, step):
    from django_q.tasks import async_task
    async_task("caseorg_osint.processing.process", pk, step, save=False)


def schedule(job):
    transaction.on_commit(partial(enqueue, job.pk, job.options.get("step", 0)))


@transaction.atomic
def stage(inv, user, upload, fields):
    inv = _investigation(user, inv.pk, lock=True)
    key = fields["request_id"]
    prior = visible(inv, user).filter(request_id=key, action="import").first()
    if not prior and ProcessingJob.objects.filter(investigation=inv, request_id=key).exists():
        raise acquisitions.CaptureConflict()
    job = prior or ProcessingJob.objects.create(investigation=inv, request_id=key, action="import")
    digest = sha256()
    for chunk in upload.chunks(chunk_size=2**20):
        digest.update(chunk)
        if not prior:
            PendingChunk.objects.create(job=job, data=chunk)
    options = {"filename": upload.name, "limitations": fields.get("limitations", ""), "sha": digest.hexdigest()}
    if prior:
        expected = prior.acquisition.sha256 if prior.acquisition_id else prior.options["sha"]
        if expected != options["sha"]:
            raise acquisitions.CaptureConflict()
        return Response({"id": prior.pk, "queued": True}, status=202)
    job.options = options
    job.save()
    schedule(job)
    return Response({"id": job.pk, "queued": True}, status=202)


def receive(job, inv, user):
    digest = sha256()
    with TemporaryFile() as stream:
        for chunk in job.chunks.order_by("pk").iterator(chunk_size=2):
            digest.update(chunk.data)
            stream.write(chunk.data)
        if digest.hexdigest() != job.options["sha"]:
            raise ValueError("Incomplete upload")
        stream.seek(0)
        source, created = acquisitions.capture(inv, user, File(stream, name=job.options["filename"]),
            {"request_id": job.request_id, "limitations": job.options["limitations"]}, skip_duplicate=True)
    job.chunks.all().delete()
    job.acquisition = source
    job.state = "saved" if created or source.request_id == job.request_id else "duplicate"
    job.options = {}
    record(user, inv.pk, "Background import · " + job.state, source_id=source.pk)


def scan(job, source):
    # Store only reading coordinates. Reconstruct visible suggestions with current permissions.
    opts = job.options
    hits = opts.setdefault("hits", [])
    kind = READINGS[opts.get("kind", 0)]
    with scope.verified_stream(source, recent=True):
        rows = _pages([source], kind).filter(pk__gt=opts.get("after", 0)).order_by("pk")[:50]
        for row in rows:
            opts["after"] = row.pk
            for suggestion in candidates(row, kind):
                hits.append([kind, row.pk, suggestion["start"]])
                if len(hits) == 500:
                    job.state = "limited"
                    return
        if len(rows) < 50:
            opts["after"] = 0
            opts["kind"] = opts.get("kind", 0) + 1
            if opts["kind"] == len(READINGS):
                job.state = "done"
                return
    opts["step"] = opts.get("step", 0) + 1
    schedule(job)


@transaction.atomic
def run(pk, step):
    inv = Investigation.objects.filter(
        processingjob=pk, owner__is_active=True, trashed_at__isnull=True,
    ).select_for_update(of=("self",)).select_related("owner").first()
    if inv is None:
        return
    job = ProcessingJob.objects.select_for_update().filter(pk=pk, state="queued").first()
    if not job or job.options.get("step", 0) != step:
        return
    user = inv.owner
    if job.action == "import":
        receive(job, inv, user)
    else:
        source = scope.original(job.acquisition_id, inv, user, lock=True)
        if job.action == "entities":
            scan(job, source)
        elif job.action == "ocr":
            old = TextRecognition.objects.filter(acquisition=source).first()
            if recognition_api._progress(old)["state"] not in ("running", "done"):
                recognition.start(inv, user, source)
            job.state = "started"
        elif job.action == "speech":
            result = transcription_api.change_reading(source, user, {"action": "start", "model": job.options["model"]})
            job.options["reading"] = result.data["selected"]
            job.state = "started"
    job.save()


def process(pk, step):
    try:
        run(pk, step)
    except Exception:
        with transaction.atomic():
            current = ProcessingJob.objects.select_for_update().filter(pk=pk, state="queued").first()
            if current and current.options.get("step", 0) == step:
                current.state = "failed"
                current.save(update_fields=["state", "updated_at"])
        raise


def visible(inv, user):
    return ProcessingJob.objects.filter(investigation=inv).filter(
        Q(acquisition_id__in=scope.originals(inv, user)) | Q(acquisition=None, action="import"))


class Batch(serializers.Serializer):
    action = serializers.ChoiceField(choices=("ocr", "speech", "entities"))
    sources = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=2**63-1),
                                    max_length=50, allow_empty=False)
    model = serializers.ChoiceField(choices=tuple(speech_models.MODELS), required=False)


def describe(job):
    state = job.state
    if state == "started":
        if job.action == "ocr":
            state = recognition_api._progress(TextRecognition.objects.filter(acquisition=job.acquisition).first())["state"]
        else:
            row = Transcription.objects.filter(pk=job.options["reading"], acquisition=job.acquisition).first()
            state = transcription_api._summary(row)["state"] if row else "failed"
    if state == "queued" and timezone.now() - job.updated_at > timedelta(minutes=5):
        state = "waiting"
    return {"id": job.pk, "action": job.action, "state": state, "count": len(job.options.get("hits", [])),
            "source": job.acquisition_id, "name": job.acquisition.filename if job.acquisition_id else job.options["filename"]}


@never_cache
@api_view(["GET", "POST"])
@transaction.atomic
def jobs(request, investigation_id):
    user = request.user
    inv = _investigation(user, investigation_id, lock=request.method == "POST")
    if request.method == "GET":
        rows = visible(inv, user).select_related("acquisition").order_by("-pk")
        page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(request.query_params.get("page", 1))
        entries = list(rows[(page-1)*30:page*30+1])
        return Response({"items": [describe(job) for job in entries[:30]], "more": len(entries) > 30})
    form = Batch(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    action = data["action"]
    model = data.get("model")
    if action == "speech" and (not model or not speech_models.installed(model)):
        raise serializers.ValidationError("Choose a verified local speech model.")
    sources = scope.originals(inv, user).in_bulk(data["sources"])
    if len(sources) != len(set(data["sources"])):
        raise Http404
    count = 0
    for source in sources.values():
        if action == "ocr" and (source.kind != Acquisition.Kind.FILE or
                                Path(source.filename).suffix.lower() not in recognition_api.TYPES):
            continue
        if action == "speech" and (source.kind != Acquisition.Kind.FILE or not media_type(source.filename)):
            continue
        if ProcessingJob.objects.filter(acquisition=source, action=action, state="queued").exists():
            continue
        job = ProcessingJob.objects.create(investigation=inv, acquisition=source, request_id=uuid4(), action=action,
                                           options={"model": model} if model else {})
        schedule(job)
        count += 1
    return Response({"queued": count}, status=202)


@never_cache
@api_view(["GET", "POST", "DELETE"])
@transaction.atomic
def detail(request, investigation_id, job_id):
    user = request.user
    inv = _investigation(user, investigation_id, lock=request.method != "GET")
    job = visible(inv, user).filter(pk=job_id).first()
    if not job:
        raise Http404
    if request.method == "DELETE":
        if describe(job)["state"] == "running":
            raise serializers.ValidationError("Stop the job on the original before dismissing it.")
        job.delete()
        return Response(status=204)
    if request.method == "POST":
        if describe(job)["state"] not in ("failed", "waiting", "stalled", "stopped"):
            raise serializers.ValidationError("This job cannot be resumed.")
        job.options["step"] = job.options.get("step", 0) + 1
        job.state = "queued"
        job.save()
        schedule(job)
        return Response({"id": job.pk}, status=202)
    if job.action != "entities":
        raise Http404
    source = scope.original(job.acquisition_id, inv, user)
    hits = job.options.get("hits", [])
    items = []
    with scope.verified_stream(source):
        for kind in READINGS:
            coords = {(pk, start) for reading, pk, start in hits if reading == kind}
            for page in _pages([source], kind).filter(pk__in={pk for pk, _ in coords}).order_by("pk"):
                items.extend(item for item in candidates(page, kind) if (page.pk, item["start"]) in coords)
    return Response({"items": items})
