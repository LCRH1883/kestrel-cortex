import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('osint', '0014_archive_capture_citations'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='SavedSearch',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100)),
                ('query', models.CharField(max_length=160)),
                ('target', models.CharField(choices=[('originals', 'Original files'), ('records', 'Public records')], max_length=12)),
                ('series', models.UUIDField(null=True)),
                ('active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('baseline', models.PositiveBigIntegerField(default=0)),
                ('checked_through', models.PositiveBigIntegerField(default=0)),
                ('checked_at', models.DateTimeField(null=True)),
                ('analyst', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
                ('investigation', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='osint.investigation')),
            ],
        ),
        migrations.CreateModel(
            name='SearchHit',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('page', models.PositiveIntegerField(null=True)),
                ('state', models.CharField(choices=[('existing', 'Existing'), ('new', 'New'), ('following', 'Follow up'), ('reviewed', 'Reviewed'), ('dismissed', 'Dismissed')], max_length=10)),
                ('note', models.TextField(blank=True, max_length=1200)),
                ('follow_up_on', models.DateField(null=True)),
                ('revision', models.PositiveIntegerField(default=1)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('acquisition', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='osint.acquisition')),
                ('record', models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, to='osint.publicrecordrow')),
                ('search', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='hits', to='osint.savedsearch')),
            ],
        ),
        migrations.AddConstraint(
            model_name='savedsearch',
            constraint=models.UniqueConstraint(models.F('investigation'), models.F('analyst'), django.db.models.functions.text.Lower('name'), name='osint_search_name'),
        ),
        migrations.AddIndex(
            model_name='searchhit',
            index=models.Index(fields=['search', 'state', 'acquisition'], name='osint_hit_inbox'),
        ),
        migrations.AddConstraint(
            model_name='searchhit',
            constraint=models.UniqueConstraint(fields=('search', 'acquisition', 'record'), name='osint_search_hit', nulls_distinct=False),
        ),
        migrations.AddConstraint(
            model_name='searchhit',
            constraint=models.CheckConstraint(condition=models.Q(('record__isnull', True), ('page__isnull', True), _connector='OR'), name='osint_hit_location'),
        ),
        migrations.AddConstraint(
            model_name='searchhit',
            constraint=models.CheckConstraint(condition=models.Q(('follow_up_on__isnull', True), ('state', 'following'), _connector='OR'), name='osint_follow_up_state'),
        ),
    ]
