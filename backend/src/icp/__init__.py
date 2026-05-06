"""ICP-Brasil signing primitives — issues #20, #69.

Public surface re-exported here so call sites import from the package, not
from the inner module — keeps the boundary stable as the implementation
evolves (see issue #68 for the planned re-timestamp helper).
"""

from src.icp.icp_signature import sign_json_icp, timestamp_signature
from src.icp.mock_tsa import mock_timestamp_signature

__all__ = [
    "mock_timestamp_signature",
    "sign_json_icp",
    "timestamp_signature",
]
