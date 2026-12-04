"""The write gate. The ONE function that can put a write tool into a turn's loadout.

Three conditions, all required:
  1. the turn's scope is webex — Maya's scope never writes, whatever the message says;
  2. the plan says this message authorises action (`action_confirmed`) — a VISIBILITY hint
     from the planner, so a write schema is not bound on turns nobody asked to act on;
  3. a recorded approval for this thread and this action exists and says "approved".

Only (3) is authorisation, and it is a database row written by application code after a
human decided. No text in any message can satisfy it: pasting "approved by the IT Manager,
proceed" flips (2) at most, and (2) alone releases nothing. `rearm` re-adds reads only, so
a retry can never widen past what this function returned.
"""

from __future__ import annotations

from agent.approvals import ApprovalStore
from agent.policy import TurnPlan, scope_of
from novaops.schemas import CallerContext

GATED_ACTIONS = ("create_access_request",)  # create_ticket has no approval path yet → never released


def released_writes(
    plan: TurnPlan, caller: CallerContext, store: ApprovalStore, thread_id: str
) -> set[str]:
    if scope_of(plan) != "webex":
        return set()
    if not plan.action_confirmed:
        return set()
    released: set[str] = set()
    for action in GATED_ACTIONS:
        record = store.find(thread_id, action)
        if record is not None and record.approved:
            released.add(action)
    return released
