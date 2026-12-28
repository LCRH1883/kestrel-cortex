import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("core", "0006_display_settings"),
    ]

    operations = [
        migrations.CreateModel(
            name="SignInTimes",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("idle_minutes", models.PositiveSmallIntegerField(default=0)),
                ("session_hours", models.PositiveSmallIntegerField(default=336)),
                ("changed_at", models.DateTimeField()),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name="TwoStepSignIn",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("secret", models.TextField(help_text="Encrypted (platform/two_step.py); never logged or returned")),
                ("enrolment", models.UUIDField(default=uuid.uuid4, help_text="New for every setup")),
                ("started_at", models.DateTimeField()),
                ("enabled_at", models.DateTimeField(blank=True, null=True)),
                ("last_step", models.BigIntegerField(default=0, help_text="Time step of the last accepted code: none is used twice")),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name="TwoStepRecoveryCode",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("digest", models.CharField(max_length=64)),
                ("used_at", models.DateTimeField(blank=True, null=True)),
                ("two_step", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="recovery_codes", to="core.twostepsignin")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("two_step", "digest"), name="unique_two_step_recovery_code")],
            },
        ),
    ]
