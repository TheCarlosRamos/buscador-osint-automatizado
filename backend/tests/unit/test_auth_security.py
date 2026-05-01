"""Unit tests for password hashing + JWT helpers."""

from __future__ import annotations

import time
from datetime import UTC, datetime

import jwt
import pytest

from src.auth import security
from src.core.config import AuthSettings

pytestmark = pytest.mark.unit


def test_hash_and_verify_password_round_trip() -> None:
    hashed = security.hash_password("hunter2-very-strong")
    assert hashed != "hunter2-very-strong"
    assert security.verify_password("hunter2-very-strong", hashed) is True
    assert security.verify_password("wrong", hashed) is False


def test_verify_password_handles_invalid_hash_gracefully() -> None:
    assert security.verify_password("anything", "not-a-bcrypt-hash") is False


def test_hash_refresh_token_is_deterministic_sha256() -> None:
    digest_a = security.hash_refresh_token("abc")
    digest_b = security.hash_refresh_token("abc")
    digest_c = security.hash_refresh_token("abd")
    assert digest_a == digest_b
    assert digest_a != digest_c
    assert len(digest_a) == 64


def test_generate_refresh_token_unique_and_urlsafe() -> None:
    a = security.generate_refresh_token()
    b = security.generate_refresh_token()
    assert a != b
    assert all(ch.isalnum() or ch in "-_" for ch in a)


def test_create_and_decode_access_token() -> None:
    settings = AuthSettings(jwt_secret_key="unit-test-secret", access_token_ttl_minutes=15)
    token, expires_in = security.create_access_token(
        user_id=42,
        role="ADMINISTRATOR",
        session_id=7,
        settings=settings,
        secret=settings.jwt_secret_key,
    )
    assert expires_in == 15 * 60
    payload = security.decode_access_token(token, settings, settings.jwt_secret_key)
    assert payload["sub"] == "42"
    assert payload["role"] == "ADMINISTRATOR"
    assert payload["sid"] == 7
    assert payload["type"] == "access"
    assert payload["exp"] > int(datetime.now(UTC).timestamp())


def test_decode_access_token_rejects_bad_secret() -> None:
    settings = AuthSettings(jwt_secret_key="real-secret")
    token, _ = security.create_access_token(1, "INVESTIGATOR", 1, settings, "real-secret")
    with pytest.raises(jwt.InvalidSignatureError):
        security.decode_access_token(token, settings, "different-secret")


def test_decode_access_token_rejects_expired() -> None:
    settings = AuthSettings(jwt_secret_key="s", access_token_ttl_minutes=0)
    token, _ = security.create_access_token(1, "INVESTIGATOR", 1, settings, "s")
    time.sleep(1)
    with pytest.raises(jwt.ExpiredSignatureError):
        security.decode_access_token(token, settings, "s")
