"""Cross-search person-graph linkage — issue #54.

Two public entry points:

- :func:`build_links_for_search` — runs after ETL load. Walks every
  ``Person`` newly attached to a search, compares against every other
  ``Person`` in sibling searches of the same inquiry, and inserts a
  :class:`PersonLink` row for each match above the configured
  threshold. Audit-logs every new link so a forensic reviewer can
  replay why two records were unified.

- :func:`get_canonical_person` — BFS the link graph from a given
  person, return the minimum id in the connected component (the
  canonical record). The graphs are tiny (a few dozen persons per
  inquiry at most), so plain BFS is fine — union-find or path
  compression isn't worth the complexity here.

Match algorithm (priority order, first match wins for the algorithm
label; all matches still record an edge):

1. **CPF / CNPJ exact** — `extras["cpfs"]` / `extras["cnpjs"]` overlap.
   Score 1.0 — these are unique identifiers.
2. **Email exact** — `emails` overlap, lowercased. Score 1.0.
3. **Phone exact** — `phones` overlap, E.164. Score 1.0.
4. **Surname + first-initial** — uses the post-#55 ``surname`` /
   ``first_name`` columns. Score 0.85 — strong signal but not unique.
5. **Token-set ratio on `name_dedup_key`** ≥ threshold (delegates to
   ``dedupe._match_score``). Score = ratio / 100.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import Person, PersonLink
from src.audit import record_audit
from src.config import get_etl_rules
from src.etl.dedupe import _match_score  # noqa: PLC2701  - intentional reuse of internal scorer

if TYPE_CHECKING:
    from collections.abc import Iterable

logger = structlog.get_logger(__name__)


# Identifier-based algorithms always score 1.0 — no fuzz, just exact
# overlap on a unique field.
_EXACT_SCORE: float = 1.0

# Surname + first-initial match. Strong but not unique (siblings share
# both); the orchestrator's downstream UI can disambiguate manually.
_SURNAME_INITIAL_SCORE: float = 0.85


def build_links_for_search(
    db: Session,
    search_id: int,
) -> list[int]:
    """Compare every person on ``search_id`` against persons on sibling
    searches of the same inquiry; insert :class:`PersonLink` rows for
    every match.

    Returns the list of newly-created link ids. Audit-logs each link
    under ``person.link.create``. Idempotent: re-running on the same
    search doesn't create duplicate edges (the UNIQUE constraint
    catches it; the function swallows the resulting
    :class:`IntegrityError`).
    """
    target_persons = list(db.query(Person).filter(Person.search_id == search_id).all())
    if not target_persons:
        return []

    # The inquiry id is denormalised on every Person via Search; pull
    # it once. If for any reason the search has no inquiry (legacy
    # data), the link-builder degrades to a no-op — there's no scope
    # to walk.
    sample = target_persons[0]
    from database.models import Search  # noqa: PLC0415

    search = db.get(Search, sample.search_id)
    if search is None or search.inquiry_id is None:
        return []
    inquiry_id = search.inquiry_id

    # Sibling persons: every Person in another search of the same
    # inquiry. We exclude the target search itself; intra-search dedup
    # already happened in the ETL pipeline.
    sibling_persons = list(
        db.query(Person)
        .join(Search, Person.search_id == Search.id)
        .filter(Search.inquiry_id == inquiry_id)
        .filter(Person.search_id != search_id)
        .all()
    )
    if not sibling_persons:
        return []

    threshold = get_etl_rules().dedup.name_similarity_threshold

    new_link_ids: list[int] = []
    for target in target_persons:
        for sibling in sibling_persons:
            algorithm, score = _classify_match(target, sibling, threshold=threshold)
            if algorithm is None:
                continue
            link_id = _persist_link(
                db,
                target=target,
                sibling=sibling,
                inquiry_id=inquiry_id,
                algorithm=algorithm,
                score=score,
            )
            if link_id is not None:
                new_link_ids.append(link_id)
    return new_link_ids


def get_canonical_person(db: Session, person_id: int) -> int:
    """BFS the link graph and return the minimum id in the connected
    component containing ``person_id``.

    A person with no links resolves to itself. Returns ``person_id``
    unchanged when the person doesn't exist (the caller's later
    ``db.get`` will raise the proper error).
    """
    visited: set[int] = {person_id}
    frontier: list[int] = [person_id]

    while frontier:
        current = frontier.pop()
        edges = (
            db.query(PersonLink).filter((PersonLink.person_a_id == current) | (PersonLink.person_b_id == current)).all()
        )
        for edge in edges:
            neighbour = edge.person_b_id if edge.person_a_id == current else edge.person_a_id
            if neighbour not in visited:
                visited.add(neighbour)
                frontier.append(neighbour)

    return min(visited)


def _classify_match(
    target: Person,
    sibling: Person,
    *,
    threshold: float,
) -> tuple[str | None, float]:
    """Pick the best (algorithm, score) for a candidate edge.

    Returns ``(None, 0.0)`` when no rule matches — the caller skips
    the edge entirely. Earlier rules take precedence; we never check
    a weaker rule once a stronger one has matched.
    """
    target_extras: dict[str, Any] = target.extras or {}
    sibling_extras: dict[str, Any] = sibling.extras or {}

    if _has_overlap(target_extras.get("cpfs"), sibling_extras.get("cpfs")):
        return "cpf_exact", _EXACT_SCORE
    if _has_overlap(target_extras.get("cnpjs"), sibling_extras.get("cnpjs")):
        return "cnpj_exact", _EXACT_SCORE
    if _has_overlap(target.emails, sibling.emails):
        return "email_exact", _EXACT_SCORE
    if _has_overlap(target.phones, sibling.phones):
        return "phone_exact", _EXACT_SCORE

    # Surname + first-initial — uses the structured columns from #55.
    # Both must be populated; single-name records (surname IS NULL)
    # don't trigger this rule.
    if (
        target.surname
        and sibling.surname
        and target.surname == sibling.surname
        and target.first_name
        and sibling.first_name
        and target.first_name[:1].lower() == sibling.first_name[:1].lower()
    ):
        return "surname_initial", _SURNAME_INITIAL_SCORE

    # Token-set ratio on the dedup key. The threshold is the same one
    # within-batch dedup uses (defaults to 90 in etl_rules.json).
    score = _match_score(target.name_dedup_key or "", sibling.name_dedup_key or "")
    if score >= threshold:
        return "token_set_ratio", round(score / 100, 3)

    return None, 0.0


def _has_overlap(left: Iterable[str] | None, right: Iterable[str] | None) -> bool:
    """Cheap-as-possible set intersection on optional list fields."""
    if not left or not right:
        return False
    return bool(set(left) & set(right))


def _persist_link(
    db: Session,
    *,
    target: Person,
    sibling: Person,
    inquiry_id: int,
    algorithm: str,
    score: float,
) -> int | None:
    """Insert a single :class:`PersonLink` row and audit it.

    Returns the new link id, or ``None`` when the UNIQUE constraint
    rejected the insert (the edge already existed). The caller carries
    on — re-running the link-builder is idempotent.
    """
    person_a_id = min(target.id, sibling.id)
    person_b_id = max(target.id, sibling.id)
    link = PersonLink(
        person_a_id=person_a_id,
        person_b_id=person_b_id,
        inquiry_id=inquiry_id,
        similarity_score=score,
        algorithm=algorithm,
    )
    # Wrap the insert in a savepoint so a UNIQUE-constraint collision
    # only rolls back THIS link, not the surrounding transaction. The
    # link-builder runs as part of an ETL pipeline tx; rolling back the
    # whole tx on a duplicate would also drop earlier links + the
    # caller's other writes.
    try:
        with db.begin_nested():
            db.add(link)
            db.flush()
    except IntegrityError:
        # Edge already exists — the cross-search link-builder is
        # idempotent. The savepoint rolled back automatically; the
        # outer tx survives.
        return None

    record_audit(
        db,
        actor="system:persons",
        action="person.link.create",
        target_table="person_links",
        target_id=link.id,
        ip=None,
        user_agent=None,
        details={
            "person_a_id": person_a_id,
            "person_b_id": person_b_id,
            "inquiry_id": inquiry_id,
            "similarity": score,
            "algorithm": algorithm,
        },
    )
    return link.id
