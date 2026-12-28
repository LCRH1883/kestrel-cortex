import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """An order may be recorded without an application. Existing rows keep theirs and are not touched."""

    dependencies = [
        ('applications', '0005_follow_order_terms'),
        ('cases', '0001_initial'),
    ]

    operations = [
        migrations.AlterField(
            model_name='courtdetermination',
            name='application',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='determinations', to='applications.application'),
        ),
        migrations.AddField(
            model_name='courtdetermination',
            name='proceeding',
            field=models.ForeignKey(blank=True, help_text='The case, only for an order made without an application', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='direct_orders', to='cases.proceeding'),
        ),
        migrations.AddConstraint(
            model_name='courtdetermination',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('application__isnull', False), ('proceeding__isnull', True)), models.Q(('application__isnull', True), ('proceeding__isnull', False)), _connector='OR'), name='determination_application_or_case'),
        ),
    ]
