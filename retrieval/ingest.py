"""Build the per-collection FAISS indexes from data/novaops/documents.

    python -m retrieval.ingest [--documents DIR] [--out DIR]

Exits non-zero if the corpus is not the one the spec describes (102 documents, 17 of them
`audience: manager`, all in manager_playbook), so a mis-pointed data root fails loudly.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from novaops import config, llm
from retrieval.documents import chunk_documents, load_documents
from retrieval.store import CollectionIndex, Embedder

EXPECTED_DOCS = 102
EXPECTED_MANAGER_DOCS = 17


def build_indexes(documents_dir: Path, out_dir: Path, embed: Embedder) -> list[dict]:
    docs = load_documents(documents_dir)
    chunks = chunk_documents(docs)
    rows = []
    for collection in sorted({d.collection for d in docs}):
        records = [c.record() for c in chunks if c.collection == collection]
        CollectionIndex.build(collection, records, embed).save(out_dir)
        auds = Counter(r["audience"] for r in records)
        rows.append({
            "collection": collection,
            "documents": sum(1 for d in docs if d.collection == collection),
            "chunks": len(records),
            "audiences": dict(auds),
        })
    return rows


def check_corpus(documents_dir: Path) -> list[str]:
    docs = load_documents(documents_dir)
    problems = []
    if len(docs) != EXPECTED_DOCS:
        problems.append(f"expected {EXPECTED_DOCS} documents, found {len(docs)}")
    managers = [d for d in docs if d.audience == "manager"]
    if len(managers) != EXPECTED_MANAGER_DOCS:
        problems.append(f"expected {EXPECTED_MANAGER_DOCS} manager docs, found {len(managers)}")
    stray = {d.collection for d in managers} - {"manager_playbook"}
    if stray:
        problems.append(f"audience: manager outside manager_playbook: {sorted(stray)}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--documents", type=Path, default=config.DOCUMENTS_DIR)
    ap.add_argument("--out", type=Path, default=config.INDEX_DIR)
    args = ap.parse_args(argv)

    problems = check_corpus(args.documents)
    if problems:
        print("corpus check failed:", *problems, sep="\n  ", file=sys.stderr)
        return 2

    rows = build_indexes(args.documents, args.out, llm.embed_texts)
    print(f"{'collection':<18}{'docs':>6}{'chunks':>8}  audiences")
    for r in rows:
        print(f"{r['collection']:<18}{r['documents']:>6}{r['chunks']:>8}  {r['audiences']}")
    print(f"{'total':<18}{sum(r['documents'] for r in rows):>6}{sum(r['chunks'] for r in rows):>8}")
    print(f"indexes written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
