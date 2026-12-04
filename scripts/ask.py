"""Milestone 1's "done when": a question goes over MCP to the tool server, evidence comes
back with citations, and the model answers citing every claim.

    python scripts/ask.py "What is the remote equipment budget?" --caller E010
    python scripts/ask.py --list-tools

This is a verification script, not the agent: it calls one tool and one model completion.
The LangGraph loop (classify → scope → gather → answer) arrives in Milestone 2.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langchain_mcp_adapters.client import MultiServerMCPClient  # noqa: E402

from novaops import config, llm  # noqa: E402

SYSTEM = (
    "You are the NovaOps internal assistant. Answer ONLY from the evidence provided. "
    "Cite every claim inline as [source § section] using the exact source and section "
    "strings given. If the evidence does not answer the question, say so plainly and do "
    "not guess. If two sources disagree, report both and name which is newer. "
    "At most six sentences."
)


async def load_tools():
    client = MultiServerMCPClient(
        {"novaops": {"url": config.MCP_SERVER_URL, "transport": "streamable_http"}}
    )
    return await client.get_tools()


def _parse(result) -> list[dict]:
    """langchain-mcp-adapters returns the tool's JSON as text content; normalise to dicts."""
    if isinstance(result, list):
        out = []
        for item in result:
            if isinstance(item, dict) and "text" in item:
                out.append(json.loads(item["text"]))
            elif isinstance(item, str):
                out.append(json.loads(item))
            else:
                out.append(item)
        return out
    if isinstance(result, str):
        data = json.loads(result)
        return data if isinstance(data, list) else [data]
    return result


async def ask(question: str, caller: str, k: int) -> None:
    tools = {t.name: t for t in await load_tools()}
    hits = _parse(await tools["search_documents"].ainvoke(
        {"query": question, "caller_employee_id": caller}
    ))[:k]
    if not hits:
        print("No evidence the caller may see.")
        return
    evidence = "\n\n".join(
        f"[{h['source']} § {h['section']}] (score {h['score']})\n{h['text']}" if h["section"]
        else f"[{h['source']}] (score {h['score']})\n{h['text']}"
        for h in hits
    )
    answer = llm.converse(
        f"Caller: {caller}\nQuestion: {question}\n\nEvidence:\n{evidence}", system=SYSTEM
    )
    print(f"Q ({caller}): {question}\n")
    print(answer)
    print("\nSources:")
    for h in hits:
        label = f"{h['source']} § {h['section']}" if h["section"] else h["source"]
        print(f"  {h['score']:.3f}  {label}  [{h['audience']}]")


async def list_tools() -> None:
    tools = await load_tools()
    print(f"{len(tools)} tools:")
    for t in sorted(tools, key=lambda t: t.name):
        print(f"  {t.name}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("question", nargs="?")
    ap.add_argument("--caller", default="E010", help="employee id of the person asking")
    ap.add_argument("-k", type=int, default=6)
    ap.add_argument("--list-tools", action="store_true")
    args = ap.parse_args()
    if args.list_tools:
        asyncio.run(list_tools())
    elif args.question:
        asyncio.run(ask(args.question, args.caller, args.k))
    else:
        ap.error("give a question or --list-tools")


if __name__ == "__main__":
    main()
