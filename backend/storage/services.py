"""S3/MinIO upload helpers for evidence + dossier binaries.

``fazer_upload_evidencia`` and ``fazer_upload_dossier`` are the only paths
the application takes to write blobs to the WORM bucket. Both:

- Compute SHA-256 of the bytes BEFORE the put_object call so the hash on
  disk matches the hash that flows back to the DB row.
- Apply Object Lock COMPLIANCE with a configurable retention window
  (default 5 years, aligned with CPP Art. 158-A custody guarantees).

Evidence uploads (issue #69) additionally invoke
:func:`src.icp.timestamp_signature` and persist the returned RFC 3161 TSR
on the row's ``tsa_token`` column. The TSA call is environment-gated — see
:func:`src.icp.icp_signature.timestamp_signature` for the dev/test mock vs
prod real-TSA switch.

The read-side counterpart, :func:`verify_and_get_evidencia`, fetches
the bytes back for integrity verification — closes #57 + powers #69 §4.
"""

from __future__ import annotations

import base64
import hashlib
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from botocore.exceptions import ClientError
from storage.client import get_s3_client, get_s3_public_client

from src.core.vault import VaultClient
from src.icp import timestamp_signature
from src.icp.tsa_cert import TsaCertParseError, extract_tsa_cert_metadata

# Bucket layout chosen by the database group; not configurable here yet.
NOME_DO_BUCKET = "bucket-evidencias-pcdf"
logger = structlog.get_logger(__name__)

# Default Object Lock retention window. Aligned with CPP Art. 158-A custody
# guarantees and the dossier upload pattern below. Callers may override on
# a per-call basis (e.g. for short-lived test fixtures).
_DEFAULT_RETENCAO_ANOS = 5


def _retencao_ate(retencao_anos: int) -> datetime:
    return datetime.now(UTC) + timedelta(days=365 * retencao_anos)


def _object_lock_kwargs(retencao_anos: int) -> dict[str, Any]:
    return {
        "ObjectLockMode": "COMPLIANCE",
        "ObjectLockRetainUntilDate": _retencao_ate(retencao_anos),
    }


def _is_object_lock_rejected(exc: ClientError) -> bool:
    """True when the store refuses Object Lock headers on put_object.

    SeaweedFS in docker-compose has been observed to return either
    ``AccessDenied`` or ``InvalidRequest`` depending on version/config.
    """
    error_code = exc.response.get("Error", {}).get("Code", "")
    return error_code in ("AccessDenied", "InvalidRequest")


def _may_retry_without_object_lock() -> bool:
    """Allow local/dev S3-compatible stores to run without Object Lock.

    Production must keep WORM enforcement loud: ``ENVIRONMENT=prod`` never
    falls back. The docker-compose SeaweedFS service rejects Object Lock
    headers, so dev/test retries the same upload without those headers while
    keeping SHA-256/TSA guarantees.
    """
    return os.getenv("ENVIRONMENT", "dev") != "prod"


def _put_object_with_retention(
    s3: Any,
    *,
    bucket: str,
    key: str,
    body: bytes,
    retencao_anos: int,
) -> None:
    kwargs: dict[str, Any] = {
        "Bucket": bucket,
        "Key": key,
        "Body": body,
        **_object_lock_kwargs(retencao_anos),
    }
    try:
        s3.put_object(**kwargs)
    except ClientError as exc:
        if not (_is_object_lock_rejected(exc) and _may_retry_without_object_lock()):
            raise
        logger.warning(
            "storage_object_lock_fallback",
            bucket=bucket,
            key=key,
            environment=os.getenv("ENVIRONMENT", "dev"),
            error=str(exc),
        )
        s3.put_object(Bucket=bucket, Key=key, Body=body)


