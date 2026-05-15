"""Investigation lifecycle service — Inquiry / Search / SearchCriterion (issue #72).

Public surface kept minimal to discourage importing private helpers. Routers,
Celery tasks, and other services should depend on this module, not on
``database.models`` directly, so the lifecycle invariants (mandatory inquiry
linkage, atomic criteria persistence, eager-loaded relationships) are
enforced at the application boundary.
"""

from src.investigation.service import (
    _INQUIRY_STATUSES,
    InvalidCriterionError,
    InvestigacaoError,
    UnknownInquiryError,
    create_busca,
    create_inquerito,
    get_busca_por_id,
    get_buscas_por_usuario,
    get_inquerito_por_id,
    list_inqueritos,
    list_inqueritos_por_agente,
    update_inquerito_status,
)

__all__ = [
    "_INQUIRY_STATUSES",
    "InvalidCriterionError",
    "InvestigacaoError",
    "UnknownInquiryError",
    "create_busca",
    "create_inquerito",
    "get_busca_por_id",
    "get_buscas_por_usuario",
    "get_inquerito_por_id",
    "list_inqueritos",
    "list_inqueritos_por_agente",
    "update_inquerito_status",
]
