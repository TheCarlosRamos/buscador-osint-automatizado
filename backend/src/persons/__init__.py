"""Person identity-resolution service (issues #91, #54).

Two modules behind one public surface:

- :mod:`src.persons.service` — within-search identity resolution
  (insert / merge / dedup-key compute).
- :mod:`src.persons.graph` — cross-search graph linkage (#54).
"""

from src.persons.graph import build_links_for_search, get_canonical_person
from src.persons.service import (
    compute_dedup_key,
    get_persons_by_search,
    list_persons_for_search_results,
    merge_existing_person,
    process_person,
)

__all__ = [
    "build_links_for_search",
    "compute_dedup_key",
    "get_canonical_person",
    "get_persons_by_search",
    "list_persons_for_search_results",
    "merge_existing_person",
    "process_person",
]
