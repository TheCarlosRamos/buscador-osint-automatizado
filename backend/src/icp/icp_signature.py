import hashlib
import json
import os

import requests
import structlog
from asn1crypto import algos, core, tsp
from cryptography.hazmat.primitives.serialization import pkcs12
from endesive import plain

from src.core.config import EnvironmentSettings
from src.core.vault import VaultClient
from src.icp.mock_tsa import mock_timestamp_signature

logger = structlog.get_logger(__name__)

_vault = VaultClient()


def sign_json_icp(json_data, pfx_path, pfx_password):
    data_raw = json.dumps(json_data, sort_keys=True).encode("utf-8")

    with open(pfx_path, "rb") as f:
        private_key, certificate, additional_certs = pkcs12.load_key_and_certificates(f.read(), pfx_password)

    signature = plain.sign(
        data_raw,
        key=private_key,
        cert=certificate,
        certs=additional_certs or [],
        hashalgo="sha256",
        attrs=True,
    )

    return signature


def timestamp_signature(signature_bytes: bytes) -> bytes:
    """Issue an RFC 3161 timestamp over ``signature_bytes``.

    Behavior depends on :class:`src.core.config.EnvironmentSettings`:

    - ``ENVIRONMENT=prod`` → POSTs to the TSA endpoint resolved by
      :meth:`VaultClient.get_tsa_url` and returns the live TSR.
    - ``ENVIRONMENT in {"dev", "test"}`` → delegates to the in-memory mock
      in :mod:`src.icp.mock_tsa`. Zero network I/O, structurally valid
      TSR — used by CI and local dev so the test suite isn't gated on
      FreeTSA reachability.

    Production deploys MUST set ``ENVIRONMENT=prod`` explicitly. The
    default (``"dev"``) silently falls into the mock path so a misconfigured
    prod box would never reach a real TSA — guard against that with
    deployment infra (env validation in container start, secrets manager
    enforcement, etc.). The structlog line below distinguishes the two
    paths so the wrong one is loud.
    """
    env = EnvironmentSettings().environment
    if env != "prod":
        logger.info("tsa_timestamp_mock", environment=env)
        return mock_timestamp_signature(signature_bytes)

    digest = hashlib.sha256(signature_bytes).digest()

    tsq = tsp.TimeStampReq(
        {
            "version": 1,
            "message_imprint": tsp.MessageImprint(
                {
                    "hash_algorithm": algos.DigestAlgorithm({"algorithm": "sha256"}),
                    "hashed_message": digest,
                }
            ),
            "nonce": core.Integer(int.from_bytes(os.urandom(8), "big")),
            "cert_req": True,
        }
    )

    tsa_url = _vault.get_tsa_url()
    logger.info("tsa_timestamp_real", environment=env, tsa_url=tsa_url)
    response = requests.post(
        tsa_url,
        data=tsq.dump(),
        headers={"Content-Type": "application/timestamp-query"},
        timeout=15,
    )
    response.raise_for_status()
    return response.content