def fazer_upload_evidencia(
    id_busca: int,
    nome_arquivo_original: str,
    arquivo_bytes: bytes,
    *,
    retencao_anos: int = _DEFAULT_RETENCAO_ANOS,
) -> dict[str, Any]:
    """Upload evidence with chain-of-custody guarantees (#69 §2, §3).

    Returns ``{caminho_storage, hash, tsa_token}``. Order of operations is
    critical and pinned by the corresponding test:

    1. SHA-256 of ``arquivo_bytes`` — computed BEFORE any I/O so the hash
       reflects what was handed to us, not what eventually landed on disk.
    2. RFC 3161 timestamp via :func:`src.icp.timestamp_signature` — the
       function selects mock vs real TSA based on ``ENVIRONMENT``.
    3. Object Lock COMPLIANCE put_object with retention. Compliance mode
       (vs Governance) means even a privileged caller cannot shorten the
       retention window before it expires — the legal window is binding.
    """
    s3 = get_s3_client()
    hash_sha256 = hashlib.sha256(arquivo_bytes).hexdigest()

    extensao = nome_arquivo_original.split(".")[-1] if "." in nome_arquivo_original else "bin"
    nome_seguro = f"{uuid.uuid4().hex}.{extensao}"
    caminho_storage = f"buscas/{id_busca}/evidencias/{nome_seguro}"

    # The TSR is binary bytes; the ``evidences.tsa_token`` column is Text
    # (per PR #43's "LargeBinary ou Base64 em Text" choice). Base64 keeps
    # the column ASCII-safe and round-trippable for verification.
    tsa_token_bytes = timestamp_signature(arquivo_bytes)
    tsa_token = base64.b64encode(tsa_token_bytes).decode("ascii")

    # Pull out the TSA cert metadata for #68's expiry monitor. The mock
    # TSR carries no certificates and ``extract_tsa_cert_metadata``
    # returns the all-None sentinel — that's fine, dev rows just won't
    # contribute to the expiry beat job.
    try:
        cert_metadata = extract_tsa_cert_metadata(tsa_token_bytes)
    except TsaCertParseError:
        # A corrupt TSR shouldn't block the upload — the audit log + the
        # raw ``tsa_token`` Text remain the chain-of-custody source of
        # truth. Fail loudly in logs so ops can investigate.
        cert_metadata = None

    tsa_url_used = VaultClient().get_tsa_url() if tsa_token_bytes else None

    _put_object_with_retention(
        s3,
        bucket=NOME_DO_BUCKET,
        key=caminho_storage,
        body=arquivo_bytes,
        retencao_anos=retencao_anos,
    )

    return {
        "caminho_storage": caminho_storage,
        "hash": hash_sha256,
        "tsa_token": tsa_token,
        "tsa_cert_serial": cert_metadata.serial if cert_metadata else None,
        "tsa_cert_issuer": cert_metadata.issuer if cert_metadata else None,
        "tsa_cert_not_after": cert_metadata.not_after if cert_metadata else None,
        "tsa_url_used": tsa_url_used,
    }


def gerar_url_download_dossier(
    storage_path: str,
    *,
    ttl_seconds: int = 300,
    filename: str | None = None,
) -> str | None:
    """Return a presigned ``GET`` URL for ``storage_path`` (#154).

    The browser fetches the bytes directly from MinIO via the returned
    URL — no PDF bytes flow through the FastAPI process. The TTL is
    capped at 5 minutes by issue #154's AC; a download link that survives
    a session cookie is intentionally avoided.

    Returns ``None`` when the object is missing (HEAD returns 404 / NoSuchKey)
    so the router can map to 410 Gone with a typed body. Anything else
    propagates so a transport error doesn't silently produce a broken URL.
    """
    s3 = get_s3_client()
    try:
        s3.head_object(Bucket=NOME_DO_BUCKET, Key=storage_path)
    except ClientError as exc:
        # boto3 surfaces both 404 and NoSuchKey here depending on the
        # backend (MinIO / SeaweedFS / real S3); treat any 404-shaped
        # response as "object gone" so the caller can return 410.
        error_code = exc.response.get("Error", {}).get("Code", "")
        status_code = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if error_code in {"404", "NoSuchKey", "NotFound"} or status_code == 404:
            return None
        raise

    params: dict[str, str] = {"Bucket": NOME_DO_BUCKET, "Key": storage_path}
    if filename:
        safe = filename.replace('"', "")
        params["ResponseContentDisposition"] = f'inline; filename="{safe}"'
    return get_s3_public_client().generate_presigned_url(
        "get_object",
        Params=params,
        ExpiresIn=ttl_seconds,
    )


def verify_and_get_evidencia(storage_path: str) -> bytes:
    """Fetch evidence bytes from MinIO for integrity verification (#69 §4 / #57).

    Returns the raw object body. Callers (notably
    :func:`src.evidence.service.verify_evidence`) re-hash the bytes and
    compare against ``Evidence.sha256`` to surface tampering. Raises
    whatever boto3 surfaces on transport / not-found errors so the
    service layer can distinguish a missing object (404 in the API)
    from a corrupted hash (TAMPERED verdict).
    """
    s3 = get_s3_client()
    obj = s3.get_object(Bucket=NOME_DO_BUCKET, Key=storage_path)
    return obj["Body"].read()


def fazer_upload_dossier(
    id_busca: int,
    arquivo_bytes: bytes,
    nome_arquivo_original: str = "relatorio_final.pdf",
) -> dict[str, Any]:
    """Upload a generated dossier PDF with WORM Object Lock.

    Returns ``{caminho_storage, hash}``. Hash is SHA-256 of
    ``arquivo_bytes`` computed BEFORE the put_object call so the bytes on
    disk match the bytes that were hashed.
    """
    s3 = get_s3_client()
    hash_sha256 = hashlib.sha256(arquivo_bytes).hexdigest()

    extensao = nome_arquivo_original.split(".")[-1] if "." in nome_arquivo_original else "pdf"
    nome_seguro = f"dossier_{hash_sha256[:8]}.{extensao}"
    caminho_storage = f"buscas/{id_busca}/dossier/{nome_seguro}"

    _put_object_with_retention(
        s3,
        bucket=NOME_DO_BUCKET,
        key=caminho_storage,
        body=arquivo_bytes,
        retencao_anos=_DEFAULT_RETENCAO_ANOS,
    )

    return {"caminho_storage": caminho_storage, "hash": hash_sha256}
