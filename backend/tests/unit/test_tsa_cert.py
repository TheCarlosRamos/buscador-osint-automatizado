"""Unit tests for :mod:`src.icp.tsa_cert` (issue #68 cert metadata extraction).

We don't (yet) ship a real ICP-Brasil cert in the repo, so the happy-path
test forges a minimal RFC 3161 ``TimeStampResp`` with a self-signed cert
attached. That exercises the same asn1crypto traversal a real TSR would,
without pulling in any TSA fixture binaries.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from asn1crypto import algos, cms, core, tsp, x509
from cryptography import x509 as cryptography_x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from src.icp.mock_tsa import mock_timestamp_signature
from src.icp.tsa_cert import (
    TsaCertParseError,
    extract_tsa_cert_metadata,
)

pytestmark = pytest.mark.unit


def _build_tsr_with_cert(not_after: datetime) -> tuple[bytes, str]:
    """Forge a structurally valid TSR carrying one X.509 cert.

    Returns ``(tsr_bytes, expected_serial_hex)`` so the test can pin the
    serial parsed back out of the bytes.
    """
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = cryptography_x509.Name([cryptography_x509.NameAttribute(NameOID.COMMON_NAME, "FakeTSA Test")])
    serial = cryptography_x509.random_serial_number()
    cert = (
        cryptography_x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(serial)
        .not_valid_before(datetime.now(UTC) - timedelta(days=1))
        .not_valid_after(not_after)
        .sign(private_key, hashes.SHA256())
    )
    cert_der = cert.public_bytes(serialization.Encoding.DER)
    asn1_cert = x509.Certificate.load(cert_der)

    digest = b"\x00" * 32
    tst_info = tsp.TSTInfo(
        {
            "version": "v1",
            "policy": "1.2.3.4.999.1",
            "message_imprint": tsp.MessageImprint(
                {
                    "hash_algorithm": algos.DigestAlgorithm({"algorithm": "sha256"}),
                    "hashed_message": digest,
                }
            ),
            "serial_number": 1,
            "gen_time": datetime.now(UTC),
        }
    )
    encap = cms.EncapsulatedContentInfo(
        {
            "content_type": "tst_info",
            "content": cms.ParsableOctetString(tst_info.dump()),
        }
    )
    signed_data = cms.SignedData(
        {
            "version": "v3",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": encap,
            "certificates": [asn1_cert],
            "signer_infos": [],
        }
    )
    content_info = cms.ContentInfo({"content_type": "signed_data", "content": signed_data})
    response = tsp.TimeStampResp(
        {
            "status": tsp.PKIStatusInfo({"status": "granted"}),
            "time_stamp_token": content_info,
        }
    )
    return response.dump(), format(serial, "x")


class TestExtractTsaCertMetadata:
    def test_returns_all_none_for_mock_tsr(self) -> None:
        # Mock TSAs ship empty certificate lists by design.
        tsr = mock_timestamp_signature(b"payload")

        result = extract_tsa_cert_metadata(tsr)

        assert result.serial is None
        assert result.issuer is None
        assert result.not_after is None

    def test_extracts_serial_issuer_not_after_from_real_tsr(self) -> None:
        not_after = datetime(2030, 1, 15, 12, 0, 0, tzinfo=UTC)
        tsr_bytes, expected_serial = _build_tsr_with_cert(not_after)

        result = extract_tsa_cert_metadata(tsr_bytes)

        assert result.serial == expected_serial
        # Issuer DN includes the CN we set.
        assert result.issuer is not None
        assert "FakeTSA Test" in result.issuer
        assert result.not_after is not None
        # Note: ASN.1 encoding rounds to whole-second precision, but the
        # input was already on a whole second. Compare with .replace to
        # match tz-awareness.
        assert result.not_after.replace(microsecond=0) == not_after

    def test_raises_on_garbage_input(self) -> None:
        with pytest.raises(TsaCertParseError, match="unparseable"):
            extract_tsa_cert_metadata(b"not a TSR at all")

    def test_returns_all_none_on_empty_certificates_list(self) -> None:
        # Build a TSR with explicit empty cert list (covers the early-return
        # path even when the structural decode succeeds).
        digest = b"\x00" * 32
        tst_info = tsp.TSTInfo(
            {
                "version": "v1",
                "policy": "1.2.3.4.999.1",
                "message_imprint": tsp.MessageImprint(
                    {
                        "hash_algorithm": algos.DigestAlgorithm({"algorithm": "sha256"}),
                        "hashed_message": digest,
                    }
                ),
                "serial_number": 1,
                "gen_time": datetime.now(UTC),
                "nonce": core.Integer(1),
            }
        )
        encap = cms.EncapsulatedContentInfo(
            {
                "content_type": "tst_info",
                "content": cms.ParsableOctetString(tst_info.dump()),
            }
        )
        signed_data = cms.SignedData(
            {
                "version": "v3",
                "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
                "encap_content_info": encap,
                "certificates": [],
                "signer_infos": [],
            }
        )
        content_info = cms.ContentInfo({"content_type": "signed_data", "content": signed_data})
        response = tsp.TimeStampResp(
            {
                "status": tsp.PKIStatusInfo({"status": "granted"}),
                "time_stamp_token": content_info,
            }
        )

        result = extract_tsa_cert_metadata(response.dump())

        assert result.serial is None
        assert result.issuer is None
        assert result.not_after is None
