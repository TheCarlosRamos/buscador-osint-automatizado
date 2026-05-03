"""Unit tests for src.icp.icp_signature — sign_json_icp and timestamp_signature."""

import hashlib
import json
from unittest.mock import MagicMock, mock_open, patch

import pytest
import requests
from asn1crypto import tsp

from src.icp.icp_signature import sign_json_icp, timestamp_signature

FAKE_TSA_URL = "https://fake-tsa.test/tsr"
FAKE_SIGNATURE = b"fake-p7s-signature-bytes"
FAKE_TSR = b"fake-tsr-response"


def _make_key_cert():
    return MagicMock(), MagicMock()


@pytest.mark.unit
class TestSignJsonIcp:
    def test_returns_bytes_from_plain_sign(self):
        mock_key, mock_cert = _make_key_cert()
        with (
            patch("builtins.open", mock_open(read_data=b"pfx-bytes")),
            patch("src.icp.icp_signature.pkcs12.load_key_and_certificates", return_value=(mock_key, mock_cert, [])),
            patch("src.icp.icp_signature.plain.sign", return_value=FAKE_SIGNATURE),
        ):
            result = sign_json_icp({"a": 1}, "fake.pfx", b"pass")

        assert result == FAKE_SIGNATURE

    def test_json_serialized_with_sorted_keys(self):
        """Mesmos dados em ordem diferente devem produzir o mesmo payload para assinatura."""
        mock_key, mock_cert = _make_key_cert()
        captured = {}

        def capture_sign(data, **kwargs):
            captured["data"] = data
            return FAKE_SIGNATURE

        with (
            patch("builtins.open", mock_open(read_data=b"pfx-bytes")),
            patch("src.icp.icp_signature.pkcs12.load_key_and_certificates", return_value=(mock_key, mock_cert, [])),
            patch("src.icp.icp_signature.plain.sign", side_effect=capture_sign),
        ):
            sign_json_icp({"z": 1, "a": 2}, "fake.pfx", b"pass")

        assert captured["data"] == json.dumps({"z": 1, "a": 2}, sort_keys=True).encode("utf-8")

    def test_uses_sha256_hashalgo(self):
        mock_key, mock_cert = _make_key_cert()
        captured = {}

        def capture_sign(data, **kwargs):
            captured["kwargs"] = kwargs
            return FAKE_SIGNATURE

        with (
            patch("builtins.open", mock_open(read_data=b"pfx-bytes")),
            patch("src.icp.icp_signature.pkcs12.load_key_and_certificates", return_value=(mock_key, mock_cert, [])),
            patch("src.icp.icp_signature.plain.sign", side_effect=capture_sign),
        ):
            sign_json_icp({"x": 1}, "fake.pfx", b"pass")

        assert captured["kwargs"]["hashalgo"] == "sha256"

    def test_passes_pfx_bytes_and_password_to_pkcs12(self):
        mock_key, mock_cert = _make_key_cert()
        with (
            patch("builtins.open", mock_open(read_data=b"pfx-bytes")) as _,
            patch(
                "src.icp.icp_signature.pkcs12.load_key_and_certificates", return_value=(mock_key, mock_cert, [])
            ) as mock_load,
            patch("src.icp.icp_signature.plain.sign", return_value=FAKE_SIGNATURE),
        ):
            sign_json_icp({"x": 1}, "path/to.pfx", b"secret")

        mock_load.assert_called_once_with(b"pfx-bytes", b"secret")

    def test_passes_additional_certs_when_present(self):
        mock_key, mock_cert = _make_key_cert()
        extra_cert = MagicMock()
        captured = {}

        def capture_sign(data, **kwargs):
            captured["kwargs"] = kwargs
            return FAKE_SIGNATURE

        with (
            patch("builtins.open", mock_open(read_data=b"pfx-bytes")),
            patch(
                "src.icp.icp_signature.pkcs12.load_key_and_certificates",
                return_value=(mock_key, mock_cert, [extra_cert]),
            ),
            patch("src.icp.icp_signature.plain.sign", side_effect=capture_sign),
        ):
            sign_json_icp({"x": 1}, "fake.pfx", b"pass")

        assert captured["kwargs"]["certs"] == [extra_cert]

    def test_falls_back_to_empty_list_when_no_additional_certs(self):
        mock_key, mock_cert = _make_key_cert()
        captured = {}

        def capture_sign(data, **kwargs):
            captured["kwargs"] = kwargs
            return FAKE_SIGNATURE

        with (
            patch("builtins.open", mock_open(read_data=b"pfx-bytes")),
            patch("src.icp.icp_signature.pkcs12.load_key_and_certificates", return_value=(mock_key, mock_cert, None)),
            patch("src.icp.icp_signature.plain.sign", side_effect=capture_sign),
        ):
            sign_json_icp({"x": 1}, "fake.pfx", b"pass")

        assert captured["kwargs"]["certs"] == []


