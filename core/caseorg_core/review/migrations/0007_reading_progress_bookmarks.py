"""A person's pages seen and bookmarks per document version (add-only)."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0019_evidenceflag"),
        ("review", "0006_restriction_change_append_only_guard"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PageView",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("pages", models.JSONField(default=list, help_text="Sorted page numbers seen on screen (1-based)")),
                ("last_page", models.PositiveIntegerField(default=1, help_text="Where to resume reading")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="page_views",
                                           to=settings.AUTH_USER_MODEL)),
                ("version", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="page_views",
                                              to="documents.documentversion")),
            ],
            options={
                "indexes": [models.Index(fields=["user", "-updated_at"], name="review_pageview_recent_idx")],
                "constraints": [models.UniqueConstraint(fields=("user", "version"), name="review_pageview_user_version")],
            },
        ),
        migrations.CreateModel(
            name="ReaderBookmark",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=200)),
                ("page", models.PositiveIntegerField()),
                ("position", models.PositiveIntegerField(default=0, help_text="Order among its siblings")),
                ("deleted_at", models.DateTimeField(blank=True, help_text="Deleted bookmarks stay deleted in sync",
                                                    null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("parent", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                             related_name="children", to="review.readerbookmark")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="reader_bookmarks",
                                           to=settings.AUTH_USER_MODEL)),
                ("version", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                              related_name="reader_bookmarks", to="documents.documentversion")),
            ],
            options={
                "ordering": ["position", "page", "id"],
                "indexes": [models.Index(fields=["user", "version"], name="review_bookmark_owner_idx")],
            },
        ),
    ]
