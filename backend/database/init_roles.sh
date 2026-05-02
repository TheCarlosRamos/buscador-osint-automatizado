#!/bin/bash
# ============================================================================
# init_roles.sh — first-boot setup for the api_worker runtime role (#78)
#
# Mounted into /docker-entrypoint-initdb.d/ so the Postgres official image
# auto-runs it on first start (when the data volume is empty). Re-running it
# manually inside an existing container is also safe — the SQL is idempotent.
#
# Reads:
#   POSTGRES_USER          — superuser used by Alembic for migrations
#   POSTGRES_DB            — target database
#   API_WORKER_PASSWORD    — password to assign to the api_worker role
#                            (REQUIRED — fail-fast when missing)
# ============================================================================
set -euo pipefail

: "${API_WORKER_PASSWORD:?API_WORKER_PASSWORD must be set in the postgres container env}"

# 1. Create or update the api_worker role. We avoid putting the password in
#    init_roles.sql so the file can be reviewed and committed without secrets.
#    The password is passed via psql's -v flag and substituted as :'pwd', which
#    applies proper SQL string escaping — so a password containing a single
#    quote (e.g. `s3cur3'p@ss`) cannot break out and corrupt the surrounding
#    DDL. The CREATE ROLE inside the DO block runs without a password (DO
#    blocks do not honour psql substitution); the ALTER ROLE that follows is
#    a top-level command where :'pwd' is resolved correctly.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v pwd="$API_WORKER_PASSWORD" <<-PRESQL
    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'api_worker') THEN
            CREATE ROLE api_worker LOGIN;
        END IF;
    END
    \$\$;

    ALTER ROLE api_worker WITH LOGIN PASSWORD :'pwd';
PRESQL

# 2. Apply the schema-level defaults / revokes / baseline grants.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -f /docker-entrypoint-initdb.d/init_roles.sql
