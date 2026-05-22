"""SQLAlchemy models for the Buscador OSINT persistence layer.

Models that the application writes to:

- Inquiry: police case wrapper
- Search: one crawler run inside an inquiry
- Evidence: raw media stored in MinIO, the chain-of-custody anchor
- Person: normalized, deduped individuals extracted from scrapes
- AuditLog: LGPD-compliant trail of every ETL stage and auth event
- User: authenticated principal with role (issue #62)
- UserSession: refresh-token-backed session, single-active enforced (issue #62)
- ScraperHealth: per-scraper health snapshot (issue #26)

Tables required by the modelling document but deferred until a consuming epic
needs them (each tracked in its own GitHub issue, see TODO markers below).
"""

from __future__ import annotations

import enum
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.connection import Base


class Role(enum.StrEnum):
    """RBAC roles. The single source of truth for role values across the stack.

    ``StrEnum`` (Python 3.11+) makes every member a real ``str`` instance, so
    existing code paths that compare with raw strings keep working
    (``user.role == "ADMINISTRATOR"`` is still True when ``user.role`` is
    ``Role.ADMINISTRATOR``). Used by:

    - ``User.role`` (this module) — column type ``Enum(Role, native_enum=False)``
      so SQLAlchemy validates writes at the application boundary regardless of
      caller (#101). The DB column stays VARCHAR — no migration needed.
    - ``src.auth.schemas.Role`` — re-exports the enum for the Pydantic layer.
    - ``src.auth.service.create_user`` / ``has_role``,
      ``src.auth.dependencies.require_role`` — accept either ``Role`` members
      or raw strings to keep call-site compatibility.
    """

    INVESTIGATOR = "INVESTIGATOR"
    SUPERVISOR = "SUPERVISOR"
    ADMINISTRATOR = "ADMINISTRATOR"


class UserStatus(enum.StrEnum):
    """Account lifecycle status. Single source of truth across the stack.

    Same shape as :class:`Role` (#101 / #122) but for ``users.status``. Lower-
    case values match the existing data and the historical Pydantic
    ``Literal["active", "inactive", "suspended"]``. Validated at the SQLAlchemy
    boundary via ``Enum(UserStatus, native_enum=False, validate_strings=True)``
    on :class:`User.status`, which makes non-HTTP callers (CLI, Celery, REPL)
    unable to insert a typo'd status that would silently lock a user out
    (#125).
    """

    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Inquiry(Base):
    __tablename__ = "inquiries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")
    minimization_profile: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    responsible_agent_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    inquiry_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    requesting_authority: Mapped[str | None] = mapped_column(String(255), nullable=True)
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    classification: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    searches: Mapped[list[Search]] = relationship("Search", back_populates="inquiry")


class Search(Base):
    __tablename__ = "searches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    inquiry_id: Mapped[int | None] = mapped_column(ForeignKey("inquiries.id"), nullable=True, index=True)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    inquiry: Mapped[Inquiry | None] = relationship("Inquiry", back_populates="searches")
    evidences: Mapped[list[Evidence]] = relationship("Evidence", back_populates="search")
    persons: Mapped[list[Person]] = relationship("Person", back_populates="search")
    criteria: Mapped[list[SearchCriterion]] = relationship("SearchCriterion", back_populates="search")


