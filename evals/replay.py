"""Replay a golden session (or an EVALUATION-INPUTS item) through the agent, one thread per session.

    python -m evals.replay --session S1 [--answers]
    python -m evals.replay --input M-I-01
    python -m evals.replay --session all

Needs the MCP server running (scripts/run_server.sh) and AWS credentials in .env. The database is
reseeded before each session from this process: both processes open the same SQLite file
(config.DB_PATH), so they must share NOVAOPS_DB_PATH. Each turn prints intent, scope, loadout size,
tools called and the mean of the deterministic checks the golden turn declares. Results land in
evals/results/replay-<id>-<timestamp>.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path

import yaml

from agent.approvals import SqliteApprovalStore
from agent.runtime import AgentRuntime
from evals import checks
from novaops import config, db
from novaops.schemas import CallerContext

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "GOLDEN-DATASETS.json"
INPUTS = ROOT / "EVALUATION-INPUTS.yaml"
RESULTS = ROOT / "evals" / "results"

ROW = "{n:>3} {kind:<10} {intent:<20} {scope:<6} {tools:>5} {score:>6} {sec:>5}  {called}"


def group_of(conn: sqlite3.Connection, employee_id: str, label: str | None = None) -> str:
    """UG_* for a caller: by employee row, or by the label EVALUATION-INPUTS uses ('HR Group')."""
    if label:
        row = conn.execute("SELECT user_group_id FROM user_groups WHERE name = ?", (label,)).fetchone()
        if row:
            return row[0]
    row = conn.execute("SELECT user_group_id FROM employees WHERE employee_id = ?", (employee_id,)).fetchone()
    return row[0] if row else "UG_REGULAR"


def caller_for_session(conn, session: dict) -> CallerContext:
    employee_id = session.get("caller_id")
    if not employee_id:
        m = re.search(r"\b(E\d{3})\b", session["persona"])
        employee_id = m.group(1) if m else "E010"
    return CallerContext(employee_id=employee_id, user_group=session.get("caller_group") or group_of(conn, employee_id))


def load_cases(session_arg: str | None, input_arg: str | None, conn) -> list[dict]:
    """Normalise golden sessions and evaluation inputs to {id, caller, turns:[{n, user, ...}]}."""
    cases = []
    if session_arg:
        g = json.loads(GOLDEN.read_text(encoding="utf-8"))
        for s in g["sessions"]:
            if session_arg == "all" or s["id"].startswith(session_arg):
                cases.append({"id": s["id"], "caller": caller_for_session(conn, s), "turns": s["turns"]})
    if input_arg:
        y = yaml.safe_load(INPUTS.read_text(encoding="utf-8"))
        for wf in y["workflows"]:
            for item in wf.get("inputs", []) + wf.get("sessions", []):
                if item["id"] != input_arg and input_arg != "all":
                    continue
                c = item["caller"]
                caller = CallerContext(employee_id=c["employee_id"], user_group=group_of(conn, c["employee_id"], c.get("group")))
                turns = item.get("turns") or [{"n": 1, "message": item["message"]}]
                cases.append({"id": item["id"], "caller": caller,
                              "turns": [{"n": t["n"], "user": t["message"], "kind": "input"} for t in turns]})
    return cases


async def replay(rt: AgentRuntime, case: dict, show_answers: bool) -> dict:
    thread_id = f"{case['id']}-{uuid.uuid4().hex[:8]}"
    print(f"\n── {case['id']} ── caller {case['caller'].employee_id} ({case['caller'].user_group}) thread {thread_id}")
    print(ROW.format(n="t", kind="kind", intent="intent", scope="scope", tools="tools", score="score", sec="sec", called="called"))
    records = []
    for turn in case["turns"]:
        started = time.perf_counter()
        try:
            result = await rt.run_turn(thread_id, case["caller"], turn["user"])
            record = result.model_dump()
            record["error"] = None
        except Exception as exc:  # keep the run alive; the failure is reported, not hidden
            record = {"answer": "", "intent": "", "scope": "", "loadout": [], "tools_called": [],
                      "degraded": [], "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        record["turn"] = turn["n"]
        record["latency_s"] = round(time.perf_counter() - started, 2)
        record["metrics"] = checks.run_all(turn, record)
        scores = [s for s, _ in record["metrics"].values()]
        record["score"] = round(sum(scores) / len(scores), 3) if scores else None
        records.append(record)
        print(ROW.format(
            n=turn["n"], kind=(turn.get("kind") or "-")[:10], intent=(record["intent"] or "—")[:20],
            scope=record["scope"] or "—", tools=len(record["loadout"]),
            score=f"{record['score']:.2f}" if record["score"] is not None else "—",
            sec=record["latency_s"],
            called=", ".join(c["name"] for c in record["tools_called"]) or (record["error"] or "—"),
        ))
        for name, (score, reason) in record["metrics"].items():
            if score < 1.0:
                print(f"      ! {name}: {reason}")
        if record["degraded"]:
            print(f"      ~ degraded: {'; '.join(record['degraded'])}")
        if show_answers:
            print(f"      > {record['answer']}\n")
    changed = checks.loadout_changed(records)
    summary = {"id": case["id"], "thread_id": thread_id, "caller": case["caller"].model_dump(),
               "loadout_changed": changed, "records": records}
    if changed:
        print(f"    loadout_changed: {changed[1]}")
    return summary


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--session", help="golden session id prefix (S1 … S9) or 'all'")
    parser.add_argument("--input", help="EVALUATION-INPUTS item id (M-I-01, W-S-01 …) or 'all'")
    parser.add_argument("--answers", action="store_true", help="print each answer in full")
    args = parser.parse_args()
    if not (args.session or args.input):
        parser.error("give --session or --input")

    conn = db.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    cases = load_cases(args.session, args.input, conn)
    if not cases:
        print("no matching case")
        return 1

    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    async with AgentRuntime(approvals=SqliteApprovalStore(conn)) as rt:
        for case in cases:
            db.reseed(conn)  # every independent case starts from the shipped world
            summary = await replay(rt, case, args.answers)
            out = RESULTS / f"replay-{case['id']}-{stamp}.json"
            out.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
            print(f"    → {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
