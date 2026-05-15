"""CLI command for verifying audit log hash chain integrity (#183).

Usage:

    python -m src.audit.cli verify-chain \\
        --db-url postgresql://user:pass@localhost/dbname \\
        --date-from 2026-01-01 \\
        --date-to 2026-12-31 \\
        --actor user:42

When ``--date-from``, ``--date-to``, or ``--actor`` narrow the row set, the
first row may link to a predecessor outside the window; the tool anchors the
first link using that predecessor's ``row_hash`` (or the chain-start sentinel
if the window begins at the table origin).

Exit codes:

- 0 — chain is valid (all hashes verified)
- 1 — chain is invalid (tampering detected) or DB error
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

import structlog
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from database.models import AuditLog
from src.audit.hash_chain import verify_hash_chain
from src.audit.service import resolve_chain_anchor_prev_hash

logger = structlog.get_logger(__name__)


def verify_chain_command(args: argparse.Namespace) -> int:
    """Verify the audit log hash chain from the database.

    Args:
        args: Parsed command-line arguments containing:
            - db_url: Database connection string
            - date_from: Optional start date (ISO format)
            - date_to: Optional end date (ISO format)
            - actor: Optional actor filter

    Returns:
        0 if chain is valid, 1 if invalid or error occurs.
    """
    try:
        # Create engine and session
        engine = create_engine(args.db_url, echo=False)
        session = Session(engine)

        # Build query
        query = select(AuditLog).order_by(AuditLog.created_at.asc(), AuditLog.id.asc())

        # Apply filters
        if args.date_from:
            try:
                date_from = datetime.fromisoformat(args.date_from)
                query = query.where(AuditLog.created_at >= date_from)
                logger.info("filter_applied", filter="date_from", value=args.date_from)
            except ValueError:
                logger.error("invalid_date", field="date_from", value=args.date_from)
                return 1

        if args.date_to:
            try:
                date_to = datetime.fromisoformat(args.date_to)
                query = query.where(AuditLog.created_at <= date_to)
                logger.info("filter_applied", filter="date_to", value=args.date_to)
            except ValueError:
                logger.error("invalid_date", field="date_to", value=args.date_to)
                return 1

        if args.actor:
            query = query.where(AuditLog.actor == args.actor)
            logger.info("filter_applied", filter="actor", value=args.actor)

        # Fetch rows
        rows = session.execute(query).scalars().all()
        logger.info("rows_fetched", count=len(rows))

        if not rows:
            print("✓ Empty chain (no rows to verify)")
            return 0

        anchor = resolve_chain_anchor_prev_hash(session, rows[0])
        is_valid, message = verify_hash_chain(rows, initial_prev_hash=anchor)

        if is_valid:
            print(f"✓ Chain verified: {message}")
            print(f"  Rows verified: {len(rows)}")
            print(f"  First row id: {rows[0].id} ({rows[0].created_at})")
            print(f"  Last row id: {rows[-1].id} ({rows[-1].created_at})")
            return 0
        else:
            print(f"✗ Chain invalid: {message}")
            print(f"  Rows verified: {len(rows)}")
            return 1

    except Exception as e:
        logger.error("verification_error", error=str(e), exc_info=True)
        print(f"✗ Verification failed: {e}")
        return 1


def main() -> int:
    """Parse CLI arguments and dispatch to command handler."""
    parser = argparse.ArgumentParser(
        description="Audit log hash chain verification utility (#183)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:

  # Verify entire chain
  python -m src.audit.cli verify-chain --db-url postgresql://localhost/buscador

  # Verify specific date range (anchored to the global predecessor of the first row)
  python -m src.audit.cli verify-chain \\
    --db-url postgresql://localhost/buscador \\
    --date-from 2026-05-01 \\
    --date-to 2026-05-31

  # Verify chain for specific actor
  python -m src.audit.cli verify-chain \\
    --db-url postgresql://localhost/buscador \\
    --actor user:42
        """,
    )

    subparsers = parser.add_subparsers(dest="command", help="Command to run")

    # verify-chain command
    verify_parser = subparsers.add_parser("verify-chain", help="Verify audit log hash chain")
    verify_parser.add_argument(
        "--db-url",
        required=True,
        help="Database connection URL (e.g., postgresql://user:pass@host/dbname)",
    )
    verify_parser.add_argument(
        "--date-from",
        type=str,
        help="Start date for verification window (ISO format: YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)",
    )
    verify_parser.add_argument(
        "--date-to",
        type=str,
        help="End date for verification window (ISO format: YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)",
    )
    verify_parser.add_argument(
        "--actor",
        type=str,
        help="Filter by actor (e.g., user:42, system:etl)",
    )
    verify_parser.set_defaults(func=verify_chain_command)

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 1

    if not hasattr(args, "func"):
        parser.print_help()
        return 1

    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