class Evidence(Base):
    __tablename__ = "evidences"
    __table_args__ = (Index("ix_evidences_tsa_cert_not_after", "tsa_cert_not_after"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    search_id: Mapped[int] = mapped_column(ForeignKey("searches.id"), nullable=False, index=True)
    inquiry_id: Mapped[int | None] = mapped_column(ForeignKey("inquiries.id"), nullable=True, index=True)
    collected_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    tsa_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    # TSA certificate metadata (#68): extracted from the TSR by
    # :func:`src.icp.tsa_cert.extract_tsa_cert_metadata` so the
    # ``monitor_tsa_cert_expiry`` beat job can flag rows whose
    # certificate is about to expire (and the re-stamp job can target
    # them). NULL when the TSR carried no certificates (dev/test mock).
    tsa_cert_serial: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tsa_cert_issuer: Mapped[str | None] = mapped_column(Text, nullable=True)
    tsa_cert_not_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tsa_url_used: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Verdict from :func:`src.evidence.service.verify_evidence` (#69 §4).
    # NULL = never verified; "VALID" | "TAMPERED" | "UNVERIFIED" otherwise.
    verification_status: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    # Amendment chain (#69 §5): when a new document is attached to an
    # existing dossier, a new Evidence row is created pointing at the
    # original via this FK. The original row is never mutated. Re-stamps
    # (#68) reuse the same chain — a re-stamped row points at the
    # original it refreshes.
    parent_evidence_id: Mapped[int | None] = mapped_column(
        ForeignKey("evidences.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # FK to the resolved Person this evidence contributed to (#222).
    # Populated by the ETL load stage which links each new evidence row
    # to the highest-confidence Person produced by the same scrape.
    # ``ON DELETE SET NULL`` (not CASCADE) — chain-of-custody evidence
    # must outlive a deleted person row, mirroring ``parent_evidence_id``
    # above. Indexed for the dossier renderer's "evidence per person"
    # query.
    person_id: Mapped[int | None] = mapped_column(
        ForeignKey("persons.id", ondelete="SET NULL"), nullable=True, index=True
    )
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    search: Mapped[Search] = relationship("Search", back_populates="evidences")
    person: Mapped[Person | None] = relationship("Person", foreign_keys=[person_id])


class Person(Base):
    __tablename__ = "persons"
    __table_args__ = (Index("ix_persons_search_name", "search_id", "full_name_normalized"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    search_id: Mapped[int] = mapped_column(ForeignKey("searches.id"), nullable=False, index=True)
    full_name_normalized: Mapped[str] = mapped_column(String(255), nullable=False)
    name_dedup_key: Mapped[str] = mapped_column(String(255), nullable=False)
    # Structured-name components (#55). Nullable so legacy rows stay
    # valid; the persons service populates them via name_parsing.
    # ``surname`` is indexed because the cross-search link-builder (#54)
    # queries persons-in-inquiry by surname.
    first_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    middle_names: Mapped[str | None] = mapped_column(String(255), nullable=True)
    surname: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    suffix: Mapped[str | None] = mapped_column(String(32), nullable=True)
    names_aliases: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    phones: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    emails: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    addresses: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    extras: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    confidence_score: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    search: Mapped[Search] = relationship("Search", back_populates="persons")


class PersonLink(Base):
    """Edge in the cross-search person graph (#54).

    When two ``Person`` rows from sibling searches in the same inquiry
    refer to the same individual, the link-builder inserts an ordered
    pair here. ``get_canonical_person`` walks the graph to resolve any
    person to its connected component's canonical id (the smallest id
    in the component).

    Pairs are stored ordered (``person_a_id < person_b_id``) so the
    UNIQUE constraint catches both directions of the same edge.
    Append-only — see :func:`migrations.versions.0017_person_links`.
    """

    __tablename__ = "person_links"
    __table_args__ = (UniqueConstraint("person_a_id", "person_b_id", name="uq_person_links_pair"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_a_id: Mapped[int] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), nullable=False, index=True)
    person_b_id: Mapped[int] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), nullable=False, index=True)
    inquiry_id: Mapped[int | None] = mapped_column(ForeignKey("inquiries.id"), nullable=True, index=True)
    similarity_score: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class EvidencePerson(Base):
    """M:N link between Evidence and Person rows (#232).

    The denormalised primary anchor lives on ``Evidence.person_id`` (the
    highest-confidence person from the same scrape, written by the ETL
    load stage in #222). This join table additionally records every
    Person × Evidence pair from the same scrape so a future renderer
    can attribute one evidence item to multiple persons (a corporate
    registry hit naming a company plus several directors, etc.).

    ``ON DELETE CASCADE`` on both FKs: the link is incidental — chain-of-
    custody on the Evidence row itself is what carries forensic weight,
    and a deleted Person should drop dangling links rather than leave
    orphan rows pointing to a missing primary key.

    ``weight`` snapshots the Person's confidence at link time so a later
    renderer can rank evidence per person without re-resolving the
    Person row (whose confidence may have evolved since).
    """

    __tablename__ = "evidence_persons"

    evidence_id: Mapped[int] = mapped_column(ForeignKey("evidences.id", ondelete="CASCADE"), primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.id", ondelete="CASCADE"), primary_key=True)
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0.0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    search_id: Mapped[int | None] = mapped_column(ForeignKey("searches.id"), nullable=True, index=True)
    # Optional chain-of-custody link added by #75 / migration 0009. The FK is
    # ON DELETE SET NULL so the audit row survives when an evidence row is
    # purged — the trigger from #26-B forbids hard-deleting audit rows anyway.
    evidence_id: Mapped[int | None] = mapped_column(ForeignKey("evidences.id"), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False, default="system")
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_table: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Hash chain columns (#183 / PR #183): added by migration 0030 for
    # external verification of audit log integrity. prev_hash is the SHA-256
    # of the previous row (or a sentinel for the chain start). row_hash is
    # SHA-256(prev_hash || canonical_json(row)). Used by the verification
    # endpoint/CLI to detect tampering without trusting the DB trigger.
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    row_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[UserStatus] = mapped_column(
        # Same enforcement model as ``role`` above (#125). DB column stays
        # VARCHAR(32); SQLAlchemy validates writes against the enum at the
        # application boundary, regardless of caller.
        #
        # ``values_callable`` is required because ``UserStatus`` enum values
        # are lowercase ("active") while names are uppercase ("ACTIVE"). By
        # default SAEnum compares persisted strings against names — see #257
        # for the LookupError that pattern produced. With values_callable,
        # SAEnum uses values for both write and read, so ``"active"`` round-
        # trips correctly.
        SAEnum(
            UserStatus,
            native_enum=False,
            length=32,
            create_constraint=False,
            validate_strings=True,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
        default=UserStatus.ACTIVE.value,
        server_default=UserStatus.ACTIVE.value,
    )
    role: Mapped[Role] = mapped_column(
        # Enforced at the SQLAlchemy boundary, not the DB level (#101). The DB
        # column stays VARCHAR(32) so no migration is needed; ``native_enum=False``
        # + ``create_constraint=False`` keeps SQLite test fixtures working too.
        SAEnum(Role, native_enum=False, length=32, create_constraint=False, validate_strings=True),
        nullable=False,
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    sessions: Mapped[list[UserSession]] = relationship("UserSession", back_populates="user")
    team: Mapped[Team | None] = relationship("Team")


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    user: Mapped[User] = relationship("User", back_populates="sessions")


class ScraperHealth(Base):
    __tablename__ = "scraper_health"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scraper_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class TemporaryCollectionResult(Base):
    """Staging area for raw scrape output before ETL promotion.

    Maps to RESULTADO_COLETA_TEMPORARIA in the modelling document. Eligible for
    pruning by #79 once ``expires_at`` is in the past.
    """

    __tablename__ = "temporary_collection_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    search_id: Mapped[int] = mapped_column(ForeignKey("searches.id"), nullable=False, index=True)
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("sources.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    raw_data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class DataExport(Base):
    """LGPD data-export packet metadata. Binary lives in object storage.

    Maps to EXPORTACAO_DADOS in the modelling document. Eligible for pruning by
    #79 once ``generated_at`` is older than the configured retention window.
    """

    __tablename__ = "data_exports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("persons.id"), nullable=True, index=True)
    scope: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)


class SearchCriterion(Base):
    """One structured criterion (cpf | email | phone | name | ...) of a search.

    Maps to CRITERIO_BUSCA in the modelling document. A ``Search`` may carry
    multiple criteria; this table normalises them so consumers can filter by
    type without parsing the legacy ``searches.query`` text column.
    """

    __tablename__ = "search_criteria"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    search_id: Mapped[int] = mapped_column(ForeignKey("searches.id"), nullable=False, index=True)
    criterion_type: Mapped[str] = mapped_column(String(32), nullable=False)
    criterion_value: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    search: Mapped[Search] = relationship("Search", back_populates="criteria")


class CollectionResult(Base):
    """Promoted, durable scrape result. Counterpart of ``TemporaryCollectionResult``.

    Maps to RESULTADO_COLETA in the modelling document. Once a temporary scrape
    passes ETL it is moved here for permanent retention, alongside the
    ``evidences`` table that holds the binary anchor. NOT eligible for pruning
    by #79 — promoted results are part of the chain-of-custody trail.
    """

    __tablename__ = "collection_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    search_id: Mapped[int] = mapped_column(ForeignKey("searches.id"), nullable=False, index=True)
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("sources.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Dossier(Base):
    """Generated PDF dossier metadata. Binary lives in object storage.

    Maps to DOSSIE in the modelling document. A search may produce multiple
    immutable PDF versions; exactly one active/latest version is selected by
    ``is_latest_version``. NOT eligible for pruning by #79 — finalised
    dossiers are part of the chain-of-custody trail.
    """

    __tablename__ = "dossiers"
    __table_args__ = (
        Index("ix_dossiers_search_id", "search_id"),
        Index("ix_dossiers_parent_dossier_id", "parent_dossier_id"),
        Index(
            "uq_dossiers_latest_per_search",
            "search_id",
            unique=True,
            sqlite_where=text("is_latest_version = 1"),
            postgresql_where=text("is_latest_version = true"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    search_id: Mapped[int] = mapped_column(ForeignKey("searches.id"), nullable=False)
    parent_dossier_id: Mapped[int | None] = mapped_column(
        ForeignKey("dossiers.id", ondelete="SET NULL"), nullable=True
    )
    generated_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    is_latest_version: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    revision_metadata: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=dict,
        server_default="{}",
    )
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tsa_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Notification(Base):
    """Outgoing notification dispatched by the system (email | webhook | in_app).

    Maps to NOTIFICACAO in the modelling document. The ``tipo`` column is
    renamed to ``notification_type`` on both Python and DB sides to avoid
    shadowing Python's ``type`` builtin (Ruff A002/A003 risk) — the only
    deviation from the modelling doc.
    """

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    recipient_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    notification_type: Mapped[str] = mapped_column(String(16), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Source(Base):
    """Catalogue entry for a scraping target (search engine, social platform,
    public registry, third-party API). Health telemetry is updated by
    :func:`src.source.service.update_telemetria_fonte` after each scrape attempt.

    Maps to FONTE in the modelling document; ``tipo`` is renamed to ``type``
    everywhere (column + Python attribute) — the renaming convention applied
    to other Portuguese ↔ English mappings (cf. ``Notification.notification_type``).

    The ``total_attempts`` and ``total_successes`` counters are an
    implementation detail not in the modelling doc — they keep the running-mean
    update O(1) and stable, avoiding the divide-by-zero a moving-window
    approach over ``success_rate`` alone could not.
    """

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true(), index=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    health_status: Mapped[str] = mapped_column(String(16), nullable=False, default="UNKNOWN", server_default="UNKNOWN")
    success_rate: Mapped[float | None] = mapped_column(Numeric(5, 4), nullable=True)
    avg_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_successes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Issue #23: literal "3 consecutive failures → BROKEN" trigger. Lives
    # alongside the rate-based threshold so a long-running healthy source
    # (high cumulative success_rate) still trips when its last N calls all
    # fail. Reset to 0 on the next successful scrape.
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Plugin-registry metadata (#197). Workers populate these fields via
    # ``POST /api/internal/sources/{name}`` on boot from the
    # ``@scraper_plugin`` class metadata. The orchestration fan-out
    # filters Source rows in pure SQL using these columns so backend
    # never imports ``workers.shared.registry`` (which would drag the
    # scraper plugin deps into the backend image).
    supports: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    requires_role: Mapped[str] = mapped_column(
        String(32), nullable=False, default="INVESTIGATOR", server_default="INVESTIGATOR"
    )
    needs_browser: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    requires_residential_proxy: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class ScraperHealthHistory(Base):
    """Time-series sample of ``Source`` telemetry for the history dashboard (#189).

    The Beat job :func:`src.queue.tasks.sample_scraper_health` writes one row
    per active+checked source every 5 minutes; the prune sweep
    :func:`src.queue.tasks.prune_scraper_health_history` keeps the table to a
    90-day window. Reads come from ``GET /api/scrapers/health?history=true``
    (paginated, latest-first per source).

    Columns mirror the live telemetry on ``Source`` rather than referencing
    them — a sample is a *value* at a moment in time, not a pointer to the
    current row, so renaming a status code on ``Source`` later must not
    rewrite history. ``ON DELETE CASCADE`` on the FK is intentional: history
    has no value once its source is gone (cf. ``collection_results``
    RESTRICT, where chain-of-custody must outlive a source removal).
    """

    __tablename__ = "scraper_health_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    sampled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    health_status: Mapped[str] = mapped_column(String(16), nullable=False)
    success_rate: Mapped[float | None] = mapped_column(Numeric(5, 4), nullable=True)
    avg_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    source: Mapped[Source] = relationship("Source")

    __table_args__ = (
        Index(
            "ix_scraper_health_history_source_sampled",
            "source_id",
            "sampled_at",
        ),
    )
