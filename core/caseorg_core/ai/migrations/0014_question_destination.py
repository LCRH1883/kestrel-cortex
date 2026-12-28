from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("ai", "0013_proposal_created_summary")]
    operations = [
        migrations.AddField(
            model_name="aiquestion",
            name="requested_destination",
            field=models.CharField(max_length=15, null=True, blank=True),
        ),
    ]
