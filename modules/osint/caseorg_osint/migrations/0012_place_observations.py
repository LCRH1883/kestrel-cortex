import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('osint', '0011_timeline_events'),
    ]

    operations = [
        migrations.CreateModel(
            name='PlaceObservation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=240)),
                ('precision', models.CharField(choices=[('point', 'Point'), ('area', 'Approximate area'), ('unknown', 'Unknown location')], max_length=8)),
                ('latitude', models.FloatField(null=True)),
                ('longitude', models.FloatField(null=True)),
                ('radius_km', models.FloatField(null=True)),
                ('confidence', models.CharField(choices=[('unassessed', 'Unassessed'), ('low', 'Low'), ('medium', 'Medium'), ('high', 'High')], default='unassessed', max_length=10)),
                ('note', models.TextField(blank=True, max_length=2000)),
                ('request_id', models.UUIDField()),
                ('creation_fingerprint', models.CharField(max_length=64)),
                ('retracted_at', models.DateTimeField(null=True)),
                ('entity', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='osint.entity')),
                ('event', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='osint.timelineevent')),
                ('investigation', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='osint.investigation')),
            ],
        ),
        migrations.CreateModel(
            name='PlaceCitation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('anchor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='osint.sourceanchor')),
                ('place', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='citations', to='osint.placeobservation')),
            ],
            options={
                'ordering': ('pk',),
            },
        ),
        migrations.AddIndex(
            model_name='placeobservation',
            index=models.Index(fields=['investigation', 'title', 'id'], name='osint_place_order'),
        ),
        migrations.AddConstraint(
            model_name='placeobservation',
            constraint=models.UniqueConstraint(fields=('investigation', 'request_id'), name='osint_place_request'),
        ),
        migrations.AddConstraint(
            model_name='placeobservation',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('latitude__isnull', True), ('longitude__isnull', True), ('precision', 'unknown'), ('radius_km__isnull', True)), models.Q(('latitude__isnull', False), ('latitude__range', (-90, 90)), ('longitude__isnull', False), ('longitude__range', (-180, 180)), models.Q(models.Q(('precision', 'point'), ('radius_km__isnull', True)), models.Q(('precision', 'area'), ('radius_km__gt', 0), ('radius_km__isnull', False), ('radius_km__lte', 20000)), _connector='OR')), _connector='OR'), name='osint_place_geometry'),
        ),
        migrations.AddConstraint(
            model_name='placecitation',
            constraint=models.UniqueConstraint(fields=('place', 'anchor'), name='osint_place_citation'),
        ),
    ]
