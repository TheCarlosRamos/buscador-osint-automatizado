"""URL validation helpers shared by every scraper plugin (issue #377).

A scraper result's ``source_url`` is what an investigator clicks and what
lands in the evidence-grade dossier (CPP Art. 158-B). Fabricated or
placeholder links break the chain of custody and create false positives,
so every plugin must emit only URLs that pass :func:`is_valid_public_url`.
"""

from __future__ import annotations

from urllib.parse import urlparse

# Reserved namespaces that never resolve to a real public document. A URL
# whose host falls in any of these is a placeholder/fabricated link.
_NON_RESOLVING_SUFFIXES: tuple[str, ...] = (".invalid", ".test", ".example", ".localhost")
_NON_RESOLVING_DOMAINS: tuple[str, ...] = ("example.com", "example.org", "example.net")


def is_valid_public_url(url: str | None) -> bool:
    """``True`` when ``url`` looks like a real, fetchable public web address.

    Rejects empty/non-string values, anything without an ``http``/``https``
    scheme, hosts without a dot (``localhost`` and bare host-only strings),
    and reserved non-resolving namespaces (``*.invalid``, ``*.test``,
    ``*.example``, ``*.localhost`` and the ``example.com/org/net``
    documentation domains).

    Note: this is a *syntactic* guard. It cannot tell whether a real-looking
    host actually serves the document — that is why fabricated URLs are
    removed at the source (the synthetic demo fallbacks) rather than detected
    here.
    """
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host or "." not in host:
        return False
    if host.endswith(_NON_RESOLVING_SUFFIXES):
        return False
    return not (host in _NON_RESOLVING_DOMAINS or any(host.endswith(f".{d}") for d in _NON_RESOLVING_DOMAINS))
