from django.db import migrations


class Migration(migrations.Migration):
    """Separate from 0002 so the copied RelationSource rows commit before the column is dropped."""

    dependencies = [("chronology", "0002_relation_sources")]

    operations = [migrations.RemoveField(model_name="eventrelation", name="anchor")]
