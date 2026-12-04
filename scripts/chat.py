"""One turn (or a few) through the agent runtime, with the loop's decisions made visible.

    python scripts/chat.py "Can I use my personal laptop for work?" --caller E010
    python scripts/chat.py "What did I just ask?" --caller E010 --thread demo     # same thread, new process
    python scripts/chat.py --show-schemas                                        # what the model sees

Needs the MCP server running and AWS credentials in .env.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.approvals import SqliteApprovalStore  # noqa: E402
from agent.runtime import AgentRuntime  # noqa: E402
from agent.tools import CALLER_ARG  # noqa: E402
from novaops import config  # noqa: E402
from novaops.schemas import CallerContext  # noqa: E402


def group_for(conn: sqlite3.Connection, employee_id: str) -> str:
    row = conn.execute("SELECT user_group_id FROM employees WHERE employee_id = ?", (employee_id,)).fetchone()
    return row[0] if row else "UG_REGULAR"


async def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("message", nargs="?")
    p.add_argument("--caller", default="E010")
    p.add_argument("--group", help="UG_REGULAR | UG_HR | UG_IT (default: the caller's row)")
    p.add_argument("--thread", help="thread id (default: a fresh one)")
    p.add_argument("--show-schemas", action="store_true", help="print the tool schemas the model is bound with")
    args = p.parse_args()

    conn = sqlite3.connect(str(config.DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    caller = CallerContext(employee_id=args.caller, user_group=args.group or group_for(conn, args.caller))

    async with AgentRuntime(approvals=SqliteApprovalStore(conn)) as rt:
        if args.show_schemas:
            for tool in rt.tools:
                props = (tool.args_schema or {}).get("properties", {}) if isinstance(tool.args_schema, dict) else {}
                flag = "  (caller injected)" if CALLER_ARG not in props and tool.name == "search_documents" else ""
                print(f"{tool.name}({', '.join(props)}){flag}")
            if not args.message:
                return 0
        if not args.message:
            p.error("give a message or --show-schemas")
        thread = args.thread or f"chat-{uuid.uuid4().hex[:8]}"
        result = await rt.run_turn(thread, caller, args.message)

    print(f"thread      {thread}")
    print(f"caller      {caller.employee_id} ({caller.user_group})")
    print(f"intent      {result.intent}")
    print(f"scope       {result.scope}")
    print(f"loadout     {', '.join(result.loadout) or '(none)'}")
    print(f"tools called {json.dumps(result.tools_called) if result.tools_called else '(none)'}")
    print(f"status      {result.status}")
    if result.degraded:
        print(f"degraded    {'; '.join(result.degraded)}")
    print(f"\n{result.answer}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
