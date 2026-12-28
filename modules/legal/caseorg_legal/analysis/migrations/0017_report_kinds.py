# Reports (CF4): GraphSnapshot gains the report kinds; the kind column widens to fit them (expand only).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("analysis", "0016_linkautomation_linkworkitem"),
    ]

    operations = [
        migrations.AlterField(
            model_name="graphsnapshot",
            name="kind",
            field=models.CharField(
                choices=[
                    ("chronology", "Chronology table"),
                    ("matrix", "Claim-element matrix"),
                    ("relationship", "Incident relationship diagrams"),
                    ("proof", "Proof chart"),
                    ("key_events", "Key-event checklist (private)"),
                    ("worksheet", "Argument worksheet (private)"),
                    ("events_by_issue", "Events by issue"),
                    ("detailed_chronology", "Detailed chronology"),
                    ("chronology_table", "Chronology table"),
                    ("events_spreadsheet", "Events spreadsheet"),
                    ("people_with_events", "People with events"),
                    ("document_list", "Document list"),
                    ("exhibit_list", "Exhibit list"),
                ],
                max_length=24,
            ),
        ),
    ]
