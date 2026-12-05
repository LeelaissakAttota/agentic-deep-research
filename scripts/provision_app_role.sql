-- Provision the restricted PostgreSQL application role used by the app runtime.
--
-- Usage (placeholders only; substitute your own values):
--   psql "<DATABASE_URL>" -v app_password='<APP_PASSWORD>' \
--       -f scripts/provision_app_role.sql
--
-- Requirements:
--   * Run as a role allowed to ALTER ROLE adr_app and to GRANT privileges
--     (normally a superuser, or a role holding ADMIN OPTION on adr_app).
--   * The database must already be at or beyond Alembic revision 0006c.
--   * The password is supplied only through the psql variable. It is never
--     written into this file, into git, or into any output printed here.
--
-- This script is idempotent. It re-asserts only the role attributes and grants
-- defined by migrations 0005, 0006, 0006a, 0006b and 0006c. It grants no
-- privilege that those migrations do not define.

\set ON_ERROR_STOP on

-- Create the role if a fresh database has not run 0006 yet; otherwise bring
-- its attributes in line with 0006 (LOGIN, NOSUPERUSER, NOBYPASSRLS, ...).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'adr_app') THEN
        CREATE ROLE adr_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
    ELSE
        ALTER ROLE adr_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
    END IF;
END
$$;

-- The password is the only secret in this script. psql's :'var' form emits a
-- properly quoted SQL literal, so quotes/backslashes in the password are safe.
ALTER ROLE adr_app LOGIN PASSWORD :'app_password';

-- The migrations grant USAGE on the schema they ran in (current_schema()).
DO $$
BEGIN
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO adr_app', current_schema());
END
$$;

-- DML on the tenant-owned tables that 0006 grants to adr_app.
DO $$
DECLARE
    tbl text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'research_sessions',
        'adr_rag_doc_chunks',
        'adr_jobs',
        'adr_invitations',
        'adr_audit_logs',
        'adr_organizations'
    ] LOOP
        IF to_regclass(format('%I.%I', current_schema(), tbl)) IS NOT NULL THEN
            EXECUTE format(
                'GRANT SELECT, INSERT, UPDATE, DELETE ON %I.%I TO adr_app',
                current_schema(),
                tbl
            );
        END IF;
    END LOOP;
END
$$;

-- 0006 keeps adr_memberships read-only for the runtime (its own membership
-- resolution). adr_tenants/adr_users stay admin-only: no grants here.
DO $$
BEGIN
    IF to_regclass(format('%I.adr_memberships', current_schema())) IS NOT NULL THEN
        EXECUTE format('GRANT SELECT ON %I.adr_memberships TO adr_app', current_schema());
    END IF;
END
$$;

-- 0006a lets the runtime read the schema-version tables.
DO $$
DECLARE
    tbl text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['alembic_version', 'schema_metadata'] LOOP
        IF to_regclass(format('%I.%I', current_schema(), tbl)) IS NOT NULL THEN
            EXECUTE format('GRANT SELECT ON %I.%I TO adr_app', current_schema(), tbl);
        END IF;
    END LOOP;
END
$$;

-- 0006b: append-only HITL audit plus control settings.
DO $$
BEGIN
    IF to_regclass(format('%I.adr_hitl_audit', current_schema())) IS NOT NULL THEN
        EXECUTE format('GRANT SELECT, INSERT ON %I.adr_hitl_audit TO adr_app', current_schema());
    END IF;
    IF to_regclass(format('%I.adr_hitl_audit_id_seq', current_schema())) IS NOT NULL THEN
        EXECUTE format(
            'GRANT USAGE, SELECT ON SEQUENCE %I.adr_hitl_audit_id_seq TO adr_app',
            current_schema()
        );
    END IF;
    IF to_regclass(format('%I.adr_control_settings', current_schema())) IS NOT NULL THEN
        EXECUTE format(
            'GRANT SELECT, INSERT, UPDATE ON %I.adr_control_settings TO adr_app',
            current_schema()
        );
    END IF;
END
$$;

-- 0006c: append-only token-usage ledger.
DO $$
BEGIN
    IF to_regclass(format('%I.adr_run_token_usage', current_schema())) IS NOT NULL THEN
        EXECUTE format(
            'GRANT SELECT, INSERT ON %I.adr_run_token_usage TO adr_app',
            current_schema()
        );
    END IF;
    IF to_regclass(format('%I.adr_run_token_usage_id_seq', current_schema())) IS NOT NULL THEN
        EXECUTE format(
            'GRANT USAGE, SELECT ON SEQUENCE %I.adr_run_token_usage_id_seq TO adr_app',
            current_schema()
        );
    END IF;
END
$$;