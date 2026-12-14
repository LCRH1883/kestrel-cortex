"""Erasing a whole case on the full demo data (synthetic): filed pleadings, frozen binder editions, court documents,
correspondence, chats, analysis… all go, and the other cases are untouched."""

from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db.models import DO_NOTHING

from caseorg_core.cases import trash
from caseorg_core.cases.models import PleadingVersion, Proceeding
from caseorg_core.documents import purge, scope
from caseorg_core.documents.models import EvidenceItem
from caseorg_legal.binders.models import BinderEdition


def _snapshot(code: str) -> dict:
    p = Proceeding.objects.get(code=code)
    items = list(scope.visible_items(p))
    return {
        "claims": p.claims.count(),
        "pleadings": PleadingVersion.objects.filter(proceeding=p).count(),
        "editions": BinderEdition.objects.filter(binder__proceeding=p).count(),
        "items": sorted(i.label for i in items),
        "files": sorted(str(v.blob.path) for i in items for v in i.versions.all()),
    }


@pytest.mark.django_db(transaction=True)
def test_erasing_a_case_with_filings_and_frozen_binders_leaves_the_others_untouched(isolated_vault, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "eraser")
    monkeypatch.setenv("DEMO_PASSWORD", "a-long-test-password")
    call_command("seed_demo")
    user = get_user_model().objects.get(username="eraser")
    c1 = Proceeding.objects.get(code="C1")
    assert PleadingVersion.objects.filter(proceeding=c1, status=PleadingVersion.Status.FILED).exists()
    assert BinderEdition.objects.filter(binder__proceeding=c1, frozen_at__isnull=False).exists()
    others = {code: _snapshot(code) for code in Proceeding.objects.exclude(pk=c1.pk).values_list("code", flat=True)}
    assert others, "the demo has other cases"
    elsewhere = {i for snap in others.values() for i in snap["items"]}
    only_c1 = {i.pk for i in scope.visible_items(c1) if i.label not in elsewhere}
    assert only_c1, "the demo has evidence used only in C1"

    c1 = trash.trash(c1, reason="test", user=user)
    preview = trash.preview(c1)
    assert preview["filed_pleadings"] >= 1 and preview["frozen_binder_editions"] >= 1
    result = trash.erase(c1, confirm=c1.display_label, user=user)
    assert result["code"] == "C1"

    assert not Proceeding.all_objects.filter(pk=c1.pk).exists()
    for related, fk in purge._relations(Proceeding):
        if fk.remote_field.on_delete is DO_NOTHING:
            continue  # the activity log keeps its record of the case
        assert not related._base_manager.filter(**{fk.name: c1.pk}).exists(), f"{related._meta.label}.{fk.name}"
    for code, before in others.items():
        assert _snapshot(code) == before, code
    for path in (f for snap in others.values() for f in snap["files"]):
        assert Path(path).exists(), path
    # Evidence used only in C1 went with it.
    assert not EvidenceItem.objects.filter(pk__in=only_c1).exists()
