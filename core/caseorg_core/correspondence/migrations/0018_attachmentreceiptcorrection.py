import uuid

from django.conf import settings
from django.db import migrations, models
from django.db.models.deletion import PROTECT

GUARD = """
CREATE FUNCTION correspondence_guard_attachment_correction() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Attachment receipt corrections are append-only'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER correspondence_attachment_correction_append_only
    BEFORE UPDATE OR DELETE ON correspondence_attachmentreceiptcorrection
    FOR EACH ROW EXECUTE FUNCTION correspondence_guard_attachment_correction();
"""

REMOVE_GUARD = """
DROP TRIGGER correspondence_attachment_correction_append_only ON correspondence_attachmentreceiptcorrection;
DROP FUNCTION correspondence_guard_attachment_correction();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("cases", "0010_case_stages"),
        ("correspondence", "0017_attachmentletterchoice"),
        ("documents", "0023_media_transcript_review"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AttachmentReceiptCorrection",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("locator", models.CharField(max_length=200)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("reason", models.TextField()),
                ("sources", models.JSONField()),
                ("actor", models.ForeignKey(on_delete=PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("child_acquisition", models.ForeignKey(on_delete=PROTECT, related_name="+", to="documents.acquisition")),
                ("child_version", models.ForeignKey(on_delete=PROTECT, related_name="+", to="documents.documentversion")),
                ("parent_acquisition", models.ForeignKey(on_delete=PROTECT, related_name="+", to="documents.acquisition")),
                ("parent_version", models.ForeignKey(on_delete=PROTECT, related_name="+", to="documents.documentversion")),
                ("proceeding", models.ForeignKey(on_delete=PROTECT, related_name="+", to="cases.proceeding")),
                ("supersedes", models.ForeignKey(
                    blank=True, null=True, on_delete=PROTECT, related_name="superseded_by",
                    to="correspondence.attachmentreceiptcorrection",
                )),
            ],
            options={"indexes": [
                models.Index(fields=["proceeding", "parent_acquisition", "locator"], name="attachment_receipt_lookup"),
            ]},
        ),
        migrations.RunSQL(GUARD, REMOVE_GUARD),
    ]
