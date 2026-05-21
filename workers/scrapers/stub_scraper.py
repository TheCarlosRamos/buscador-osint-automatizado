"""Network-free scraper plugin used to validate the worker pipeline end-to-end.

Required by issue #23 acceptance criterion: every framework piece (registry
discovery, intent routing, Celery dispatch, evidence pipeline trigger) must
be exercisable without standing up real proxy + target connectivity. The
stub returns deterministic synthetic results.

It declares ``supports=["NAME"]`` to keep the test surface tight; expanding
to all intent types would force every routing test to special-case it.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from typing import Any

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin


@scraper_plugin(name="stub", supports=["NAME"], requires_role="INVESTIGATOR")
class StubScraper(BaseScraper):
    """Deterministic synthetic scraper for plumbing tests."""

    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", ""))
        html = f"<html><body><p>Stub result for {value}</p></body></html>".encode()
        return [
            {
                "search_id": intent.get("search_id"),
                "inquiry_id": intent.get("inquiry_id"),
                "source": self.name,
                "source_url": f"https://stub.invalid/?q={value}",
                "scraped_at": datetime.now(UTC).isoformat(),
                "raw_payload": {"intent": intent, "stub": True},
                "media": [
                    {
                        "filename": "stub.html",
                        "content_type": "text/html",
                        "content_b64": base64.b64encode(html).decode("ascii"),
                    }
                ],
            }
        ]
