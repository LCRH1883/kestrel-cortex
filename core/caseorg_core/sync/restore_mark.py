"""The note a restore leaves in a database, so the desktops syncing with it can tell (see ``restored.py``).

It is kept as the comment on ``sync_replica``: a restored backup may come from an older version that has no column
for it, and a comment is there on every schema, survives the upgrade that follows, and is part of the next backup.
Each restore adds ``{"id", "position", "at"}``; ``position`` is the last change number the restored data holds.

No Django import here: ``scripts/restore.sh`` prints ``MARK_SQL`` and runs it as the database owner.
"""

MARK_SQL = """
DO $mark$
DECLARE
  known jsonb := '[]';
  latest bigint := 0;
BEGIN
  IF to_regclass('public.sync_replica') IS NULL THEN
    RETURN;  -- a backup from before sync
  END IF;
  BEGIN
    known := obj_description('public.sync_replica'::regclass, 'pg_class')::jsonb -> 'restores';
  EXCEPTION WHEN invalid_text_representation THEN
    known := NULL;
  END;
  IF known IS NULL OR jsonb_typeof(known) <> 'array' THEN
    known := '[]';
  END IF;
  IF to_regclass('public.sync_syncchange') IS NOT NULL THEN
    EXECUTE 'SELECT coalesce(max(seq), 0) FROM public.sync_syncchange' INTO latest;
  END IF;
  EXECUTE format('COMMENT ON TABLE public.sync_replica IS %L', jsonb_build_object('restores',
    known || jsonb_build_array(jsonb_build_object('id', gen_random_uuid(), 'position', latest, 'at', now())))::text);
END
$mark$;
"""

READ_SQL = "SELECT obj_description(to_regclass('public.sync_replica'), 'pg_class')"
