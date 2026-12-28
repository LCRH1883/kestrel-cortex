import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('osint', '0019_activity_times'),
    ]

    operations = [
        migrations.AddField(
            model_name='researchentry',
            name='next_step',
            field=models.TextField(blank=True, max_length=1000),
        ),
        migrations.AddField(
            model_name='researchentry',
            name='outcome',
            field=models.CharField(choices=[('unrecorded', 'Not recorded'), ('positive', 'Positive'), ('negative', 'Negative'), ('inconclusive', 'Inconclusive')], default='unrecorded', max_length=16),
        ),
        migrations.AddField(
            model_name='researchentry',
            name='query',
            field=models.TextField(blank=True, max_length=2000),
        ),
        migrations.AddField(
            model_name='researchentry',
            name='revision',
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddField(
            model_name='sourceanchor',
            name='region',
            field=models.JSONField(editable=False, null=True),
        ),
        migrations.AddField(
            model_name='sourceanchor',
            name='region_png',
            field=models.BinaryField(null=True),
        ),
        migrations.AddField(
            model_name='workitem',
            name='research',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='work_items', to='osint.researchentry'),
        ),
        migrations.AddField(
            model_name='workitem',
            name='research_revision',
            field=models.PositiveIntegerField(null=True),
        ),
        migrations.CreateModel(
            name='ResearchCitation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('anchor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.sourceanchor')),
                ('entry', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='citations', to='osint.researchentry')),
            ],
            options={
                'ordering': ('anchor_id',),
                'constraints': [models.UniqueConstraint(fields=('entry', 'anchor'), name='osint_research_citation')],
            },
        ),
    ]
