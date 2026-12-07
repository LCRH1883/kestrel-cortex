"""Full-text GIN indexes for search.

The expressions must match search.service exactly, character for character
(`to_tsvector('simple'::regconfig, search_text)`), or PostgreSQL won't use them.
"""

from django.db import migrations

INDEXES = [
    ("search_sourceblock_fts", "extraction_sourceblock"),
    ("search_workingrevision_fts", "drafts_workingrevision"),
]


class Migration(migrations.Migration):
    dependencies = [
        ("extraction", "0001_initial"),
        ("drafts", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql=f"CREATE INDEX IF NOT EXISTS {name} ON {table} USING gin (to_tsvector('simple'::regconfig, search_text))",
            reverse_sql=f"DROP INDEX IF EXISTS {name}",
        )
        for name, table in INDEXES
    ]
