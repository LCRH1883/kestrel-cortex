"""Links that follow a paragraph into an amended version, and what a confirmed comparison did. Only adds."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('analysis', '0022_statement_comparison'),
        ('register', '0010_correspondence_requests'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='paragraphclaimlink',
            name='carried_by',
            field=models.ForeignKey(blank=True, help_text='The confirmed comparison that added this row, if one did', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='register.paragraphmapping'),
        ),
        migrations.AddField(
            model_name='paragraphmapping',
            name='outcome',
            field=models.JSONField(blank=True, db_default={}, default=dict, help_text='What confirming did, for undo: {undoable, removed_disposition, withdrawn: {claim ID: earlier status}}'),
        ),
        migrations.AddField(
            model_name='responsematch',
            name='carried_by',
            field=models.ForeignKey(blank=True, help_text='The confirmed comparison that copied this answer from the earlier version, if one did', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='register.paragraphmapping'),
        ),
        migrations.CreateModel(
            name='ParagraphFactLink',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('carried_by', models.ForeignKey(blank=True, help_text='The confirmed comparison that added this row; it is removed when that comparison is undone', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='register.paragraphmapping')),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('paragraph', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='fact_links', to='register.paragraphanchor')),
                ('proposition', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='register_paragraph_links', to='analysis.factualproposition')),
            ],
            options={
                'ordering': ['paragraph', 'id'],
                'constraints': [models.UniqueConstraint(fields=('paragraph', 'proposition'), name='uniq_register_para_fact')],
            },
        ),
    ]
