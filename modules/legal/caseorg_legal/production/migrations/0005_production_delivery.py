"""ProductionDelivery: the user's record that a frozen edition was sent. Append-only at the database too:

- INSERT only for a frozen edition (a draft can't have been sent);
- UPDATE always refused; DELETE only inside the synthetic-data / case purge (SET LOCAL caseorg.allow_synthetic_purge
  = 'on'), as for redaction confirmations (migration 0002).
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


SQL = r"""
CREATE OR REPLACE FUNCTION production_guard_delivery() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NOT EXISTS (SELECT 1 FROM production_productionedition e WHERE e.id = NEW.edition_id AND e.status = 'frozen')
        THEN
            RAISE EXCEPTION 'only a frozen production edition can be recorded as sent'
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'DELETE' AND coalesce(current_setting('caseorg.allow_synthetic_purge', true), '') = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'delivery records are append-only; they cannot be changed or deleted'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER production_delivery_append_only
    BEFORE INSERT OR UPDATE OR DELETE ON production_productiondelivery
    FOR EACH ROW EXECUTE FUNCTION production_guard_delivery();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS production_delivery_append_only ON production_productiondelivery;
DROP FUNCTION IF EXISTS production_guard_delivery();
"""


class Migration(migrations.Migration):

    dependencies = [
        ('production', '0004_privilege_schedule_guard'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ProductionDelivery',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('delivered_on', models.DateField()),
                ('method', models.CharField(choices=[('email', 'Email'), ('mail', 'Mail'), ('courier', 'Courier'), ('hand', 'By hand'), ('file_share', 'File sharing link'), ('other', 'Other')], max_length=20)),
                ('recipient', models.CharField(max_length=200)),
                ('note', models.TextField(blank=True)),
                ('recorded_at', models.DateTimeField()),
                ('edition', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='deliveries', to='production.productionedition')),
                ('recorded_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['edition', 'delivered_on', 'recorded_at', 'id'],
            },
        ),
        migrations.RunSQL(SQL, REVERSE),
    ]
