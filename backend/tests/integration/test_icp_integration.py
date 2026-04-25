"""Integration tests for src.icp.icp_signature — requer certificado real e acesso à rede (FreeTSA)."""

from pathlib import Path

import pytest
from asn1crypto import tsp

from src.icp.icp_signature import sign_json_icp, timestamp_signature

PFX_PATH = str(Path(__file__).parent.parent.parent / "mock" / "cert" / "certificado_teste.pfx")
PFX_PASSWORD = b"asdf"


@pytest.mark.integration
class TestSignJsonIcpIntegration:
    def test_sign_returns_non_empty_bytes(self):
        result = sign_json_icp({"id": 1, "valor": 10.0}, PFX_PATH, PFX_PASSWORD)
        assert isinstance(result, bytes)
        assert len(result) > 0

    def test_different_data_produces_different_signatures(self):
        sig1 = sign_json_icp({"id": 1}, PFX_PATH, PFX_PASSWORD)
        sig2 = sign_json_icp({"id": 2}, PFX_PATH, PFX_PASSWORD)
        assert sig1 != sig2

    def test_key_order_does_not_affect_signature(self):
        """Dicts com mesmas chaves em ordem diferente devem gerar a mesma assinatura."""
        sig1 = sign_json_icp({"a": 1, "z": 2}, PFX_PATH, PFX_PASSWORD)
        sig2 = sign_json_icp({"z": 2, "a": 1}, PFX_PATH, PFX_PASSWORD)
        assert sig1 == sig2


@pytest.mark.integration
class TestTimestampSignatureIntegration:
    def test_returns_bytes_from_freetsa(self):
        tsr = timestamp_signature(b"dados-de-teste-para-carimbo")
        assert isinstance(tsr, bytes)
        assert len(tsr) > 100

    def test_response_is_valid_asn1_timestamp_resp(self):
        tsr = timestamp_signature(b"dados-de-teste-para-carimbo")
        resp = tsp.TimeStampResp.load(tsr)
        assert resp["status"]["status"].native in ("granted", "granted_with_mods")

    def test_different_inputs_produce_different_tokens(self):
        tsr1 = timestamp_signature(b"input-a")
        tsr2 = timestamp_signature(b"input-b")
        assert tsr1 != tsr2