@pytest.mark.unit
class TestTimestampSignature:
    """Covers the **prod** path of :func:`timestamp_signature` — the real-TSA
    code that issues an RFC 3161 TimeStampReq over HTTP. The autouse fixture
    pins ``ENVIRONMENT=prod`` so the env-driven switch (#69) routes through
    ``requests.post`` rather than the in-memory mock; :class:`TestEnvironmentSwitch`
    below covers the mock side."""

    @pytest.fixture(autouse=True)
    def _force_prod_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ENVIRONMENT", "prod")

    def _mock_response(self, content=FAKE_TSR):
        resp = MagicMock()
        resp.content = content
        resp.raise_for_status = MagicMock()
        return resp

    def test_returns_tsr_bytes(self):
        with patch("src.icp.icp_signature.requests.post", return_value=self._mock_response()):
            result = timestamp_signature(FAKE_SIGNATURE)

        assert result == FAKE_TSR

    def test_posts_to_vault_tsa_url(self):
        with (
            patch("src.icp.icp_signature._vault.get_tsa_url", return_value=FAKE_TSA_URL),
            patch("src.icp.icp_signature.requests.post", return_value=self._mock_response()) as mock_post,
        ):
            timestamp_signature(FAKE_SIGNATURE)

        assert mock_post.call_args[0][0] == FAKE_TSA_URL

    def test_content_type_is_timestamp_query(self):
        with patch("src.icp.icp_signature.requests.post", return_value=self._mock_response()) as mock_post:
            timestamp_signature(FAKE_SIGNATURE)

        headers = mock_post.call_args[1]["headers"]
        assert headers["Content-Type"] == "application/timestamp-query"

    def test_tsq_body_contains_sha256_digest_of_input(self):
        """O corpo enviado ao TSA deve conter o SHA-256 da assinatura de entrada."""
        captured = {}

        def capture_post(url, data=None, **kwargs):
            captured["data"] = data
            return self._mock_response()

        with patch("src.icp.icp_signature.requests.post", side_effect=capture_post):
            timestamp_signature(FAKE_SIGNATURE)

        tsq = tsp.TimeStampReq.load(captured["data"])
        expected = hashlib.sha256(FAKE_SIGNATURE).digest()
        assert bytes(tsq["message_imprint"]["hashed_message"]) == expected

    def test_tsq_hash_algorithm_is_sha256(self):
        captured = {}

        def capture_post(url, data=None, **kwargs):
            captured["data"] = data
            return self._mock_response()

        with patch("src.icp.icp_signature.requests.post", side_effect=capture_post):
            timestamp_signature(FAKE_SIGNATURE)

        tsq = tsp.TimeStampReq.load(captured["data"])
        assert tsq["message_imprint"]["hash_algorithm"]["algorithm"].native == "sha256"

    def test_tsq_cert_req_is_true(self):
        """cert_req=True garante que o certificado da TSA seja incluído na resposta."""
        captured = {}

        def capture_post(url, data=None, **kwargs):
            captured["data"] = data
            return self._mock_response()

        with patch("src.icp.icp_signature.requests.post", side_effect=capture_post):
            timestamp_signature(FAKE_SIGNATURE)

        tsq = tsp.TimeStampReq.load(captured["data"])
        assert tsq["cert_req"].native is True

    def test_tsq_contains_nonce(self):
        """Nonce aleatório deve estar presente para prevenir replay attacks."""
        captured = {}

        def capture_post(url, data=None, **kwargs):
            captured["data"] = data
            return self._mock_response()

        with patch("src.icp.icp_signature.requests.post", side_effect=capture_post):
            timestamp_signature(FAKE_SIGNATURE)

        tsq = tsp.TimeStampReq.load(captured["data"])
        assert tsq["nonce"].native is not None

    def test_nonce_is_random_across_calls(self):
        nonces = []

        def capture_post(url, data=None, **kwargs):
            tsq = tsp.TimeStampReq.load(data)
            nonces.append(tsq["nonce"].native)
            return self._mock_response()

        with patch("src.icp.icp_signature.requests.post", side_effect=capture_post):
            timestamp_signature(FAKE_SIGNATURE)
            timestamp_signature(FAKE_SIGNATURE)

        assert nonces[0] != nonces[1]

    def test_raises_on_http_error(self):
        mock_resp = self._mock_response()
        mock_resp.raise_for_status.side_effect = requests.HTTPError("503 Service Unavailable")

        with patch("src.icp.icp_signature.requests.post", return_value=mock_resp):
            with pytest.raises(requests.HTTPError):
                timestamp_signature(FAKE_SIGNATURE)


@pytest.mark.unit
class TestEnvironmentSwitch:
    """The env-var-driven mock-vs-real TSA switch (#69 §6).

    ``ENVIRONMENT=prod`` MUST hit the real TSA via ``requests.post``;
    every other value MUST route through the in-memory mock and never
    touch the network. These tests pin both directions so a regression
    that silently routes prod traffic to the mock (or vice versa) breaks
    immediately.
    """

    def _fail_post(self, *_args, **_kwargs):
        # Sentinel for "this code path must not reach the network."
        raise AssertionError("requests.post should not be called in dev/test environment")

    def test_dev_environment_uses_mock(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("ENVIRONMENT", "dev")
        monkeypatch.setattr("src.icp.icp_signature.requests.post", self._fail_post)
        result = timestamp_signature(FAKE_SIGNATURE)
        # Round-trips as a valid RFC 3161 TimeStampResp.
        parsed = tsp.TimeStampResp.load(result)
        assert parsed["status"]["status"].native == "granted"

    def test_test_environment_uses_mock(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("ENVIRONMENT", "test")
        monkeypatch.setattr("src.icp.icp_signature.requests.post", self._fail_post)
        result = timestamp_signature(FAKE_SIGNATURE)
        assert tsp.TimeStampResp.load(result)["status"]["status"].native == "granted"

    def test_prod_environment_calls_real_tsa(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("ENVIRONMENT", "prod")
        called: dict[str, bool] = {"yes": False}

        def capture_post(*_args, **_kwargs):
            called["yes"] = True
            resp = MagicMock()
            resp.content = FAKE_TSR
            resp.raise_for_status = MagicMock()
            return resp

        monkeypatch.setattr("src.icp.icp_signature.requests.post", capture_post)
        result = timestamp_signature(FAKE_SIGNATURE)
        assert called["yes"] is True
        assert result == FAKE_TSR
