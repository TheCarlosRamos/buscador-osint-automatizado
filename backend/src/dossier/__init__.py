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
    InvalidClassificationError,
    InvalidDossierRevisionStateError,
    InvalidRevisionTargetsError,
    UnknownSearchError,
    UnknownDossierError,
    attach_generated_pdf_to_dossier,
    create_dossier,
    get_dossier_por_busca,
    get_dossier_por_id,
    get_revision_filters,
    preparar_dados_para_relatorio,
    request_dossier_revision,
)

__all__ = [
    "DossierAlreadyExistsError",
    "DossierError",
    "InvalidClassificationError",
    "InvalidDossierRevisionStateError",
    "InvalidRevisionTargetsError",
    "UnknownSearchError",
    "UnknownDossierError",
    "attach_generated_pdf_to_dossier",
    "create_dossier",
    "get_dossier_por_busca",
    "get_dossier_por_id",
    "get_revision_filters",
    "preparar_dados_para_relatorio",
    "request_dossier_revision",
]
