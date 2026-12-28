from django.db import migrations, models


class Migration(migrations.Migration):
    """Two more reasons a passage waits for a person. Only the choices change; the column does not."""

    dependencies = [
        ('citations', '0005_media_anchor'),
    ]

    operations = [
        migrations.AlterField(
            model_name='anchorcarry',
            name='status',
            field=models.CharField(choices=[('moved', 'Moved to the new version'), ('not_found', 'Text not found in the new version'), ('region', 'Picture area: check by hand'), ('several', 'The words fit more than one place'), ('found', 'Same words found, nothing moved')], max_length=10),
        ),
    ]
