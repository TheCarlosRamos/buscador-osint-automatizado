import hashlib
import json
import os

import requests
from asn1crypto import algos, core, tsp
from cryptography.hazmat.primitives.serialization import pkcs12
from endesive import plain

from src.core.vault import VaultClient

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
    """Envia a assinatura ao serviço FreeTSA (RFC 3161) e retorna o token de carimbo de tempo."""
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

    response = requests.post(
        _vault.get_tsa_url(),
        data=tsq.dump(),
        headers={"Content-Type": "application/timestamp-query"},
        timeout=15,
    )
    response.raise_for_status()
    return response.content
