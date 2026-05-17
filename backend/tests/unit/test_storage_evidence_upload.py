"""Unit tests for ``fazer_upload_evidencia`` post-#69 wire-in.

Pins the chain-of-custody contract:

- SHA-256 is computed BEFORE ``put_object`` (the bytes the storage layer
  hands to S3 are byte-identical to the bytes that were hashed).
- ``timestamp_signature`` is invoked over the same bytes.
- ``put_object`` is called with ``ObjectLockMode="COMPLIANCE"`` and a
  ``ObjectLockRetainUntilDate`` in the future (configurable retention).
- The returned dict carries ``caminho_storage``, ``hash``, and a base64
  string ``tsa_token``.

The test boundary is ``boto3.client``-equivalent (``get_s3_client``) and
``timestamp_signature``; both are monkeypatched so no network or MinIO
instance is required.
"""

from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime
from typing import Any

import pytest
from botocore.exceptions import ClientError

import storage.services as storage_services
from storage.services import fazer_upload_evidencia


class _RecordingS3:
    """Captures the kwargs that ``put_object`` saw so the test can assert
    on them. Returns a benign sentinel from ``put_object``."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"ETag": "fake"}


class _ObjectLockRejectedS3(_RecordingS3):
    def __init__(self, *, error_code: str = "AccessDenied") -> None:
        super().__init__()
        self.error_code = error_code

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if "ObjectLockMode" in kwargs:
            raise ClientError(
                {
                    "Error": {"Code": self.error_code, "Message": "Object Lock not supported."},
                    "ResponseMetadata": {"HTTPStatusCode": 403},
                },
                "PutObject",
            )
        return {"ETag": "fake"}


@pytest.fixture
def recording_s3(monkeypatch: pytest.MonkeyPatch) -> _RecordingS3:
    s3 = _RecordingS3()
    monkeypatch.setattr(storage_services, "get_s3_client", lambda: s3)
    return s3


@pytest.fixture
def fixed_tsa(monkeypatch: pytest.MonkeyPatch) -> bytes:
    fake_tsr = b"\x30\x82FAKE-TSR-BYTES"
    monkeypatch.setattr(storage_services, "timestamp_signature", lambda _bytes: fake_tsr)
    return fake_tsr


@pytest.mark.unit
class TestFazerUploadEvidencia:
    def test_returns_dict_with_storage_path_hash_and_tsa_token(self, recording_s3: _RecordingS3, fixed_tsa: bytes):
        arquivo = b"binary-evidence-bytes"
        result = fazer_upload_evidencia(42, "receita.pdf", arquivo)
        # Issue #68 added four optional cert-metadata keys; assert the
        # core trio is present plus the optionals exist (NULL is fine for
        # the fixed_tsa fixture which has no real cert).
        assert {"caminho_storage", "hash", "tsa_token"}.issubset(result.keys())
        assert {"tsa_cert_serial", "tsa_cert_issuer", "tsa_cert_not_after", "tsa_url_used"}.issubset(result.keys())
        assert result["hash"] == hashlib.sha256(arquivo).hexdigest()
        # Base64-encoded so the value fits the Text column on Evidence.tsa_token.
        assert result["tsa_token"] == base64.b64encode(fixed_tsa).decode("ascii")
        assert result["caminho_storage"].startswith("buscas/42/evidencias/")
        assert result["caminho_storage"].endswith(".pdf")

    def test_hash_matches_bytes_handed_to_put_object(self, recording_s3: _RecordingS3, fixed_tsa: bytes):
        arquivo = b"chain-of-custody-bytes"
        result = fazer_upload_evidencia(7, "evidence.bin", arquivo)
        assert len(recording_s3.calls) == 1
        body = recording_s3.calls[0]["Body"]
        # The bytes that crossed the put_object boundary are byte-identical
        # to the bytes whose hash we returned.
        assert body == arquivo
        assert hashlib.sha256(body).hexdigest() == result["hash"]

    def test_applies_object_lock_compliance_with_future_retention(self, recording_s3: _RecordingS3, fixed_tsa: bytes):
        fazer_upload_evidencia(1, "x.bin", b"x")
        kwargs = recording_s3.calls[0]
        assert kwargs["ObjectLockMode"] == "COMPLIANCE"
        retain_until = kwargs["ObjectLockRetainUntilDate"]
        assert isinstance(retain_until, datetime)
        # Retention window must extend into the future; default is 5y.
        assert retain_until > datetime.now(UTC)

    def test_retention_is_configurable_via_kwarg(self, recording_s3: _RecordingS3, fixed_tsa: bytes):
        fazer_upload_evidencia(1, "x.bin", b"x", retencao_anos=10)
        retain_until = recording_s3.calls[0]["ObjectLockRetainUntilDate"]
        # 10y window — rough upper bound check (handles leap years).
        delta_years = (retain_until - datetime.now(UTC)).days / 365.0
        assert 9.5 < delta_years < 10.5

    def test_tsa_invoked_with_evidence_bytes(self, recording_s3: _RecordingS3, monkeypatch: pytest.MonkeyPatch):
        seen: dict[str, bytes] = {}

        def capture_tsa(arquivo: bytes) -> bytes:
            seen["bytes"] = arquivo
            return b"FAKE-TSR"

        monkeypatch.setattr(storage_services, "timestamp_signature", capture_tsa)
        fazer_upload_evidencia(1, "x.bin", b"hello world")
        # Pin that the TSA saw exactly the bytes we uploaded — the TSR
        # binds to the same content that landed on disk.
        assert seen["bytes"] == b"hello world"

    @pytest.mark.parametrize("error_code", ["AccessDenied", "InvalidRequest"])
    def test_dev_seaweedfs_object_lock_rejection_retries_without_lock(
        self,
        monkeypatch: pytest.MonkeyPatch,
        fixed_tsa: bytes,
        error_code: str,
    ):
        s3 = _ObjectLockRejectedS3(error_code=error_code)
        monkeypatch.setattr(storage_services, "get_s3_client", lambda: s3)
        monkeypatch.setenv("ENVIRONMENT", "dev")
        assert fixed_tsa

        result = fazer_upload_evidencia(1, "x.bin", b"hello")

        assert result["hash"] == hashlib.sha256(b"hello").hexdigest()
        assert len(s3.calls) == 2
        assert s3.calls[0]["ObjectLockMode"] == "COMPLIANCE"
        assert "ObjectLockMode" not in s3.calls[1]
        assert s3.calls[1]["Body"] == b"hello"
