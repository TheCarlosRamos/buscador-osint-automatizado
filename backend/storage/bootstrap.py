"""Ensure S3-compatible buckets exist before the API or Celery workers handle uploads.

SeaweedFS does not auto-create buckets on first ``put_object``. Without this
bootstrap step, dossier/evidence uploads fail with ``AccessDenied`` even when
Object Lock fallback is enabled (issue seen in local Docker Compose runs).
"""

from __future__ import annotations

import os
import time
from typing import Any

import structlog
from storage.client import get_s3_client
from storage.services import NOME_DO_BUCKET

logger = structlog.get_logger(__name__)

_DEFAULT_EXPORTS_BUCKET = "osint-exports"
_DEFAULT_BOOTSTRAP_RETRIES = 10
_DEFAULT_BOOTSTRAP_RETRY_DELAY_SECONDS = 2.0


def _bucket_exists(s3: Any, bucket: str) -> bool:
    try:
        s3.head_bucket(Bucket=bucket)
        return True
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchBucket", "NotFound"):
            return False
        msg = str(exc).lower()
        if "404" in msg or "not found" in msg:
            return False
        raise


def _create_bucket(s3: Any, bucket: str) -> None:
    try:
        s3.create_bucket(Bucket=bucket)
        logger.info("storage_bucket_created", bucket=bucket)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).lower()
        if "bucketalreadyownedbyyou" in msg or "bucketalreadyexists" in msg or "already" in msg:
            return
        raise


def _is_transient_connection_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "could not connect to the endpoint url" in msg
        or "failed to establish a new connection" in msg
        or "connection refused" in msg
        or "endpointconnectionerror" in msg
    )


def ensure_buckets(*, s3: Any | None = None) -> list[str]:
    """Create application buckets when missing. Idempotent."""
    client = s3 or get_s3_client()
    exports_bucket = os.environ.get("EXPORTS_BUCKET", _DEFAULT_EXPORTS_BUCKET).strip() or _DEFAULT_EXPORTS_BUCKET
    targets = [NOME_DO_BUCKET, exports_bucket]
    retries = int(os.environ.get("STORAGE_BOOTSTRAP_RETRIES", _DEFAULT_BOOTSTRAP_RETRIES))
    delay_seconds = float(
        os.environ.get("STORAGE_BOOTSTRAP_RETRY_DELAY_SECONDS", _DEFAULT_BOOTSTRAP_RETRY_DELAY_SECONDS)
    )

    for attempt in range(1, retries + 1):
        ensured: list[str] = []
        try:
            for bucket in targets:
                if _bucket_exists(client, bucket):
                    logger.debug("storage_bucket_exists", bucket=bucket)
                else:
                    _create_bucket(client, bucket)
                ensured.append(bucket)
            return ensured
        except Exception as exc:  # noqa: BLE001
            if attempt >= retries or not _is_transient_connection_error(exc):
                raise
            logger.warning(
                "storage_bootstrap_retrying",
                attempt=attempt,
                retries=retries,
                delay_seconds=delay_seconds,
                error=str(exc),
            )
            time.sleep(delay_seconds)

    return []
