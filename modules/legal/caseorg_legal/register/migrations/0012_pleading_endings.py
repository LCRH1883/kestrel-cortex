"""Court events that end a document or change it without a new version. Only adds."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('register', '0011_amendment_follow_through'),
    ]

    operations = [
        migrations.AddField(
            model_name='proceduralevent',
            name='replaced_by',
            field=models.ForeignKey(blank=True, help_text="The document that took this one's place, e.g. a consolidated claim", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='replacement_events', to='register.documentfamily'),
        ),
        migrations.AlterField(
            model_name='proceduralevent',
            name='event_kind',
            field=models.CharField(choices=[('filed', 'Filed'), ('filing_returned', 'Filing returned / rejected'), ('served', 'Served'), ('sworn', 'Sworn / affirmed'), ('received', 'Received (correspondence / delivery)'), ('issued', 'Issued'), ('heard', 'Hearing / appearance'), ('adjourned', 'Adjourned / reset'), ('pronounced', 'Pronounced'), ('entered', 'Order entered'), ('amended_orally', 'Oral amendment granted'), ('struck_in_part', 'Struck out in part'), ('struck_out', 'Struck out'), ('withdrawn', 'Withdrawn or discontinued'), ('replaced', 'Replaced by another document'), ('reinstated', 'Put back in force'), ('complied', 'Compliance / production'), ('direction', 'Court direction'), ('note', 'Procedural note')], max_length=20),
        ),
    ]
