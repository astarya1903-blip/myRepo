"""One FAISS index per collection, persisted under INDEX_DIR/<collection>/.

Inner-product over normalized Titan vectors (Lesson 10's rag.py), so the score is cosine
similarity. The embedder is passed in, never imported: tests build indexes with a fake and
never call Bedrock; ingest passes novaops.llm.embed_texts.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import faiss
import numpy as np

Embedder = Callable[[list[str]], list[list[float]]]


class CollectionIndex:
    def __init__(self, collection: str, records: list[dict], index: faiss.Index):
        self.collection = collection
        self.records = records
        self.index = index

    @property
    def audiences(self) -> frozenset[str]:
        return frozenset(r.get("audience", "all") for r in self.records)

    @classmethod
    def build(cls, collection: str, records: list[dict], embed: Embedder) -> "CollectionIndex":
        vectors = np.asarray(embed([r["text"] for r in records]), dtype="float32")
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        return cls(collection, records, index)

    def save(self, root: Path) -> Path:
        d = root / self.collection
        d.mkdir(parents=True, exist_ok=True)
        faiss.write_index(self.index, str(d / "index.faiss"))
        (d / "records.json").write_text(json.dumps(self.records, ensure_ascii=False), encoding="utf-8")
        return d

    @classmethod
    def load(cls, root: Path, collection: str) -> "CollectionIndex":
        d = root / collection
        records = json.loads((d / "records.json").read_text(encoding="utf-8"))
        return cls(collection, records, faiss.read_index(str(d / "index.faiss")))

    def search(self, vector: list[float], k: int) -> list[tuple[dict, float]]:
        q = np.asarray([vector], dtype="float32")
        k = min(k, len(self.records))
        if k == 0:
            return []
        scores, ids = self.index.search(q, k)
        return [
            (self.records[i], round(float(s), 4))
            for s, i in zip(scores[0], ids[0])
            if i >= 0
        ]


def available_collections(root: Path) -> list[str]:
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if (p / "index.faiss").is_file())
