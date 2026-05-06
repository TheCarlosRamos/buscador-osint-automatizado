#!/bin/bash
# ============================================================================
# backup_db.sh — Postgres dump + SeaweedFS upload (issue #77)
#
# Runs pg_dump against the configured Postgres in the custom format (-Fc),
# hands it to upload_backup.py for the SeaweedFS upload, and only deletes
# the local copy after a successful upload. The whole script aborts on the
# first failure (set -euo pipefail) so the local artifact is preserved for
# retry whenever anything goes wrong.
#
# Why -Fc (custom format) instead of plain SQL piped through gzip:
#   - Custom format is internally zlib-compressed (no extra gzip needed).
#   - pg_restore can do selective restores (single table, single schema)
#     against a custom-format archive — impossible with a plain SQL dump.
#   - pg_restore supports parallel restore (-j N) on custom format,
#     which can shave hours off a large database recovery.
#
# Required env:
#   POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB, POSTGRES_HOST
#   AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY  (used by storage.client)
#
# Optional env:
#   POSTGRES_PORT     default 5432
#   BACKUPS_BUCKET    default osint-backups
#   BACKUPS_PREFIX    default db/
#   BACKUP_DIR        default /tmp/osint-backups
#
# Schedule (suggested):
#   crontab line — runs daily at 03:00 UTC
#     0 3 * * * /opt/osint/backend/scripts/backup_db.sh >> /var/log/osint-backup.log 2>&1
#
# Restore:
#   See documentation/database/BACKUP_RESTORE.md
# ============================================================================
set -euo pipefail

: "${POSTGRES_USER:?POSTGRES_USER must be set}"
: "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD must be set}"
: "${POSTGRES_DB:?POSTGRES_DB must be set}"
: "${POSTGRES_HOST:?POSTGRES_HOST must be set}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"

BACKUP_DIR="${BACKUP_DIR:-/tmp/osint-backups}"
mkdir -p "$BACKUP_DIR"

TIMESTAMP=$(date -u +"%Y-%m-%dT%H-%M-%SZ")
BACKUP_FILE="$BACKUP_DIR/osint_backup_${TIMESTAMP}.dump"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[backup] $(date -u +%FT%TZ) pg_dump (custom format) $POSTGRES_DB → $BACKUP_FILE"
PGPASSWORD="$POSTGRES_PASSWORD" pg_dump \
    -h "$POSTGRES_HOST" \
    -p "$POSTGRES_PORT" \
    -U "$POSTGRES_USER" \
    --format=custom \
    --compress=9 \
    --no-owner \
    --no-privileges \
    --file "$BACKUP_FILE" \
    "$POSTGRES_DB"

BACKUP_BYTES=$(wc -c < "$BACKUP_FILE")
echo "[backup] $(date -u +%FT%TZ) wrote ${BACKUP_BYTES} bytes locally"

echo "[backup] $(date -u +%FT%TZ) uploading to SeaweedFS"
python "$SCRIPT_DIR/upload_backup.py" --file "$BACKUP_FILE"

echo "[backup] $(date -u +%FT%TZ) upload OK — removing local artifact"
rm -f "$BACKUP_FILE"

echo "[backup] $(date -u +%FT%TZ) done"
