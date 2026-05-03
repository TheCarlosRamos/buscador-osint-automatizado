"""In-memory mock RFC 3161 Time-Stamp Authority — issue #69 §6.

Returns a structurally valid :class:`asn1crypto.tsp.TimeStampResp` for any
input, **without performing network I/O**. Used in dev / test environments
so the test suite (and a fresh checkout) doesn't hit the real FreeTSA
endpoint or rely on a homologated ICP-Brasil TSA being reachable.

The TSR is structurally valid (round-trips through ``TimeStampResp.load``)
but cryptographically untrusted — no certificate is bound to the genTime,
the message imprint is over a SHA-256 of the input, and the serial number
is a fixed dummy. **Never use the bytes returned here for any verdict that
needs legal admissibility.** The :func:`src.icp.icp_signature.timestamp_signature`
gate that selects mock vs real TSA is keyed on
:class:`src.core.config.EnvironmentSettings`; the only path to invoking
this module is ``ENVIRONMENT in {"dev", "test"}``.
"""

from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime

from asn1crypto import algos, cms, core, tsp

# Dummy OIDs / serial that won't collide with any real TSA. The serial is
# fixed (deterministic) so test snapshots stay stable across runs; the
# genTime intentionally varies so re-timestamp tests can exercise time
# progression.
_MOCK_POLICY_OID = "1.2.3.4.999.1"  # unregistered OID, mock-only
_MOCK_SERIAL_NUMBER = 0xDEADBEEF


def mock_timestamp_signature(signature_bytes: bytes) -> bytes:
    """Build an RFC 3161 ``TimeStampResp`` over ``signature_bytes``.

    The output round-trips through ``asn1crypto.tsp.TimeStampResp.load`` so
    callers that re-parse the TSR (e.g. ``verify_evidence`` in #69 PR B)
    get the same shape they would from a real TSA.
    """
    digest = hashlib.sha256(signature_bytes).digest()
    nonce = int.from_bytes(os.urandom(8), "big")

    tst_info = tsp.TSTInfo(
        {
            "version": "v1",
            "policy": _MOCK_POLICY_OID,
            "message_imprint": tsp.MessageImprint(
                {
                    "hash_algorithm": algos.DigestAlgorithm({"algorithm": "sha256"}),
                    "hashed_message": digest,
                }
            ),
            "serial_number": _MOCK_SERIAL_NUMBER,
            "gen_time": datetime.now(UTC),
            "nonce": core.Integer(nonce),
        }
    )

    encap_content_info = cms.EncapsulatedContentInfo(
        {
            "content_type": "tst_info",
            "content": cms.ParsableOctetString(tst_info.dump()),
        }
    )

    signed_data = cms.SignedData(
        {
            "version": "v3",
            "digest_algorithms": [algos.DigestAlgorithm({"algorithm": "sha256"})],
            "encap_content_info": encap_content_info,
            "certificates": [],
            "signer_infos": [],
        }
    )

    content_info = cms.ContentInfo(
        {
            "content_type": "signed_data",
            "content": signed_data,
        }
    )

    response = tsp.TimeStampResp(
        {
            "status": tsp.PKIStatusInfo({"status": "granted"}),
            "time_stamp_token": content_info,
        }
    )
    return response.dump()
