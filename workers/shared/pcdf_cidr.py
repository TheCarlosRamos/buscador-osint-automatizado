"""PCDF institutional CIDR blocks for egress anonymity checks (issue #24).

Operators configure the allowlist via ``PCDF_CIDR_BLOCKS`` (comma-separated
CIDR notation). The anonymity integration test asserts that traffic routed
through :class:`~workers.shared.proxy_client.ProxyClient` does not egress
from an address inside these ranges.
"""

from __future__ import annotations

import ipaddress
import os

# Aligns with SIEM custom rule 100003 and workers NetworkPolicy deny lists.
DEFAULT_PCDF_CIDR_BLOCKS = "10.0.0.0/8,172.16.0.0/12"


def load_pcdf_cidr_blocks(*, raw: str | None = None) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Parse CIDR blocks from ``raw`` or the ``PCDF_CIDR_BLOCKS`` env var."""
    value = raw if raw is not None else os.environ.get("PCDF_CIDR_BLOCKS", DEFAULT_PCDF_CIDR_BLOCKS)
    value = value.strip()
    if not value:
        return []

    blocks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        blocks.append(ipaddress.ip_network(part, strict=False))
    return blocks


def find_matching_pcdf_block(
    ip_str: str,
    blocks: list[ipaddress.IPv4Network | ipaddress.IPv6Network],
) -> str | None:
    """Return the first matching CIDR string if ``ip_str`` is inside the allowlist."""
    addr = ipaddress.ip_address(ip_str.strip())
    for block in blocks:
        if addr in block:
            return str(block)
    return None
