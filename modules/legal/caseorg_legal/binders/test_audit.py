"""Freezing a binder edition and exporting a hearing pack each write one activity-log row. Synthetic data only."""

import pytest

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent

from .models import Audience
from .test_export import _frozen_edition, _post_pack, export_env  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db


def test_freeze_and_hearing_pack_export_are_recorded(export_env):  # noqa: F811
    edition = _frozen_edition(export_env, audience=Audience.SHAREABLE, title="Audit Binder")
    (frozen,) = AuditEvent.objects.filter(action="binder.edition_frozen")
    assert frozen.actor_id == export_env["user"].id and frozen.proceeding_code == "EXP1"
    assert frozen.target_label == "Audit Binder ed. 1" and frozen.detail["manifest_sha256"] == edition.manifest_sha256
    assert actions.label("binder.edition_frozen") == "Froze a binder edition"

    resp = _post_pack(export_env, edition, "shareable", [])
    assert resp.status_code == 200, resp.content
    (pack,) = AuditEvent.objects.filter(action="export.hearing_pack")
    assert pack.detail["audience"] == "shareable" and pack.detail["manifest_sha256"] == resp["X-Pack-Manifest-Sha256"]
    assert actions.label("export.hearing_pack") == "Exported a hearing pack"
