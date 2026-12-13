"""A reviewed visibility change applies to one workbook generation on this installation."""

from django.http import Http404
from rest_framework.exceptions import ValidationError

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy

from . import pdf, sheets
from .models import WorkbookReview


def selection(data):
    if set(data) - {"include", "preview", "confirmed"}:
        raise ValidationError({"detail": "Unsupported workbook settings."})
    include = data.get("include")
    if (not isinstance(include, list) or len(include) > len(sheets.HIDDEN_GROUPS)
            or any(not isinstance(group, str) or group not in sheets.HIDDEN_GROUPS for group in include)
            or len(set(include)) != len(include)):
        raise ValidationError({"detail": "Choose which hidden workbook content to include."})
    if data.get("preview") is not None and data.get("confirmed") is not True:
        raise ValidationError({"detail": "Confirm the reviewed workbook settings."})
    return sorted(include)


def counts(run) -> dict[str, int] | None:
    """A sheets-v2 total combines both sheet states and excludes rows on omitted sheets."""
    details = run.details
    fields = ("hidden_rows", "hidden_columns", "hidden_sheets", "very_hidden_sheets")
    if any(type(details.get(field)) is not int or details[field] < 0 for field in fields):
        return None
    very_hidden = details["very_hidden_sheets"]
    if very_hidden > details["hidden_sheets"]:
        return None
    return {
        "rows": details["hidden_rows"], "columns": details["hidden_columns"],
        "sheets": details["hidden_sheets"] - very_hidden, "very_hidden": very_hidden,
    }


def queue(actor, proceeding, version, include):
    from .jobs import queue_extraction

    if not actor.is_active or not scope.all_visible_versions(proceeding).filter(pk=version.pk).exists():
        raise Http404
    run = queue_extraction(version, review_workbook=True)
    WorkbookReview.objects.create(run=run, actor=actor, proceeding=proceeding,
                                  source_hash=version.blob.sha256, include=include)
    logged = audit.record(actor, actions.WORKBOOK_REVIEWED, target=version, proceeding=proceeding,
                          detail={"generation": run.generation, "include": include})
    if logged is None:
        raise ValidationError({"detail": "Could not record the review. No new reading was queued."})
    return run


def authorised_groups(run):
    """Called before opening the file and again under the run lock before publication."""
    if not run.details.get("workbook_review"):
        return []
    approval = WorkbookReview.objects.select_related("actor", "proceeding").filter(run=run).first()
    if (not approval or not approval.actor.is_active or run.version.kind != DocumentVersion.Kind.XLSX
            or run.version.blob.sha256 != approval.source_hash
            or not scope.all_visible_versions(approval.proceeding).filter(pk=run.version_id).exists()
            or not policy.decide(approval.actor, approval.proceeding, version=run.version,
                                 destination=policy.UI).allowed):
        raise pdf.StepFailed("workbook_review", "Access changed. Review the workbook settings again.")
    return approval.include
