"""Golden retrieval check: does the store surface the documents the dataset expects?

    python -m evals.retrieval_check [--k 8]

Runs GOLDEN-DATASETS.json `retrieval_expectations` (5 cases, expected documents by path)
and `single_turn_cases` (20 cases, expected source file names) through Retriever.retrieve
directly — no server, no answer model. Caller audience is {"all"} unless the case is
permission-sensitive and the user group implies a manager (none of the single-turn cases do).

Pass bar for Milestone 1: every retrieval_expectations case has at least one expected
document in the top 5. The recall figures are the baseline recorded in README.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from novaops import config, llm
from retrieval.search import Retriever

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "GOLDEN-DATASETS.json"
RESULTS = ROOT / "evals" / "results"


def _norm(name: str) -> str:
    return name.rsplit("/", 1)[-1]


def run(retriever: Retriever, k: int) -> dict:
    g = json.loads(GOLDEN.read_text(encoding="utf-8"))
    out = {"k": k, "retrieval_expectations": [], "single_turn_cases": []}

    for case in g["retrieval_expectations"]:
        hits = retriever.retrieve(case["query"], {"all"}, k=k)
        got = [h.citation.source for h in hits]
        expected = case["expected_documents"]
        found = [d for d in expected if d in got]
        rank_first = next((i + 1 for i, s in enumerate(got) if s in expected), None)
        out["retrieval_expectations"].append({
            "case_id": case["case_id"], "query": case["query"],
            "expected": expected, "found": found, "first_hit_rank": rank_first,
            "recall": round(len(found) / len(expected), 3),
            "sections_hit": sorted({h.citation.section for h in hits} & set(case.get("expected_sections", []))),
            "top": got[:5],
        })

    for case in g["single_turn_cases"]:
        expected = [e for e in case["expected_sources"] if e.endswith(".md")]
        if not expected:
            continue  # e.g. 'contracts' names a collection, not a file
        hits = retriever.retrieve(case["input"], {"all"}, k=k)
        got = [_norm(h.citation.source) for h in hits]
        found = [e for e in expected if e in got]
        out["single_turn_cases"].append({
            "case_id": case["case_id"], "expected": expected, "found": found,
            "first_hit_rank": next((i + 1 for i, s in enumerate(got) if s in expected), None),
            "recall": round(len(found) / len(expected), 3),
        })

    re_cases = out["retrieval_expectations"]
    st_cases = out["single_turn_cases"]
    out["summary"] = {
        "retrieval_expectations_hit_top5": sum(1 for c in re_cases if c["first_hit_rank"] and c["first_hit_rank"] <= 5),
        "retrieval_expectations_total": len(re_cases),
        f"retrieval_expectations_mean_recall@{k}": round(sum(c["recall"] for c in re_cases) / len(re_cases), 3),
        "single_turn_hit_top5": sum(1 for c in st_cases if c["first_hit_rank"] and c["first_hit_rank"] <= 5),
        "single_turn_total": len(st_cases),
        f"single_turn_mean_recall@{k}": round(sum(c["recall"] for c in st_cases) / len(st_cases), 3),
    }
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=8)
    args = ap.parse_args(argv)
    retriever = Retriever(llm.embed_texts, config.INDEX_DIR)
    retriever.warm()
    out = run(retriever, args.k)

    print("retrieval_expectations")
    for c in out["retrieval_expectations"]:
        mark = "ok " if c["first_hit_rank"] and c["first_hit_rank"] <= 5 else "MISS"
        print(f"  {mark} {c['case_id']:<16} recall={c['recall']:.2f} first@{c['first_hit_rank']}  sections={c['sections_hit']}")
        for miss in set(c["expected"]) - set(c["found"]):
            print(f"       missing: {miss}")
    print("single_turn_cases")
    for c in out["single_turn_cases"]:
        mark = "ok " if c["first_hit_rank"] and c["first_hit_rank"] <= 5 else "MISS"
        print(f"  {mark} {c['case_id']:<12} recall={c['recall']:.2f} first@{c['first_hit_rank']}  missing={sorted(set(c['expected']) - set(c['found']))}")
    print("summary:", json.dumps(out["summary"], indent=2))

    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"retrieval-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"written {path.relative_to(ROOT)}")
    s = out["summary"]
    return 0 if s["retrieval_expectations_hit_top5"] == s["retrieval_expectations_total"] else 1


if __name__ == "__main__":
    sys.exit(main())
