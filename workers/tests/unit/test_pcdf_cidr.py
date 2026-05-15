"""Unit tests for PCDF CIDR allowlist parsing (issue #24)."""

from __future__ import annotations

import pytest

from workers.shared.pcdf_cidr import find_matching_pcdf_block, load_pcdf_cidr_blocks


@pytest.mark.unit
def test_load_pcdf_cidr_blocks_parses_comma_separated() -> None:
    blocks = load_pcdf_cidr_blocks(raw="10.0.0.0/8, 172.16.0.0/12")
    assert len(blocks) == 2
    assert str(blocks[0]) == "10.0.0.0/8"


@pytest.mark.unit
def test_find_matching_pcdf_block_returns_offending_cidr() -> None:
    blocks = load_pcdf_cidr_blocks(raw="10.0.0.0/8")
    assert find_matching_pcdf_block("10.1.2.3", blocks) == "10.0.0.0/8"
    assert find_matching_pcdf_block("8.8.8.8", blocks) is None
