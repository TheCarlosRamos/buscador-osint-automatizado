"""Unit tests for the in-memory mock TSA (#69 §6).

Pins that ``mock_timestamp_signature``:

- Returns bytes that parse as a structurally-valid ``TimeStampResp``.
- Embeds the SHA-256 of the input in the message imprint (so a future
  ``verify_evidence`` re-hashing the bytes can match).
- Does **not** perform network I/O — pinned by giving the function no
  access to ``requests`` (it lives in a separate module that doesn't
  import ``requests`` at all).
"""

from __future__ import annotations

import hashlib
import importlib

import pytest
from asn1crypto import tsp

from src.icp.mock_tsa import mock_timestamp_signature


@pytest.mark.unit
class TestMockTimestampSignature:
    def test_returns_bytes(self):
        result = mock_timestamp_signature(b"any-input")
        assert isinstance(result, bytes)
        assert len(result) > 0

    def test_round_trips_as_timestamp_resp(self):
        result = mock_timestamp_signature(b"hello")
        parsed = tsp.TimeStampResp.load(result)
        # Status field must reach "granted" so verifiers treat the
        # token as a valid response (vs. "rejection").
        assert parsed["status"]["status"].native == "granted"

    def test_embeds_sha256_of_input_in_message_imprint(self):
        signature = b"the-evidence-bytes"
        result = mock_timestamp_signature(signature)
        parsed = tsp.TimeStampResp.load(result)

        token = parsed["time_stamp_token"]
        signed_data = token["content"]
        encap = signed_data["encap_content_info"]
        tst_info = tsp.TSTInfo.load(bytes(encap["content"]))

        expected = hashlib.sha256(signature).digest()
        assert bytes(tst_info["message_imprint"]["hashed_message"]) == expected

    def test_no_network_io(self):
        """The mock module must not import ``requests`` — guards against a
        future regression that adds an HTTP call to the dev/test path."""
        module = importlib.import_module("src.icp.mock_tsa")
        # Walk the module's globals; assert nothing called ``requests``.
        assert "requests" not in module.__dict__
