"""Egress-IP anonymity integration test (issue #24 acceptance).

Verifies that :class:`~workers.shared.proxy_client.ProxyClient` routes
outbound traffic through a configured proxy and that the observed egress
IP (via a public IP-echo service) is **not** inside the PCDF institutional
CIDR allowlist.
"""

from __future__ import annotations

import re

import pytest

from workers.shared.pcdf_cidr import find_matching_pcdf_block
from workers.shared.proxy_client import ProxyClient

# Public IP-echo endpoints; ipify is the operator manual check documented in #24.
IP_ECHO_URL = "https://api.ipify.org"
_IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


@pytest.mark.integration
def test_proxy_egress_ip_not_in_pcdf_cidr(proxy_pool, pcdf_cidr_blocks) -> None:
    """Request through ProxyPool must not egress from a PCDF-range address."""
    if not pcdf_cidr_blocks:
        pytest.fail(
            "PCDF_CIDR_BLOCKS resolved to an empty list — configure at least one CIDR "
            "(e.g. 10.0.0.0/8,172.16.0.0/12) so the anonymity gate can detect leaks.",
        )

    client = ProxyClient(
        proxy_pool,
        anonymity_required=True,
        min_delay_ms=0,
        max_delay_ms=0,
    )

    response = client.get(IP_ECHO_URL)
    assert response.ok, f"IP echo service returned HTTP {response.status_code}: {response.text!r}"

    egress_ip = response.text.strip()
    if not _IPV4_RE.match(egress_ip):
        pytest.fail(f"IP echo service returned non-IPv4 body: {response.text!r}")

    offending_cidr = find_matching_pcdf_block(egress_ip, pcdf_cidr_blocks)
    assert offending_cidr is None, (
        f"Anonymity check failed: egress IP {egress_ip} is inside PCDF CIDR {offending_cidr}. "
        "Traffic may be leaking the institutional network instead of the configured proxy. "
        "Verify PROXY_POOL_URLS, proxy health, and ANONYMITY_REQUIRED=true in production.",
    )
