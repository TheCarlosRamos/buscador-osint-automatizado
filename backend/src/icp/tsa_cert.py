"""RFC 3161 TimeStampToken certificate metadata extraction — issue #68.

Reads the bytes returned by :func:`src.icp.icp_signature.timestamp_signature`
(or pulled back from ``Evidence.tsa_token`` after base64-decoding) and pulls
out the metadata the re-stamp pipeline needs to know:

- The signing certificate's **serial** (hex string, no ``0x`` prefix, lower
  case) — uniquely identifies the cert at the issuing CA.
- The signing certificate's **issuer DN** — RFC 4514 string form.
- The certificate's ``notAfter`` — UTC datetime; this is what the daily
  expiry monitor compares against ``now() + 6 months``.

Behaviour on a TSR that does NOT include a certificate (RFC 3161 §2.4.2:
the TSA may omit certificates if the requester didn't set ``cert_req=True``
or if the TSA decided not to attach them) — return ``TsaCertMetadata`` with
all fields ``None``. Mock TSRs from :mod:`src.icp.mock_tsa` always hit this
path because their certificate list is empty by design.

Re-uses the ``asn1crypto`` parser already pulled in by
:mod:`src.icp.icp_signature`, so no new dependency is added.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import structlog
from asn1crypto import cms, tsp, x509

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class TsaCertMetadata:
    """The fields the expiry monitor + re-stamp planner consume.

    ``serial`` is the cert's ``serialNumber`` formatted as a lower-case hex
    string (no ``0x`` prefix). ``issuer`` is the issuer DN in RFC 4514 form.
    ``not_after`` is the cert's ``notAfter`` validity bound, normalised to
    a tz-aware ``datetime`` in UTC. All three are ``None`` when the TSR
    carried no certificate.
    """

    serial: str | None
    issuer: str | None
    not_after: datetime | None


class TsaCertParseError(ValueError):
    """Raised when the bytes don't decode as a RFC 3161 TimeStampResp."""


def extract_tsa_cert_metadata(tsr_bytes: bytes) -> TsaCertMetadata:
    """Decode ``tsr_bytes`` and return the TSA cert metadata.

    Empty / missing certificate is **not** an error — returns the all-None
    sentinel. Anything that fails to decode as ``TimeStampResp`` raises
    :class:`TsaCertParseError` so a corrupt token bubbles up instead of
    silently producing a NULL row that we can't re-stamp later.
    """
    try:
        response = tsp.TimeStampResp.load(tsr_bytes)
    except (ValueError, KeyError, TypeError) as exc:
        raise TsaCertParseError(f"tsr.unparseable:{exc}") from exc

    token = response["time_stamp_token"]
    if token is None or token.native is None:
        return TsaCertMetadata(None, None, None)

    # ``time_stamp_token`` is a CMS ContentInfo wrapping SignedData. Cast
    # is safe — RFC 3161 §2.4.2 mandates this exact structure.
    content = token["content"]
    if not isinstance(content, cms.SignedData):
        return TsaCertMetadata(None, None, None)

    certificates = content["certificates"]
    if certificates is None or len(certificates) == 0:
        # Mock TSAs and bare prod TSAs that don't attach the cert land here.
        return TsaCertMetadata(None, None, None)

    # Pick the first X.509 cert. Real TSAs may attach a chain; the leaf
    # (the TSA's signing cert) is always present and that's the one
    # whose expiry drives the re-stamp window. ``CertificateChoices``
    # may also carry attribute certificates we're not interested in.
    leaf: x509.Certificate | None = None
    for choice in certificates:
        if isinstance(choice.chosen, x509.Certificate):
            leaf = choice.chosen
            break

    if leaf is None:
        return TsaCertMetadata(None, None, None)

    serial_int: int = leaf["tbs_certificate"]["serial_number"].native
    serial_hex = format(serial_int, "x")
    issuer_dn = leaf.issuer.human_friendly
    not_after = leaf["tbs_certificate"]["validity"]["not_after"].native

    return TsaCertMetadata(serial=serial_hex, issuer=issuer_dn, not_after=not_after)
