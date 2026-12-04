"""Permission-filtered semantic search over the per-collection indexes."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from novaops import config
from novaops.schemas import EvidenceChunk, EvidenceCitation
from retrieval import filters
from retrieval.store import CollectionIndex, Embedder, available_collections


class Retriever:
    def __init__(self, embed: Embedder, index_dir: Path | None = None):
        self.embed = embed
        self.index_dir = index_dir or config.INDEX_DIR
        self._indexes: dict[str, CollectionIndex] = {}

    # -- loading -------------------------------------------------------------------------
    def collections(self) -> list[str]:
        return available_collections(self.index_dir)

    def index(self, collection: str) -> CollectionIndex:
        if collection not in self._indexes:
            self._indexes[collection] = CollectionIndex.load(self.index_dir, collection)
        return self._indexes[collection]

    def warm(self) -> dict[str, int]:
        names = self.collections()
        if not names:
            raise FileNotFoundError(
                f"No indexes under {self.index_dir}. Run: python -m retrieval.ingest"
            )
        return {name: len(self.index(name).records) for name in names}

    def collection_audiences(self) -> dict[str, frozenset[str]]:
        return {name: self.index(name).audiences for name in self.collections()}

    # -- the one search entry point --------------------------------------------------------
    def retrieve(
        self,
        query: str,
        caller_audiences: Iterable[str],
        k: int = 6,
        collections: Iterable[str] | None = None,
    ) -> list[EvidenceChunk]:
        """Search only the collections this caller may see; `collections` narrows, never widens."""
        allowed = set(filters.allowed_collections(caller_audiences, self.collection_audiences()))
        targets = allowed if collections is None else allowed & set(collections)
        if not targets:
            return []
        vector = self.embed([query])[0]
        hits: list[tuple[dict, float]] = []
        for name in sorted(targets):
            hits.extend(self.index(name).search(vector, k))
        hits.sort(key=lambda h: h[1], reverse=True)
        return [
            EvidenceChunk(
                citation=EvidenceCitation(
                    source=rec["source"],
                    collection=rec["collection"],
                    section=rec.get("section", ""),
                    audience=rec.get("audience", "all"),
                ),
                text=rec["text"],
                score=score,
            )
            for rec, score in hits[:k]
        ]
