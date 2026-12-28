import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('osint', '0017_evidence_flags'),
    ]

    operations = [
        migrations.CreateModel(
            name='EntityAttribute',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100)),
                ('value', models.TextField(max_length=2000)),
                ('confidence', models.CharField(choices=[('unassessed', 'Unassessed'), ('low', 'Low'), ('medium', 'Medium'), ('high', 'High')], default='unassessed', max_length=10)),
                ('note', models.TextField(blank=True, max_length=2000)),
                ('request_id', models.UUIDField()),
                ('creation_fingerprint', models.CharField(max_length=64)),
                ('revision', models.PositiveIntegerField(default=1)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('retracted_at', models.DateTimeField(null=True)),
                ('entity', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='attributes', to='osint.entity')),
                ('investigation', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='osint.investigation')),
            ],
        ),
        migrations.CreateModel(
            name='AttributeCitation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('anchor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.sourceanchor')),
                ('attribute', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='citations', to='osint.entityattribute')),
            ],
            options={
                'ordering': ('pk',),
            },
        ),
        migrations.CreateModel(
            name='Hypothesis',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=240)),
                ('rationale', models.TextField(blank=True, max_length=4000)),
                ('gaps', models.TextField(blank=True, max_length=2000)),
                ('confidence', models.CharField(choices=[('unassessed', 'Unassessed'), ('low', 'Low'), ('medium', 'Medium'), ('high', 'High')], default='unassessed', max_length=10)),
                ('status', models.CharField(choices=[('open', 'Open'), ('favoured', 'Favoured'), ('inconclusive', 'Inconclusive'), ('rejected', 'Rejected')], default='open', max_length=12)),
                ('revision', models.PositiveIntegerField(default=1)),
                ('request_id', models.UUIDField()),
                ('creation_fingerprint', models.CharField(max_length=64)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('retracted_at', models.DateTimeField(null=True)),
                ('investigation', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='osint.investigation')),
            ],
        ),
        migrations.CreateModel(
            name='HypothesisFinding',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role', models.CharField(choices=[('supports', 'Supports'), ('contradicts', 'Contradicts'), ('qualifies', 'Qualifies')], max_length=12)),
                ('note', models.TextField(blank=True, max_length=1000)),
                ('finding_token', models.CharField(max_length=64)),
                ('finding', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.finding')),
                ('hypothesis', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='links', to='osint.hypothesis')),
            ],
            options={
                'ordering': ('pk',),
            },
        ),
        migrations.CreateModel(
            name='HypothesisSource',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('anchor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.sourceanchor')),
                ('link', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='sources', to='osint.hypothesisfinding')),
            ],
        ),
        migrations.CreateModel(
            name='WorkItem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('task', 'Task'), ('lead', 'Lead')], max_length=8)),
                ('title', models.CharField(max_length=240)),
                ('notes', models.TextField(blank=True, max_length=4000)),
                ('next_step', models.TextField(blank=True, max_length=1000)),
                ('priority', models.CharField(choices=[('high', 'High'), ('normal', 'Normal'), ('low', 'Low')], default='normal', max_length=8)),
                ('status', models.CharField(choices=[('open', 'Open'), ('in_progress', 'In progress'), ('waiting', 'Waiting'), ('done', 'Done'), ('dismissed', 'Dismissed')], default='open', max_length=12)),
                ('due_on', models.DateField(blank=True, null=True)),
                ('follow_up_on', models.DateField(blank=True, null=True)),
                ('converted_at', models.DateTimeField(null=True)),
                ('closed_at', models.DateTimeField(null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('revision', models.PositiveIntegerField(default=1)),
                ('request_id', models.UUIDField()),
                ('creation_fingerprint', models.CharField(max_length=64)),
                ('investigation', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='osint.investigation')),
            ],
        ),
        migrations.CreateModel(
            name='WorkItemCitation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('anchor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.sourceanchor')),
                ('item', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='citations', to='osint.workitem')),
            ],
            options={
                'ordering': ('pk',),
            },
        ),
        migrations.AddConstraint(
            model_name='entityattribute',
            constraint=models.UniqueConstraint(fields=('investigation', 'request_id'), name='osint_attribute_request'),
        ),
        migrations.AddConstraint(
            model_name='attributecitation',
            constraint=models.UniqueConstraint(fields=('attribute', 'anchor'), name='osint_attribute_citation'),
        ),
        migrations.AddConstraint(
            model_name='hypothesis',
            constraint=models.UniqueConstraint(fields=('investigation', 'request_id'), name='osint_hypothesis_request'),
        ),
        migrations.AddConstraint(
            model_name='hypothesisfinding',
            constraint=models.UniqueConstraint(fields=('hypothesis', 'finding'), name='osint_hypothesis_finding'),
        ),
        migrations.AddConstraint(
            model_name='hypothesissource',
            constraint=models.UniqueConstraint(fields=('link', 'anchor'), name='osint_hypothesis_source'),
        ),
        migrations.AddIndex(
            model_name='workitem',
            index=models.Index(fields=['investigation', 'status', 'due_on'], name='osint_work_due'),
        ),
        migrations.AddIndex(
            model_name='workitem',
            index=models.Index(fields=['investigation', 'follow_up_on'], name='osint_work_follow_up'),
        ),
        migrations.AddConstraint(
            model_name='workitem',
            constraint=models.UniqueConstraint(fields=('investigation', 'request_id'), name='osint_work_request'),
        ),
        migrations.AddConstraint(
            model_name='workitemcitation',
            constraint=models.UniqueConstraint(fields=('item', 'anchor'), name='osint_work_citation'),
        ),
    ]
