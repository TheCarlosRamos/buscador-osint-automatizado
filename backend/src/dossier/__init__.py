"""Dossier consolidation service — issue #74.

Owns the finalisation step of an investigation: bundles a search's
consolidated evidence into a PDF, hashes the bytes, pushes them to the
WORM bucket, and persists the metadata anchor on the ``dossiers`` table.

The 1:1 search ↔ dossier cardinality is enforced at the schema layer
(``dossiers.search_id`` UNIQUE — issue #108) AND at the service layer
(:func:`create_dossier` raises :class:`DossierAlreadyExistsError` so
callers get a clean error instead of a raw IntegrityError).
"""

from src.dossier.service import (
    DossierAlreadyExistsError,
    DossierError,
    InvalidDossierRevisionError,
    InvalidClassificationError,
    UnknownSearchError,
    create_dossier,
    get_dossier_por_busca,
    get_dossier_por_id,
    preparar_dados_para_relatorio,
)

__all__ = [
    "DossierAlreadyExistsError",
    "DossierError",
    "InvalidDossierRevisionError",
    "InvalidClassificationError",
    "UnknownSearchError",
    "create_dossier",
    "get_dossier_por_busca",
    "get_dossier_por_id",
    "preparar_dados_para_relatorio",
]
