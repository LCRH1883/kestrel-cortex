"""Local starting points for new investigations. Only the chosen work is saved."""

from uuid import uuid4

from rest_framework import serializers

from .work_fields import WorkFields, work_fingerprint
from .work_models import WorkItem


TEMPLATES = {
    "person": {
        "name": "Person",
        "question": "Which roles did this person hold, and when?",
        "scope": "Review public professional records for the period in question. Keep people with similar names separate.",
        "tasks": {
            "identity": {
                "title": "Check for people with similar names",
                "next_step": "Compare affiliations and dates before linking records.",
            },
            "roles": {
                "title": "Verify roles and dates",
                "next_step": "Cite appointment notices and add confirmed dates to the timeline.",
            },
            "gaps": {
                "title": "Review gaps in the timeline",
                "next_step": "Compare independent accounts and flag any conflicting dates.",
            },
        },
    },
    "company": {
        "name": "Company",
        "question": "Who owns and directs this company, and what has changed over time?",
        "scope": "Review registration, ownership and management records for the relevant jurisdictions and reporting periods.",
        "tasks": {
            "registration": {
                "title": "Confirm the registered company",
                "next_step": "Match the legal name, registration number and jurisdiction.",
            },
            "control": {
                "title": "Trace changes in ownership and management",
                "next_step": "Compare dated filings and distinguish owners from directors.",
            },
            "status": {
                "title": "Check the company’s current status",
                "next_step": "Compare the latest filing with an independent dated source.",
            },
        },
    },
    "website": {
        "name": "Website",
        "question": "What changed on this website, when, and who published it?",
        "scope": "Compare saved versions of the relevant pages, including bylines, publication dates and corrections.",
        "tasks": {
            "preserve": {
                "title": "Preserve the pages under review",
                "next_step": "Save each version with its URL and capture time.",
            },
            "compare": {
                "title": "Compare saved versions",
                "next_step": "Cite the passages before and after each significant change.",
            },
            "publisher": {
                "title": "Verify the publisher and dates",
                "next_step": "Check bylines and corrections against the capture history.",
            },
        },
    },
}


class CustomTemplate(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    question = serializers.CharField(max_length=2000, default="", allow_blank=True)
    scope = serializers.CharField(max_length=4000, default="", allow_blank=True)
    tasks = serializers.ListField(child=serializers.CharField(max_length=240), min_length=1, max_length=30)

    def validate_tasks(self, tasks):
        if len(set(tasks)) != len(tasks):
            raise serializers.ValidationError("Remove repeated tasks.")
        return tasks


def catalogue(user):
    from .analyst_models import Checklist

    templates = TEMPLATES.copy()
    for item in Checklist.objects.filter(owner=user).order_by("name"):
        templates[f"custom-{item.pk}"] = {
            "name": item.name, "question": item.question, "scope": item.scope,
            "tasks": {str(i): {"title": title, "next_step": ""} for i, title in enumerate(item.tasks)},
        }
    return templates


def apply_template(fields, templates):
    """Respect explicit blanks and an empty checklist. Omitted fields use the suggested values."""
    if "template" not in fields:
        raise serializers.ValidationError({"template": "Choose a template before selecting tasks."})
    template = templates.get(fields.pop("template"))
    if not template:
        raise serializers.ValidationError({"template": "Choose an available template."})
    tasks = template["tasks"]
    keys = fields.pop("task_keys", list(tasks))
    if len(set(keys)) != len(keys) or not set(keys).issubset(tasks):
        raise serializers.ValidationError({"task_keys": "Select each task once from the chosen template."})
    fields.setdefault("question", template["question"])
    fields.setdefault("scope", template["scope"])
    fields["starter_tasks"] = [task for key, task in tasks.items() if key in keys]


def create_starter_tasks(investigation, tasks):
    # Tasks with the same priority and no dates appear newest first on Overview.
    rows = []
    for task in reversed(tasks):
        form = WorkFields(data=task)
        form.is_valid(raise_exception=True)
        fields = dict(form.validated_data)
        fingerprint = work_fingerprint(fields)
        fields.pop("anchor_ids")
        rows.append(WorkItem(investigation=investigation, request_id=uuid4(),
                             creation_fingerprint=fingerprint, **fields))
    WorkItem.objects.bulk_create(rows)
