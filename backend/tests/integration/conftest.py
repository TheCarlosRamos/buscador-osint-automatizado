"""Integration test fixtures — requires a running Redis instance."""

import os
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import redis
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12
from cryptography.x509.oid import NameOID

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")


@pytest.fixture
def redis_client() -> redis.Redis:
    """Real Redis connection for integration tests.

    Flushes the test database on teardown.
    """
    client = redis.from_url(REDIS_URL, decode_responses=True)
    try:
        client.ping()
    except redis.ConnectionError:
        pytest.skip("Redis not available — start with: docker compose up redis -d")
    yield client
    client.flushdb()
    client.close()


def _build_test_pfx_bytes(password: bytes) -> bytes:
    """Mint a self-signed RSA-2048 PKCS12 bundle for ICP signature tests."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
            x509.NameAttribute(NameOID.COMMON_NAME, "buscador-osint-test-icp"),
        ]
    )
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return pkcs12.serialize_key_and_certificates(
        name=b"buscador-osint-test-icp",
        key=key,
        cert=cert,
        cas=None,
        encryption_algorithm=BestAvailableEncryption(password),
    )


@pytest.fixture(scope="session")
def icp_test_pfx(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, bytes]:
    """Per-session disposable PFX for ICP signature tests.

    Honors ``PFX_PASSWORD`` from the environment if set (e.g. when a
    developer wants to reproduce a deterministic run); otherwise generates
    a 32-byte random password. The PFX itself is always minted fresh into
    pytest's session tmp dir — no key material is ever committed.
    """
    env_password = os.getenv("PFX_PASSWORD")
    password = (env_password or secrets.token_urlsafe(32)).encode("utf-8")
    pfx_path = tmp_path_factory.mktemp("icp") / "test.pfx"
    pfx_path.write_bytes(_build_test_pfx_bytes(password))
    return pfx_path, password
