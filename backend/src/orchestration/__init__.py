"""Search orchestration — issue #21.

Owns ``POST /api/searches`` and the surrounding lifecycle: input
validation (CPF + inquiry-number), audit-pre-dispatch, rate limiting
(10 concurrent per INVESTIGATOR), Celery hand-off, ``SEARCH_STARTED``
Kafka publish.

Read-side endpoints (``GET /api/searches/{id}/status``,
``/results``) and the timeout watchdog land in PR 4.
"""

from src.orchestration.router import router
from src.orchestration.service import (
    InvalidCPFError,
    InvalidInquiryNumberError,
    OrchestrationError,
    RateLimitExceeded,
    UnknownInquiryError,
    start_search,
)

__all__ = [
    "InvalidCPFError",
    "InvalidInquiryNumberError",
    "OrchestrationError",
    "RateLimitExceeded",
    "UnknownInquiryError",
    "router",
    "start_search",
]
