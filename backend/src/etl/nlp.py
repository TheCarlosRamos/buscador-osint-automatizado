"""spaCy NER loader — issue #53.

Lazy module-level singleton holding the ``pt_core_news_sm`` pipeline.
Each Celery worker process loads it once and reuses it for every task —
the issue's "warm cache" acceptance criterion. Loading takes ~300ms on
modern hardware; running over a sentence is sub-millisecond.

The model is downloaded by the Dockerfile / CI workflow; we don't
download at runtime. ``get_nlp`` raises immediately if the model isn't
installed so a misconfigured deploy fails loudly instead of timing out
on first request.

Out of scope (see #68): cryptographic verification of the TSA token
that signs evidence. NER results enrich the persons table; they don't
affect chain-of-custody.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from spacy.language import Language

logger = structlog.get_logger(__name__)


# Module-level cache. Each Celery prefork worker spawns its own Python
# process and gets its own copy (~50MB / process). That's by design —
# the issue's acceptance criterion explicitly calls for a warm per-
# process cache.
_nlp: Language | None = None

# spaCy entity-label → output-key mapping. We surface the three labels
# the issue spec calls out (person / org / location) and skip the rest
# (MISC, dates, etc.) — those are handled by the regex pass.
_LABEL_TO_KEY: dict[str, str] = {
    "PER": "persons",
    "PERSON": "persons",
    "ORG": "organizations",
    "LOC": "locations",
}

# Default keys returned by :func:`extract_named_entities` so callers
# can rely on the shape even when the model finds nothing.
_EMPTY_RESULT: dict[str, list[str]] = {
    "persons": [],
    "organizations": [],
    "locations": [],
}


def get_nlp() -> Language:
    """Return the cached spaCy pipeline, loading it on first call.

    Raises ``OSError`` if ``pt_core_news_sm`` isn't installed — let the
    deploy fail loudly rather than fall back to slow runtime download.
    """
    global _nlp
    if _nlp is not None:
        return _nlp
    import spacy  # noqa: PLC0415

    logger.info("spacy_nlp_loading", model="pt_core_news_sm")
    _nlp = spacy.load("pt_core_news_sm")
    logger.info("spacy_nlp_loaded", pipeline=_nlp.pipe_names)
    return _nlp


def extract_named_entities(text: str) -> dict[str, list[str]]:
    """Extract person / organization / location entities from one text.

    Returns ``{"persons": [...], "organizations": [...], "locations": [...]}``
    with deduped, sorted values. Empty dict shape on empty / non-string
    input — the ETL pipeline runs us over every string in the payload,
    so we have to be defensive about garbage.
    """
    if not isinstance(text, str) or not text.strip():
        return {key: [] for key in _EMPTY_RESULT}

    try:
        nlp = get_nlp()
    except Exception as exc:  # noqa: BLE001
        # Model load failure shouldn't crash the whole ETL pipeline —
        # the regex pass still fires. Surface the failure once via
        # structlog so the operator notices.
        logger.warning("spacy_nlp_load_failed", error=str(exc))
        return {key: [] for key in _EMPTY_RESULT}

    buckets: dict[str, set[str]] = {key: set() for key in _EMPTY_RESULT}
    doc = nlp(text)
    for ent in doc.ents:
        key = _LABEL_TO_KEY.get(ent.label_)
        if key is None:
            continue
        cleaned = ent.text.strip()
        if cleaned:
            buckets[key].add(cleaned)

    return {key: sorted(values) for key, values in buckets.items()}


def reset_cache_for_test(model: Any | None = None) -> None:
    """Reset the cached pipeline. Tests use this to swap in a fake model
    or to assert the warm-cache contract (one ``spacy.load`` call across
    multiple ``get_nlp`` calls).
    """
    global _nlp
    _nlp = model
