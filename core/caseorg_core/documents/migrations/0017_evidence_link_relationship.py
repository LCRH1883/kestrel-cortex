"""Keep existing and older clients' pairs as plain related evidence."""

from django.db import migrations, models


RELATIONSHIPS = [
    ("related", "Related"),
    ("supports", "Supports"),
    ("supported_by", "Supported by"),
    ("contradicts", "Contradicts"),
    ("attachment", "Attachment of"),
    ("has_attachment", "Has attachment"),
    ("duplicate", "Duplicate of"),
]


class Migration(migrations.Migration):
    dependencies = [("documents", "0016_alter_documentversion_kind")]

    operations = [
        migrations.AddField(
            model_name="evidencelink",
            name="relationship",
            field=models.CharField(
                choices=RELATIONSHIPS, db_default="related", default="related", max_length=20,
            ),
        ),
        migrations.AddConstraint(
            model_name="evidencelink",
            constraint=models.CheckConstraint(
                condition=models.Q(relationship__in=[key for key, _ in RELATIONSHIPS]),
                name="evidence_link_relationship_valid",
            ),
        ),
    ]
