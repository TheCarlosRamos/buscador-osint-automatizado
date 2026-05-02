"""audit_logs UPDATE/DELETE immutability trigger

Issue #26 (sub-task #26-B). RNF04 / chain-of-custody requires the audit trail
to be append-only. We enforce this at the database level so that even a
compromised application cannot rewrite history — the API role will additionally
be REVOKEd from UPDATE/DELETE in #78, but the trigger is the last line of
defence and applies to *every* role except the bypass marker below.

The trigger raises ``insufficient_privilege`` (SQLSTATE 42501) on UPDATE or
DELETE. Migrations that legitimately need to rewrite the table (e.g. the
partitioning migration #26-C) can set ``audit_log.allow_writes = on`` at the
session level to bypass the guard. We deliberately do NOT use a SUPERUSER
check — Alembic typically runs as the migration owner, which is also the role
the API uses today, so role-based bypass would defeat the trigger.

Revision ID: 0005_audit_log_immutable
Revises: 0004_evidence_custody_health
Create Date: 2026-05-01 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_audit_log_immutable"
down_revision: str | Sequence[str] | None = "0004_evidence_custody_health"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION audit_logs_block_mutations()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF current_setting('audit_log.allow_writes', true) = 'on' THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        ELSE
            RETURN NEW;
        END IF;
    END IF;

    RAISE EXCEPTION
        'audit_logs is append-only: % is not allowed (RNF04 / CPP Art. 158-B)',
        TG_OP
        USING ERRCODE = '42501';
END;
$$;
"""

_TRIGGER_UPDATE_SQL = """
CREATE TRIGGER audit_logs_block_update
BEFORE UPDATE ON audit_logs
FOR EACH ROW
EXECUTE FUNCTION audit_logs_block_mutations();
"""

_TRIGGER_DELETE_SQL = """
CREATE TRIGGER audit_logs_block_delete
BEFORE DELETE ON audit_logs
FOR EACH ROW
EXECUTE FUNCTION audit_logs_block_mutations();
"""


def upgrade() -> None:
    op.execute(_FUNCTION_SQL)
    op.execute(_TRIGGER_UPDATE_SQL)
    op.execute(_TRIGGER_DELETE_SQL)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_logs_block_delete ON audit_logs")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_block_update ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_block_mutations()")
