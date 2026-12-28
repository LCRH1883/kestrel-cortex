import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('cases', '0008_name_rejection'),
        ('correspondence', '0016_reset_graph_delta_links'),
    ]

    operations = [
        migrations.CreateModel(
            name='AttachmentLetterChoice',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('is_letter', models.BooleanField()),
                ('part', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='correspondence.mimepart')),
                ('proceeding', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='cases.proceeding')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('proceeding', 'part'), name='unique_case_attachment_letter_choice')],
            },
        ),
    ]
