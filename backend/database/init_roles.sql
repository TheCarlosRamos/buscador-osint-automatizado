-- ============================================================================
-- init_roles.sql — least-privilege Postgres role for the FastAPI runtime
-- (issue #78)
--
-- Mounted into the postgres container at first boot via init_roles.sh under
-- /docker-entrypoint-initdb.d/. The migration superuser (POSTGRES_USER) keeps
-- DDL privileges; the api_worker role is what the running application uses.
--
-- This file ONLY creates the role and seals public-schema defaults. The
-- per-table GRANTs (which require the tables to exist) are applied by Alembic
-- migration 0008_apply_api_worker_grants — that migration runs as the
-- migration superuser after every schema change.
--
-- Idempotent: safe to re-execute. CREATE ROLE is wrapped in a DO-block guard;
-- REVOKE/ALTER DEFAULT PRIVILEGES are no-ops if the state is already correct.
-- ============================================================================

-- The api_worker role is created in init_roles.sh (so the password can come
-- from $API_WORKER_PASSWORD instead of being in this file). What follows runs
-- after the role exists.

-- 1. Strip any privileges granted by default to PUBLIC. Without this, every
--    role (including api_worker) would inherit USAGE/CREATE on the public
--    schema, which defeats the whole point.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;

-- 2. Allow the api_worker role to USE the public schema (look up tables by
--    unqualified name). It does NOT get CREATE — only the migration role can
--    create new tables.
GRANT USAGE ON SCHEMA public TO api_worker;

-- 3. Default privileges so any table created later by the migration superuser
--    automatically grants the right read/write to api_worker. The Alembic
--    grants migration (0008) tightens these per-table afterwards (e.g.
--    audit_logs gets INSERT/SELECT only, never UPDATE/DELETE).
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE ON TABLES TO api_worker;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO api_worker;

-- 4. Existing tables get the same baseline (some were created before this
--    init script ran in dev environments where the volume already has data).
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO api_worker;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO api_worker;
