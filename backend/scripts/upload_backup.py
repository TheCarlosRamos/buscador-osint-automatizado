"""Upload a single pg_dump artifact to the SeaweedFS backups bucket (#77).

Companion to ``backup_db.sh`` — kept as a separate Python entry point so the
S3 client setup (Vault + boto3 endpoint configuration) can stay shared with
the rest of the backend instead of being reimplemented in shell.

Exit codes:
- 0 on successful upload
- 1 on missing input file or upload failure (the bash wrapper preserves the
  local artifact for retry)
- 2 on configuration errors (missing env vars, etc.)
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

# The backup script lives at backend/scripts/, the storage helper at
# backend/storage/. Add the backend root to sys.path so the import works
# whether the script is invoked from a cron entry or directly.
_BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

logger = logging.getLogger("backup.upload")


def _ensure_bucket(s3_client, bucket: str) -> None:
    """create_bucket is idempotent on SeaweedFS but not on AWS — swallow the
    'already exists' error and re-raise anything else.
    """
    try:
        s3_client.create_bucket(Bucket=bucket)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).lower()
        if "bucketalreadyownedbyyou" in msg or "bucketalreadyexists" in msg or "already" in msg:
            return
        raise


def upload(
    file_path: Path,
    *,
    bucket: str,
    prefix: str,
    s3_client=None,
) -> str:
    """Upload ``file_path`` to ``s3://{bucket}/{prefix}{filename}``.

    Returns the resulting object key. Raises on failure.
    """
    if not file_path.exists():
        raise FileNotFoundError(f"backup artifact not found: {file_path}")

    if s3_client is None:
        from storage.client import get_s3_client  # noqa: PLC0415

        s3_client = get_s3_client()

    _ensure_bucket(s3_client, bucket)
    key = f"{prefix.rstrip('/')}/{file_path.name}"
    s3_client.upload_file(str(file_path), bucket, key)
    return key


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    parser = argparse.ArgumentParser(description="Upload a pg_dump artifact to SeaweedFS.")
    parser.add_argument("--file", required=True, type=Path, help="Path to the local backup file")
    parser.add_argument(
        "--bucket",
        default=os.environ.get("BACKUPS_BUCKET", "osint-backups"),
        help="Destination bucket (default: BACKUPS_BUCKET env var or 'osint-backups')",
    )
    parser.add_argument(
        "--prefix",
        default=os.environ.get("BACKUPS_PREFIX", "db/"),
        help="Object key prefix (default: BACKUPS_PREFIX env var or 'db/')",
    )
    args = parser.parse_args(argv)

    try:
        key = upload(args.file, bucket=args.bucket, prefix=args.prefix)
    except FileNotFoundError as exc:
        logger.error("upload.file_missing: %s", exc)
        return 1
    except Exception:
        logger.exception("upload.failed")
        return 1

    logger.info("upload.success bucket=%s key=%s", args.bucket, key)
    print(f"Uploaded {args.file.name} → s3://{args.bucket}/{key}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
