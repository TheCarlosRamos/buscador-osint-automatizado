"""Unit tests for :mod:`src.investigation.service` (issue #72)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import AuditLog, Search, SearchCriterion, User
from src.investigation.service import (
    InvalidCriterionError,
    InvestigacaoError,
    UnknownInquiryError,
    create_busca,
    create_inquerito,
    get_busca_por_id,
    get_buscas_por_usuario,
    get_inquerito_por_id,
    list_inqueritos_por_agente,
    update_inquerito_status,
)


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=True, future=True)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _make_user(db: Session, *, name: str = "Agent Smith", email: str = "smith@example.com") -> User:
    user = User(
        name=name,
        email=email,
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    db.add(user)
    db.flush()
    return user


@pytest.mark.unit
class TestCreateInquerito:
    def test_persists_with_whitelisted_keys_only(self, db: Session):
        agent = _make_user(db, email="agent@example.com")
        inquiry = create_inquerito(
            db,
            {
                "code": "INQ-001",
                "responsible_agent_id": agent.id,
                # Junk keys must be silently dropped, not raise.
                "id": 9999,
                "created_at": "2099-01-01",
            },
        )
        assert inquiry.id is not None
        assert inquiry.id != 9999
        assert inquiry.code == "INQ-001"
        assert inquiry.responsible_agent_id == agent.id
        assert inquiry.status == "open"

    def test_writes_audit_row(self, db: Session):
        create_inquerito(db, {"code": "INQ-002"})
        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "inquiry.create")).scalars())
        assert len(rows) == 1
        assert rows[0].entity_type == "inquiries"
        assert rows[0].payload["code"] == "INQ-002"

    def test_rejects_missing_code(self, db: Session):
        with pytest.raises(InvestigacaoError, match="code"):
            create_inquerito(db, {})


@pytest.mark.unit
class TestCreateBusca:
    def test_creates_search_and_criteria_atomically(self, db: Session):
        user = _make_user(db)
        inquiry = create_inquerito(db, {"code": "INQ-100"})

        search = create_busca(
            db,
            id_usuario=user.id,
            id_inquerito=inquiry.id,
            criterios=[
                {"criterion_type": "cpf", "criterion_value": "12345678900"},
                {"criterion_type": "email", "criterion_value": "alvo@example.com"},
            ],
        )

        assert search.id is not None
        assert search.inquiry_id == inquiry.id
        assert search.created_by == user.id

        criteria = list(db.execute(select(SearchCriterion).where(SearchCriterion.search_id == search.id)).scalars())
        assert len(criteria) == 2
        assert {c.criterion_type for c in criteria} == {"cpf", "email"}

    def test_invalid_criterion_rolls_back_and_raises(self, db: Session):
        user = _make_user(db, email="rollback@example.com")
        inquiry = create_inquerito(db, {"code": "INQ-101"})

        with pytest.raises(InvalidCriterionError):
            create_busca(
                db,
                id_usuario=user.id,
                id_inquerito=inquiry.id,
                criterios=[
                    {"criterion_type": "cpf", "criterion_value": "12345678900"},
                    {"criterion_type": "email"},  # missing criterion_value
                ],
            )

        # The caller's transaction would normally roll back here. We simulate
        # that by rolling back ourselves and verifying nothing partial leaked.
        db.rollback()
        assert db.execute(select(Search)).first() is None
        assert db.execute(select(SearchCriterion)).first() is None

    def test_unknown_inquiry_raises(self, db: Session):
        user = _make_user(db, email="ghost@example.com")
        with pytest.raises(UnknownInquiryError):
            create_busca(db, id_usuario=user.id, id_inquerito=9999, criterios=[])

    def test_audit_row_links_user(self, db: Session):
        user = _make_user(db, email="audited@example.com")
        inquiry = create_inquerito(db, {"code": "INQ-102"})
        create_busca(
            db,
            id_usuario=user.id,
            id_inquerito=inquiry.id,
            criterios=[{"criterion_type": "phone", "criterion_value": "+5561999999999"}],
        )
        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "search.create")).scalars())
        assert len(rows) == 1
        assert rows[0].actor == f"user:{user.id}"
        assert rows[0].payload["inquiry_id"] == inquiry.id
        assert rows[0].payload["criteria_count"] == 1


@pytest.mark.unit
class TestGetInqueritoPorId:
    def test_eager_loads_searches(self, db: Session):
        user = _make_user(db, email="eager@example.com")
        inquiry = create_inquerito(db, {"code": "INQ-200"})
        create_busca(
            db,
            id_usuario=user.id,
            id_inquerito=inquiry.id,
            criterios=[{"criterion_type": "cpf", "criterion_value": "1"}],
        )
        db.flush()

        # Pin that the relationship resolves without firing a follow-up SELECT
        # against ``searches``. We attach a counter to the engine and assert
        # the lazy load never triggers another query for this attribute.
        query_count = 0

        @event.listens_for(db.bind, "before_cursor_execute")
        def _count(*_args, **_kwargs):
            nonlocal query_count
            query_count += 1

        loaded = get_inquerito_por_id(db, inquiry.id)
        assert loaded is not None
        # Materialise the relationship; if not eager-loaded, this fires a SELECT.
        baseline = query_count
        assert len(loaded.searches) == 1
        assert query_count == baseline, "selectinload should have prefetched searches"

    def test_returns_none_for_unknown(self, db: Session):
        assert get_inquerito_por_id(db, 9999) is None


@pytest.mark.unit
class TestGetBuscaPorId:
    def test_eager_loads_criteria(self, db: Session):
        user = _make_user(db, email="busca@example.com")
        inquiry = create_inquerito(db, {"code": "INQ-300"})
        search = create_busca(
            db,
            id_usuario=user.id,
            id_inquerito=inquiry.id,
            criterios=[
                {"criterion_type": "cpf", "criterion_value": "1"},
                {"criterion_type": "email", "criterion_value": "x@y.z"},
            ],
        )
        db.flush()

        loaded = get_busca_por_id(db, search.id)
        assert loaded is not None
        assert len(loaded.criteria) == 2

    def test_returns_none_for_unknown(self, db: Session):
        assert get_busca_por_id(db, 9999) is None


@pytest.mark.unit
class TestGetBuscasPorUsuario:
    def test_filters_by_creator(self, db: Session):
        user_a = _make_user(db, email="a@example.com")
        user_b = _make_user(db, email="b@example.com")
        inquiry = create_inquerito(db, {"code": "INQ-400"})

        for _ in range(3):
            create_busca(db, id_usuario=user_a.id, id_inquerito=inquiry.id, criterios=[])
        create_busca(db, id_usuario=user_b.id, id_inquerito=inquiry.id, criterios=[])

        a_searches = get_buscas_por_usuario(db, user_a.id)
        b_searches = get_buscas_por_usuario(db, user_b.id)
        assert len(a_searches) == 3
        assert len(b_searches) == 1
        assert {s.created_by for s in a_searches} == {user_a.id}


@pytest.mark.unit
class TestListInqueritosPorAgente:
    def test_filters_by_responsible_agent(self, db: Session):
        agent = _make_user(db, email="resp@example.com")
        other = _make_user(db, email="other@example.com")

        create_inquerito(db, {"code": "INQ-500", "responsible_agent_id": agent.id})
        create_inquerito(db, {"code": "INQ-501", "responsible_agent_id": agent.id})
        create_inquerito(db, {"code": "INQ-502", "responsible_agent_id": other.id})
        create_inquerito(db, {"code": "INQ-503"})  # unassigned

        for_agent = list_inqueritos_por_agente(db, agent.id)
        assert len(for_agent) == 2
        assert {i.code for i in for_agent} == {"INQ-500", "INQ-501"}


@pytest.mark.unit
class TestUpdateInqueritoStatus:
    def test_transitions_to_allow_listed_status(self, db: Session):
        inquiry = create_inquerito(db, {"code": "INQ-600"})
        updated = update_inquerito_status(db, inquiry.id, "closed")
        assert updated.status == "closed"

        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "inquiry.update_status")).scalars())
        assert len(rows) == 1
        assert rows[0].payload["from"] == "open"
        assert rows[0].payload["to"] == "closed"

    def test_rejects_unknown_status(self, db: Session):
        inquiry = create_inquerito(db, {"code": "INQ-601"})
        with pytest.raises(InvestigacaoError):
            update_inquerito_status(db, inquiry.id, "frozen")

    def test_unknown_inquiry_raises(self, db: Session):
        with pytest.raises(UnknownInquiryError):
            update_inquerito_status(db, 9999, "closed")
