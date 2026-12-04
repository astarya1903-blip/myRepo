"""The permission boundary, as a choice of which indexes to open.

Spec §12: fail closed within the restricted collection, never across the corpus. A
collection is searchable when every audience it carries is one the caller holds; a
collection with no front matter carries `all`, which every caller holds.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping


def allowed_collections(
    caller_audiences: Iterable[str],
    collection_audiences: Mapping[str, Iterable[str]],
) -> list[str]:
    held = set(caller_audiences) | {"all"}
    return sorted(
        name for name, auds in collection_audiences.items() if set(auds) <= held
    )
