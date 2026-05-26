"""Unit tests for S3 endpoint selection.

The production failure this guards against is a Celery worker running in
Docker and trying to upload to ``localhost:8333``. Inside the container,
``localhost`` is the worker itself, not SeaweedFS.
"""

from __future__ import annotations

from typing import Any

import pytest

import storage.client as storage_client
import storage.services as storage_services


@pytest.mark.unit
def test_s3_client_prefers_configured_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def fake_boto3_client(service_name: str, **kwargs: Any) -> object:
        calls.append({"service_name": service_name, **kwargs})
        return object()

    monkeypatch.setenv("S3_ENDPOINT_URL", "http://seaweedfs:8333")
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_REGION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(storage_client.boto3, "client", fake_boto3_client)

    storage_client.get_s3_client()

    assert calls == [
        {
            "service_name": "s3",
            "endpoint_url": "http://seaweedfs:8333",
            "aws_access_key_id": None,
            "aws_secret_access_key": None,
            "region_name": None,
        }
    ]


@pytest.mark.unit
def test_s3_client_falls_back_to_localhost_for_host_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def fake_boto3_client(service_name: str, **kwargs: Any) -> object:
        calls.append({"service_name": service_name, **kwargs})
        return object()

    for name in ("S3_ENDPOINT_URL", "SEAWEEDFS_ENDPOINT_URL", "AWS_ENDPOINT_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(storage_client.boto3, "client", fake_boto3_client)

    storage_client.get_s3_client()

    assert calls[0]["endpoint_url"] == "http://localhost:8333"


class _HeadClient:
    def __init__(self) -> None:
        self.head_calls: list[dict[str, Any]] = []

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        self.head_calls.append(kwargs)
        return {}


class _PresignClient:
    def __init__(self) -> None:
        self.presign_calls: list[dict[str, Any]] = []

    def generate_presigned_url(self, operation: str, **kwargs: Any) -> str:
        self.presign_calls.append({"operation": operation, **kwargs})
        return "http://localhost:8333/bucket-evidencias-pcdf/buscas/1/dossier/file.pdf?signature=ok"


@pytest.mark.unit
def test_dossier_download_uses_public_client_for_presigned_url(monkeypatch: pytest.MonkeyPatch) -> None:
    internal_client = _HeadClient()
    public_client = _PresignClient()
    monkeypatch.setattr(storage_services, "get_s3_client", lambda: internal_client)
    monkeypatch.setattr(storage_services, "get_s3_public_client", lambda: public_client)

    url = storage_services.gerar_url_download_dossier("buscas/1/dossier/file.pdf", ttl_seconds=60)

    assert url.startswith("http://localhost:8333/")
    assert internal_client.head_calls == [
        {"Bucket": "bucket-evidencias-pcdf", "Key": "buscas/1/dossier/file.pdf"}
    ]
    assert public_client.presign_calls == [
        {
            "operation": "get_object",
            "Params": {"Bucket": "bucket-evidencias-pcdf", "Key": "buscas/1/dossier/file.pdf"},
            "ExpiresIn": 60,
        }
    ]
