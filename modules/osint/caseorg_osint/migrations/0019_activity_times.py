from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("osint", "0018_investigation_analysis")]

    # Adding an auto_now field directly stamps every old row with the migration time.
    # Leave unknown historical dates empty. Apply automatic timestamps to future saves.
    operations = [
        operation
        for name in ("evidencereference", "finding", "placeobservation", "relationship", "researchentry", "timelineevent")
        for operation in (
            migrations.AddField(model_name=name, name="updated_at", field=models.DateTimeField(null=True)),
            migrations.AlterField(model_name=name, name="updated_at", field=models.DateTimeField(auto_now=True, null=True)),
        )
    ]
