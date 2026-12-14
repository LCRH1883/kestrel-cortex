-- Idempotent PostgreSQL hardening for Cortex Case.
-- Creates a non-superuser application role (NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS)
-- and enables Row-Level Security (RLS) on the 5 sensitive tables.
--
-- Usage (run as the PostgreSQL superuser / database owner after migrations):
--   psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
--     -v app_role=caseorg_app \
--     -v app_password="$POSTGRES_APP_PASSWORD" \
--     -f apps/legal/server/postgres/harden.sql
--
-- Or via Django management command:
--   python manage.py setup_db_hardening

\if :{?app_role}
\else
  \set app_role caseorg_app
\endif

\if :{?app_password}
\else
  \set app_password ''
\endif

SELECT set_config('caseorg._harden_role', :'app_role', false);
SELECT set_config('caseorg._harden_password', :'app_password', false);

DO $$
DECLARE
  v_role text := current_setting('caseorg._harden_role');
  v_pass text := current_setting('caseorg._harden_password');
  v_db   text := current_database();
  v_tbl  text;
  v_tables text[] := ARRAY[
    'review_privilegeassessment',
    'review_restriction',
    'documents_usegrant',
    'ai_mcptoken',
    'correspondence_mailaccount'
  ];
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_role) THEN
    IF v_pass <> '' THEN
      EXECUTE format(
        'CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD %L',
        v_role, v_pass
      );
    ELSE
      EXECUTE format(
        'CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS',
        v_role
      );
    END IF;
  ELSE
    EXECUTE format(
      'ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS',
      v_role
    );
    IF v_pass <> '' THEN
      EXECUTE format('ALTER ROLE %I PASSWORD %L', v_role, v_pass);
    END IF;
  END IF;

  EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', v_db, v_role);
  EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', v_role);
  EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO %I', v_role);
  EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO %I', v_role);
  EXECUTE format(
    'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I',
    v_role
  );
  EXECUTE format(
    'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO %I',
    v_role
  );

  FOREACH v_tbl IN ARRAY v_tables LOOP
    IF EXISTS (
      SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = v_tbl
    ) THEN
      EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', v_tbl);
      EXECUTE format('DROP POLICY IF EXISTS caseorg_actor_context_policy ON public.%I', v_tbl);
      EXECUTE format(
        $pol$
        CREATE POLICY caseorg_actor_context_policy ON public.%I
          FOR ALL
          USING (
            current_setting('caseorg.rls_bypass', true) = 'on'
            OR COALESCE(current_setting('caseorg.actor_id', true), '') ~ '^[0-9]+$'
          )
          WITH CHECK (
            current_setting('caseorg.rls_bypass', true) = 'on'
            OR COALESCE(current_setting('caseorg.actor_id', true), '') ~ '^[0-9]+$'
          )
        $pol$,
        v_tbl
      );
    END IF;
  END LOOP;
END
$$;

-- Clear temporary session settings.
SELECT set_config('caseorg._harden_role', '', false);
SELECT set_config('caseorg._harden_password', '', false);
