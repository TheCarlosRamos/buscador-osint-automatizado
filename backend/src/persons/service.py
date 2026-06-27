"""Person identity-resolution service (issue #91).

Public surface — four functions that all take ``db: Session`` first per project
convention and return ORM objects (not DTOs):

- :func:`compute_dedup_key` — deterministic dedup key from unique identifiers
  (CPF / CNPJ / primary email) or, as a fallback, the normalised name.
- :func:`process_person` — orchestration entry point. Idempotently inserts a
  :class:`database.models.Person` row or merges into the existing one for the
  given ``search_id``.
- :func:`merge_existing_person` — non-destructive enrichment of an existing
  :class:`Person`. JSON list columns get a deduped union; ``confidence_score``
  evolves per the rule documented in this module.
- :func:`get_persons_by_search` — straightforward query helper.

Reuses utilities already available in :mod:`src.etl.normalize`,
:mod:`src.etl.dedupe`, and :mod:`src.etl.confidence`. The ETL pipeline's
``load`` task in :mod:`src.queue.etl_tasks` calls this service directly
(migration done by #124); when an upstream stage already computed a
``confidence_score``, the service preserves it rather than recomputing.

English ↔ Portuguese mapping (vs. ``documentation/database/MODELAGEM_BANCO_DADOS.md``):

    PESSOA            -> persons
      idPessoa        -> id
      idBusca         -> search_id
      nomeNormalizado -> full_name_normalized
      dedupKey        -> name_dedup_key
      aliasJSON       -> names_aliases
      telefonesJSON   -> phones
      emailsJSON      -> emails
      enderecosJSON   -> addresses
      scoreConfianca  -> confidence_score

The service function names map as: ``gerar_chave_deduplicacao`` → :func:`compute_dedup_key`,
``processar_identidade`` → :func:`process_person`, ``merge_pessoa_existente`` →
:func:`merge_existing_person`, ``get_pessoas_por_busca`` → :func:`get_persons_by_search`.

Confidence-score evolution rule
-------------------------------

On INSERT the score is the standard
:func:`src.etl.confidence.compute_confidence` value for the source. On MERGE,
the score is ``max(existing, new) + 0.05`` capped at 1.0 **only when the
incoming source is one we have not seen before for this profile**. Repeated
hits from the same source do not bump the score. The list of seen sources is
tracked under ``extras["_sources"]`` so the rule survives across calls.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING, Any

from src.etl.confidence import compute_confidence
from src.etl.dedupe import merge_persons
from src.etl.name_parsing import parse_brazilian_name
from src.etl.normalize import (
    name_dedup_key,
    normalize_cpf,
    normalize_email,
    normalize_name,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from database.models import Person


_CONFIDENCE_BUMP_NEW_SOURCE = 0.05
# Stronger bump when the structured-name parser (#55) finds a matching
# surname between an incoming candidate and the existing row. The
# surname is the highest-signal field in a name comparison — a same-
# surname match on top of a same source is corroborating evidence.
_CONFIDENCE_BUMP_SURNAME_MATCH = 0.10
_CONFIDENCE_MAX = 1.0
_NON_DIGITS = re.compile(r"\D")

# Column limits for ``database.models.Person`` name fields. NER over evidence
# text can surface a "name" that is really a URL or other long token (e.g. a
# DODF gazette link with a 150-char slug); inserting it verbatim raised
# ``StringDataRightTruncation`` and the ``etl.load`` task retried forever, so
# the search never reached its completion accounting and hung. Truncating to
# the column width keeps a noisy name from stalling the whole pipeline.
_PERSON_FIELD_LIMITS = {
    "full_name_normalized": 255,
    "name_dedup_key": 255,
    "first_name": 128,
    "middle_names": 255,
    "surname": 128,
    "suffix": 32,
}


def _fit(value: str | None, field: str) -> str | None:
    """Clip ``value`` to the persons-column width for ``field`` (``None`` passes through)."""
    if value is None:
        return None
    return value[: _PERSON_FIELD_LIMITS[field]]


def _normalize_cnpj(raw: str) -> str | None:
    """Strip non-digits and return the 14-digit CNPJ, or ``None`` if invalid."""
    if not raw:
        return None
    digits = _NON_DIGITS.sub("", raw)
    return digits if len(digits) == 14 else None


def compute_dedup_key(identifiers: dict[str, Any]) -> str:
    """Deterministic dedup key derived from unique identifiers.

    Resolution order (the first one present wins):

    1. ``cpf`` (digits-only, 11 chars) → ``"cpf:<digits>"``
    2. ``cnpj`` (digits-only, 14 chars) → ``"cnpj:<digits>"``
    3. ``primary_email`` or ``email`` (lower-cased, valid form) → ``"email:<addr>"``
    4. ``full_name`` → ``"name:<accent-stripped-lower>"``
    5. fallback: ``sha256`` of the canonicalised JSON of all identifiers

    The fallback exists so the function is total — the caller never has to handle
    "no identifiers at all" specially.
    """
    cpf = identifiers.get("cpf")
    if cpf:
        digits = normalize_cpf(cpf)
        if digits:
            return f"cpf:{digits}"

    cnpj = identifiers.get("cnpj")
    if cnpj:
        digits = _normalize_cnpj(cnpj)
        if digits:
            return f"cnpj:{digits}"

    email = identifiers.get("primary_email") or identifiers.get("email")
    if email:
        normalized = normalize_email(email)
        if normalized:
            return f"email:{normalized}"

    full_name = identifiers.get("full_name") or identifiers.get("name")
    if full_name:
        key = name_dedup_key(full_name)
        if key:
            return f"name:{key}"

    canonical = json.dumps(identifiers, sort_keys=True, default=str, ensure_ascii=False)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def process_person(
    db: Session,
    search_id: int,
    extracted: dict[str, Any],
    *,
    source: str = "default",
) -> Person:
    """Insert or merge a person row for ``search_id``.

    The ``extracted`` dict mirrors what the ETL pipeline produces: optional
    ``full_name``, ``cpf`` / ``cnpj`` / ``email`` / ``primary_email`` for the
    dedup key, plus the list-valued enrichment fields ``aliases`` / ``phones``
    / ``emails`` / ``addresses`` and an arbitrary ``extras`` dict. ``source``
    drives the confidence-score weighting.
    """
    from database.models import Person  # noqa: PLC0415 - avoid circular import at module load

    full_name = normalize_name(extracted.get("full_name") or extracted.get("name") or "")
    # The ETL pipeline supplies emails as a list; surface the first one as the
    # singular `primary_email` so compute_dedup_key can prefer it over the name.
    extracted_for_key: dict[str, Any] = {**extracted, "full_name": full_name}
    if "primary_email" not in extracted_for_key and "email" not in extracted_for_key:
        emails_list = extracted.get("emails") or []
        if emails_list:
            extracted_for_key["primary_email"] = emails_list[0]
    dedup_key = compute_dedup_key(extracted_for_key)

    existing = db.query(Person).filter(Person.search_id == search_id, Person.name_dedup_key == dedup_key).first()
    if existing is not None:
        return merge_existing_person(db, existing, extracted_for_key, source=source)

    # Honour a pre-computed confidence_score when the caller supplied one
    # (typical for the ETL pipeline, whose ``transform_confidence`` stage
    # already ran). Fall back to recomputing only when absent — otherwise
    # this service would silently overwrite the pipeline's value.
    pre_computed = extracted.get("confidence_score")
    if pre_computed is None:
        confidence = compute_confidence(extracted_for_key, source)
    else:
        confidence = float(pre_computed)
    extras = dict(extracted.get("extras") or {})
    extras["_sources"] = [source] if source else []

    # Structured-name decomposition (#55). The parser handles
    # Brazilian particles + suffixes (Filho / Neto / Jr) so dossiers
    # can render the formal surname and #54's link-builder can match
    # on surname equality.
    name_components = parse_brazilian_name(full_name).to_dict()

    person = Person(
        search_id=search_id,
        full_name_normalized=_fit(full_name, "full_name_normalized"),
        name_dedup_key=_fit(dedup_key, "name_dedup_key"),
        first_name=_fit(name_components["first_name"], "first_name"),
        middle_names=_fit(name_components["middle_names"], "middle_names"),
        surname=_fit(name_components["surname"], "surname"),
        suffix=_fit(name_components["suffix"], "suffix"),
        names_aliases=_dedupe_list(extracted.get("aliases") or []),
        phones=_dedupe_list(extracted.get("phones") or []),
        emails=_dedupe_list(extracted.get("emails") or []),
        addresses=_dedupe_list(extracted.get("addresses") or []),
        extras=extras,
        confidence_score=confidence,
    )
    db.add(person)
    db.flush()
    return person


def merge_existing_person(
    db: Session,
    existing: Person,
    new_data: dict[str, Any],
    *,
    source: str = "default",
) -> Person:
    """Non-destructively enrich ``existing`` with ``new_data`` and refresh the score.

    Delegates the JSON-array union to :func:`src.etl.dedupe.merge_persons`,
    which is already battle-tested by the ETL pipeline. Confidence evolves per
    the rule in this module's docstring (max + 0.05 bump per new source, capped
    at 1.0).
    """
    existing_dict: dict[str, Any] = {
        "full_name": existing.full_name_normalized or "",
        "name_dedup_key": existing.name_dedup_key or "",
        "aliases": list(existing.names_aliases or []),
        "phones": list(existing.phones or []),
        "emails": list(existing.emails or []),
        "addresses": list(existing.addresses or []),
        "extras": dict(existing.extras or {}),
    }

    sources_seen = list(existing_dict["extras"].get("_sources", []))
    new_source_seen = bool(source) and source not in sources_seen
    if new_source_seen:
        sources_seen.append(source)

    candidate: dict[str, Any] = {
        "full_name": new_data.get("full_name", ""),
        "aliases": list(new_data.get("aliases") or []),
        "phones": list(new_data.get("phones") or []),
        "emails": list(new_data.get("emails") or []),
        "addresses": list(new_data.get("addresses") or []),
        "extras": dict(new_data.get("extras") or {}),
    }
    merged = merge_persons(existing_dict, candidate)

    # Re-derive structured name components from the merged full name
    # so the canonical row stays in sync with the post-merge display
    # form. Empty / missing components fall through as ``None``.
    new_components = parse_brazilian_name(merged["full_name"]).to_dict()
    surname_was_matching = (
        bool(existing.surname) and bool(new_components["surname"]) and existing.surname == new_components["surname"]
    )
    existing.full_name_normalized = _fit(merged["full_name"], "full_name_normalized")
    existing.name_dedup_key = _fit(merged["name_dedup_key"], "name_dedup_key")
    existing.first_name = _fit(new_components["first_name"], "first_name")
    existing.middle_names = _fit(new_components["middle_names"], "middle_names")
    existing.surname = _fit(new_components["surname"], "surname")
    existing.suffix = _fit(new_components["suffix"], "suffix")
    existing.names_aliases = merged["aliases"]
    existing.phones = merged["phones"]
    existing.emails = merged["emails"]
    existing.addresses = merged["addresses"]
    existing.extras = {**merged["extras"], "_sources": sources_seen}

    # Honour a pre-computed candidate confidence_score when supplied (same
    # rationale as :func:`process_person`): the ETL pipeline's
    # ``transform_confidence`` stage runs before ``load`` and the resulting
    # value should not be silently overwritten.
    pre_computed = new_data.get("confidence_score")
    if pre_computed is None:
        new_score = compute_confidence(candidate, source)
    else:
        new_score = float(pre_computed)
    base = max(float(existing.confidence_score or 0.0), new_score)
    bump = 0.0
    if new_source_seen:
        bump += _CONFIDENCE_BUMP_NEW_SOURCE
    # Surname-match bump (#55): corroborating evidence beyond the
    # source signal. Only fires when the existing row already had a
    # parsed surname AND the candidate's surname matches it — guards
    # against bumping single-name records ("Ana") whose surname is
    # ``None``.
    if surname_was_matching:
        bump += _CONFIDENCE_BUMP_SURNAME_MATCH
    existing.confidence_score = round(min(_CONFIDENCE_MAX, base + bump), 3)

    db.flush()
    return existing


def get_persons_by_search(db: Session, search_id: int) -> list[Person]:
    """All :class:`Person` rows for ``search_id`` ordered by id."""
    from database.models import Person  # noqa: PLC0415

    return list(db.query(Person).filter(Person.search_id == search_id).order_by(Person.id).all())


def list_persons_for_search_results(db: Session, search_id: int) -> list[dict[str, Any]]:
    """API-shaped person list for ``GET /api/searches/{id}/results`` (#56).

    Distinct from :func:`get_persons_by_search` because the API needs:

    - dicts (not ORM rows) so the router can serialize without an extra
      mapping pass;
    - ``confidence_score`` as a Python ``float`` (the column is
      ``Numeric(4, 3)`` and arrives as ``Decimal``, which Pydantic /
      JSON serialises with stringly-typed precision noise);
    - ordering by ``confidence_score DESC, id DESC`` so the default
      API order matches the default UI sort (``Confiança ↓``);
    - LGPD: the JSON list columns (``phones``, ``emails``, ``addresses``)
      are surfaced as-is — they're already RBAC-gated by the parent
      search (the search endpoint enforces this; we don't need a
      second gate here). ``sources`` carries scraper *names* only —
      never raw URLs or scraped content (#221).
    """
    from database.models import Person  # noqa: PLC0415

    rows = (
        db.query(Person)
        .filter(Person.search_id == search_id)
        .order_by(Person.confidence_score.desc(), Person.id.desc())
        .all()
    )

    items: list[dict[str, Any]] = []
    for person in rows:
        # ``extras["_sources"]`` is written by ``process_person`` /
        # ``merge_existing_person`` (see this module's confidence-evolution
        # rule). The leading underscore is the *key* convention for
        # internal-tracking extras; the *values* are user-facing scraper
        # names (``dodf``, ``jusbrasil``, …) and are safe to surface.
        # Defensive ``str()`` + drop falsy entries so a malformed extras
        # row never leaks ``None`` / ``""`` into the API.
        raw_sources = (person.extras or {}).get("_sources") or []
        sources = [str(s) for s in raw_sources if s]
        items.append(
            {
                "id": person.id,
                "full_name_normalized": person.full_name_normalized,
                "first_name": person.first_name,
                "surname": person.surname,
                "names_aliases": list(person.names_aliases or []),
                "phones": list(person.phones or []),
                "emails": list(person.emails or []),
                "addresses": list(person.addresses or []),
                # Numeric → float at the API boundary so the wire format
                # is plain JSON numbers rather than Decimal-as-string.
                "confidence_score": float(person.confidence_score),
                "sources": sources,
                "created_at": person.created_at,
            }
        )
    return items


def _dedupe_list(items: list[Any]) -> list[Any]:
    """Order-preserving dedup. Same idiom used by :func:`src.etl.dedupe._union`."""
    seen: dict[Any, None] = {}
    for item in items:
        if item not in seen:
            seen[item] = None
    return list(seen.keys())
