# Postgres backup and restore

This document describes the disaster-recovery backup process for the Buscador OSINT Postgres database — what runs, where the artifacts live, and how to restore from a dump.

Owner: Group 11 (Database). Issue: [#77](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/77).

## What runs

Two scripts under `backend/scripts/`:

- `backup_db.sh` — runs `pg_dump --format=custom` (a.k.a. `-Fc`) and hands the resulting `.dump` file to `upload_backup.py`. The custom format is internally zlib-compressed, supports **selective restore** (`pg_restore -t one_table`) and **parallel restore** (`pg_restore -j 4`) — neither of which works against a plain SQL dump. On any failure the script aborts and leaves the local artifact in place for retry.
- `upload_backup.py` — uploads the dump to the SeaweedFS bucket configured by `BACKUPS_BUCKET` (default `osint-backups`) under the prefix `BACKUPS_PREFIX` (default `db/`). Reuses `backend/storage/client.py:get_s3_client` so credentials come from the same env vars as the rest of the backend.

The bash script deletes the local file **only** after a successful upload (exit code 0 from the Python helper). If anything earlier fails (`pg_dump`, upload) the local file stays on disk.

## Required environment

The scripts read the same Postgres and S3 environment variables the backend already uses:

```
POSTGRES_USER          - dump runs as the migration superuser
POSTGRES_PASSWORD
POSTGRES_DB
POSTGRES_HOST
POSTGRES_PORT          - default 5432
AWS_ACCESS_KEY_ID      - used by storage.client (SeaweedFS)
AWS_SECRET_ACCESS_KEY
AWS_REGION
BACKUPS_BUCKET         - default osint-backups
BACKUPS_PREFIX         - default db/
BACKUP_DIR             - default /tmp/osint-backups (local staging dir)
```

These can come from a systemd service file, a `.env` file, or — in production — Vault via the same path the API uses.

## Schedule

Running daily at 03:00 UTC is the suggested cadence. Add this line to the operator's crontab on the host that has network access to both Postgres and SeaweedFS:

```cron
0 3 * * * /opt/osint/backend/scripts/backup_db.sh >> /var/log/osint-backup.log 2>&1
```

Replace `/opt/osint/` with wherever the repository is checked out. The log file accumulates timestamps from every run — useful when triaging missing backups.

## Verifying a backup

After a run, list the bucket:

```bash
aws --endpoint-url http://localhost:8333 s3 ls s3://osint-backups/db/
```

You should see one file per day named `osint_backup_YYYY-MM-DDTHH-MM-SSZ.dump`. Sizes will grow with audit-log volume; flag a sudden drop as suspicious (failed dump that uploaded an empty file).

## Restore

Restoration is intentionally a two-person, manual operation. Do **not** automate it. The steps:

1. Stop the application services that talk to Postgres so no new writes happen during the restore:

   ```bash
   docker compose stop backend
   ```

2. Download the chosen backup from SeaweedFS to the host:

   ```bash
   aws --endpoint-url http://localhost:8333 s3 cp \
     s3://osint-backups/db/osint_backup_2026-04-30T03-00-00Z.dump \
     /tmp/restore.dump
   ```

3. Drop and recreate the target database. **This is destructive** — confirm you have the right backup before running it:

   ```bash
   docker compose exec postgres psql -U "$POSTGRES_USER" -c "DROP DATABASE IF EXISTS $POSTGRES_DB;"
   docker compose exec postgres psql -U "$POSTGRES_USER" -c "CREATE DATABASE $POSTGRES_DB;"
   ```

4. Restore the dump using `pg_restore`. Because `audit_logs` carries the
   append-only trigger from #26-B, we have to set the bypass marker
   `audit_log.allow_writes` for the **session that runs the restore**.
   `SET LOCAL` does NOT work here — its scope is the surrounding
   transaction, and `pg_restore` opens its own transactions for each table
   load. Use plain `SET` (session scope) prepended via `--clean
   --if-exists` would not help either, so the cleanest approach is to set
   the option at the role level for the restore session and unset it
   afterwards:

   ```bash
   docker compose exec postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
       -c "ALTER ROLE \"$POSTGRES_USER\" SET audit_log.allow_writes = 'on';"

   docker cp /tmp/restore.dump $(docker compose ps -q postgres):/tmp/restore.dump
   docker compose exec postgres pg_restore \
       -U "$POSTGRES_USER" \
       -d "$POSTGRES_DB" \
       --no-owner \
       --no-privileges \
       --jobs 4 \
       /tmp/restore.dump

   # Drop the bypass once the restore is done — future sessions must hit
   # the trigger.
   docker compose exec postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
       -c "ALTER ROLE \"$POSTGRES_USER\" RESET audit_log.allow_writes;"
   ```

   The `--jobs 4` flag does the parallel restore the custom format
   enables — drop or raise the number based on the host's CPU count.
   Selective restore (single table only) uses the same archive:
   `pg_restore -t evidences /tmp/restore.dump`.

5. **Re-apply the least-privilege grants from migration 0008.** This step
   is critical: `pg_dump` was invoked with `--no-privileges`, so the dump
   does NOT carry the per-table REVOKE / GRANT matrix. Worse, the dump
   does carry the `alembic_version` table, so when migrations run again
   they'll see `0008_api_worker_grants` already applied and skip it —
   leaving `api_worker` with the loose baseline grants from
   `init_roles.sh` (full SELECT / INSERT / UPDATE on every table) and
   *no* explicit blocks on `audit_logs` or `evidences`. The restore must
   therefore re-establish both layers explicitly:

   ```bash
   # 5.1 Restore the role and the schema baseline. The role itself
   #     survives a database drop because it lives at the cluster level.
   API_WORKER_PASSWORD=... \
     docker compose exec -T postgres bash /docker-entrypoint-initdb.d/01_init_roles.sh
   docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
     -f /docker-entrypoint-initdb.d/init_roles.sql

   # 5.2 Re-apply the strict locks from migration 0008 on the
   #     append-only and insert/select-only tables. Add any future
   #     append-only tables to this list when they land.
   docker compose exec postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "
       REVOKE UPDATE, DELETE ON audit_logs FROM api_worker;
       REVOKE UPDATE, DELETE ON evidences  FROM api_worker;
       REVOKE DELETE          ON users     FROM api_worker;
   "
   ```

6. Bring the application back up:

   ```bash
   docker compose start backend
   ```

7. Verify by hitting `/health` and running a test login. Optionally
   re-run `tests/integration/test_db_least_privilege.py` against the
   restored database to confirm the api_worker grants are intact.

## What is NOT in scope for #77

- Backup-rotation / retention on the SeaweedFS side (deleting old `.sql.gz` files older than N days). That is a separate concern and lives in the existing pruning routines in `backend/src/lifecycle/pruning.py` (issue #79). When that ramp-up lands, add an extra task that lists the backups bucket and deletes objects older than the configured retention.
- Off-site replication. The current setup keeps backups on the same SeaweedFS cluster as the rest of the project. For real disaster recovery a downstream off-site copy is required — open a separate issue when that requirement formalises.
