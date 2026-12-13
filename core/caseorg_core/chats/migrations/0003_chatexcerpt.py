import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("cases", "0001_initial"),
        ("chats", "0002_timeline"),
        ("citations", "0003_anchortag"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ChatExcerpt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(blank=True, max_length=200)),
                ("start_at", models.DateTimeField()),
                ("end_at", models.DateTimeField()),
                ("display_tz", models.CharField(blank=True, help_text="IANA zone the slice was chosen in", max_length=64)),
                ("note", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("proceeding", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="chat_excerpts", to="cases.proceeding")),
            ],
            options={
                "ordering": ["start_at", "id"],
                "constraints": [models.CheckConstraint(condition=models.Q(("end_at__gte", models.F("start_at"))), name="chat_excerpt_end_after_start")],
            },
        ),
        migrations.CreateModel(
            name="ChatExcerptPart",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("from_seq", models.PositiveIntegerField()),
                ("to_seq", models.PositiveIntegerField()),
                ("offset_seconds", models.IntegerField(default=0)),
                ("anchor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="citations.anchor")),
                ("excerpt", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="parts", to="chats.chatexcerpt")),
                ("source", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="chats.chatsource")),
            ],
            options={"ordering": ["excerpt", "id"]},
        ),
    ]
