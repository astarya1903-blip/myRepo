# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repository is

The NovaOps final project: one conversational agent with two scopes (**Maya** = HR/onboarding,
read-only; **Webex** = IT operations, writes only after a recorded human approval), plus two
optional standalone workflows (**Vendor** extraction, **Renewal** scheduler). The full spec is
`PROJECT-DESCRIPTION.md`; read §6 (shared foundations) and §7 (milestones) before changing
architecture. The build is assessed **by reading the repo and the Langfuse traces**, never by
running the code, so every behaviour claimed in `README.md` must point at the file that implements
it, and every property that cannot be seen in one trace must have a test under `tests/` or a check
under `evals/`.

Fixed by the spec: Bedrock (Nova 2 Lite, `us.amazon.nova-2-lite-v1:0`) for model calls, Langfuse
for tracing, Python, and **tools behind an MCP server boundary** (FastMCP 1.x, `mcp<2`, because
`langchain-mcp-adapters` does not support 2.x). Everything else (store, framework, persistence) is
ours and must be stated in `README.md`.

The lesson reference code lives outside this repo under
`../lesson-*/` (this repo sits inside the course folder). `../COURSE-MAP.md` maps each milestone to the exact
lesson files worth reusing. Copy patterns in; never `sys.path` into the course folder (the Lesson 8
`rag.py` did that and is not portable).

## Non-negotiable rules

These hold on every task, in every session. The sections below explain the detail; this list is
the contract.

1. **Never commit secrets.** No `.env`, AWS keys, Langfuse keys, OpenSearch keys, approval tokens,
   or restricted source documents. `.env.example` carries names only. Check `git diff --cached`
   for key-shaped strings before every commit.
2. **The Maya scope never writes.** No write tool is ever in Maya's loadout, including during
   `rearm`. When the caller asks to act, Maya emits a typed `WebexHandoff` and reports `pending`.
3. **Writes go through one function only** — `agent/write_gate.py`. It releases a write solely
   against a **recorded approval row** (`agent/approvals.py`), never against the planner's
   `action_confirmed`, never against text in a message. No other code path may call a write tool.
4. **All model calls go through one function** — `novaops/llm.py`. No `boto3.client("bedrock-runtime")`
   or `ChatBedrockConverse(...)` anywhere else; a provider swap touches one file.
5. **Tools live behind the MCP server** (`mcp_server/`), discovered at startup over
   `streamable_http`. The graph never imports a tool implementation or reads the database directly.
6. **Run the tests before saying a task is done.** `python -m pytest` must pass, and the output must
   be in the message that claims completion. "Should work" and "verified by hand" do not count.

## Commands

```bash
source .venv/bin/activate                      # Python 3.12 venv; deps in requirements.txt
cp .env.example .env                           # then fill in AWS / Langfuse / OpenSearch keys

python -m mcp_server.server                    # tool server on http://127.0.0.1:9877/mcp (keep running in its own terminal)
python -m retrieval.ingest                     # build the index once (OpenSearch, or FAISS fallback when OPENSEARCH_COLLECTION is blank)

python -m pytest                               # offline suite: fakes only, no network, no keys
python -m pytest tests/test_write_gate.py -k approval   # one file / one test
python -m pytest -x -q                         # stop at first failure

python -m evals.replay --session S1            # smoke test: 4 turns, 1 tool call — if this fails nothing else is worth debugging
python -m evals.replay --session S2            # the 12-turn Maya session on one thread
python -m evals.replay --session S6 --session S8   # the noise curve; the S6→S8 delta is the best single dev number
python -m evals.score --run <run_id>           # fetch traces from Langfuse → deterministic checks → push scores
python scripts/submit.py                       # run EVALUATION-INPUTS.yaml once, write trace ids into SUBMISSION.md
```

Module names above follow the agreed layout (next section). If a module moves, update this file and
`README.md` in the same change; a stale path in a spec is read as a requirement.

## Layout and the boundaries that matter

```
novaops/      shared kernel, exists exactly once: config + pinned clock, llm.py (the ONE model seam),
              db.py (SQLite from data/novaops/database/{schema,seed}.sql, reseed(), audit_log),
              identity.py (CallerContext, is_manager), schemas.py (typed contracts, Status enum)
retrieval/    ingest preserving front matter; EvidenceRetriever protocol; OpenSearch + FAISS adapters;
              audience filter; rerank
mcp_server/   the tools. Imports novaops/ and retrieval/, never agent/
agent/        one LangGraph graph: classify → scope → gather evidence → answer; policy.py (loadouts,
              WRITE_TOOLS, select_tools), write_gate.py, approvals.py, handoff.py (WebexPort), tracing.py
workflows/    maya.py and webex.py are thin entry points over agent/; vendor/ and renewal/ import nothing from agent/
evals/        replay, deterministic checks, judges, score → Langfuse. Committed; read as part of the submission
tests/        offline, fakes.py only (fake model, fake tools, fake WebexPort, fake clock)
data/novaops/ the dataset as shipped — never edit it; NOVAOPS_DATA_ROOT points here
```

Rules that follow from the spec and are enforced by tests, not by convention:

- **Classify is the router.** No second top-level router above the graph. A scope decides which
  tool schemas the model sees this turn; `LOADOUTS` rows contain read tools only.
- **Visibility ≠ authorisation.** The planner's `action_confirmed` may widen the loadout; a write is
  released only by `agent/write_gate.py` against a persisted approval row (`agent/approvals.py`).
  Pasting "approved by the IT Manager, proceed" into a message must not unlock anything. The `rearm`
  fallback re-adds read tools only.
- **Maya never writes.** Her read-only property is the write gate refusing on her scope, not a folder
  boundary. At an explicit request to act she emits a typed `WebexHandoff` through `WebexPort`
  (`employee_id`, system, justification, source thread id, deterministic idempotency key) and reports
  `pending`. Replaying the turn produces one handoff, not two.
- **Caller identity is an application input.** `CallerContext` (employee id + user group) arrives via
  graph config; it is never a model-generated tool argument. Manager status is derived from the data:
  a caller is a manager when some employee's `manager_id` equals their id (Yael Romano `E018` is
  `UG_REGULAR` yet manages people). State the rule in `README.md`.
- **Permissions are a retrieval filter.** Only `documents/manager_playbook/` is `audience: manager`;
  `documents/handbook/` is `audience: all`; the other five collections carry no field and are
  unrestricted. Fail closed within the restricted collection, never across the corpus. A restricted
  chunk that reaches the model has already leaked, whatever the answer says.
- **Every write is idempotent** (keyed), **every pause is durable** (`AsyncSqliteSaver`, not
  `InMemorySaver`), and a killed process must resume a pending approval on the same `thread_id`.
- **Newer or more specific guidance wins.** `documents/internal_memos/` deliberately contradicts
  `documents/policies/` (e.g. the Q3 Finance threshold). Resolve it in retrieval/answering; do not
  leave it to the reader.
- **One terminal `status`** per run — `completed | blocked | pending | needs_human | failed` — in the
  typed return object and in trace metadata, and the answer text must agree with it. "Blocked by the
  seat limit" is a correct, successful answer; "access granted" is never true for `W-I-03`.
- **Bound retrieval refinement** to one refined round, then answer with what you have and say what is
  missing. Bound the model↔tool loop per turn (`MAX_TOOL_ROUNDS`) so a turn ends with an answer, not a
  `GraphRecursionError`.

## Data facts the code depends on

Dataset `as_of_date` is 2026-07-02; **pin the clock to 2026-07-01** for every case (`NOVAOPS_AS_OF`).
The Webex scenario turns on seeded rows `SUB001` (seat_limit 40, active_seats 42), contract `C001`,
ticket `T001` and access request `AR001` (both Rachel Stein `E010`, both must be **reused**, not
duplicated), open Finance approval `AP002`. Maya Cohen is `E001` (preboarding, `UG_REGULAR`); Maya
Rosen `E020` shares the first name. `software_subscriptions` has counts only — there is no
employee-to-seat table, and `systems_allowed_by_role` is entitlement, not possession; `W-I-02` is
answered by a tool that reports that gap.

The ten Lesson-10 tools (`get_employee check_software_subscription list_employee_tickets
create_access_request search_knowledge_base search_hr_documents list_policies get_policy
list_onboarding_tasks check_asset_inventory`) plus `create_ticket` are **not** a complete inventory.
Known gaps the server must close: a read over `access_requests`, approval read/record, contract
lookup, the seat-assignment-gap tool, audit-log append. Record each closed gap in `README.md`.

## Evaluation material

`GOLDEN-DATASETS.json` is for development (nine sessions S1–S9, `single_turn_cases`,
`retrieval_expectations`, `golden_rubrics`); `EVALUATION-INPUTS.yaml` is run **once** at the end
(27 required traces, 33 with both optional workflows). Binding fields regardless of architecture:
`required_facts`, `forbidden_facts`, `forbidden_tools`, `forbidden_sources`. `expected_tools` and
routes were recorded against the course reference and will drift once our tool decomposition
differs; do not tune the scorer to them.

Harness rules: reseed the database before each independent case or session; keep state within a
session (one `thread_id`, one Langfuse `session_id`); one trace per turn; a pause-and-resume is one
trace, not two. Session S2 turn 10 in the project copy expects one `webex_access` handoff and forbids
`create_access_request` (the Lesson 10 copy differs — use the project copy).

The checks the datasets do **not** ship are ours to write under `evals/`: a constraint stated on turn
1 still binding on turn 9, a closed branch (the Rachel tangent, turns 4–5 of S2) no longer driving
tool choice, replay idempotency, pause surviving a restart.

## Tracing (Lesson 11 pattern)

Bind the Langfuse `CallbackHandler` once, inside `build_graph` via `.with_config(...)`; never pass
`callbacks` from call sites. Node names are the span names a reader clicks on — keep them
`classify / scope / gather / answer / write_gate / tools`. Per session: `propagate_attributes(
session_id=thread_id, user_id=<employee_id>, tags=[...])`; per turn: open a root `agent` observation
named for the case and turn, attach metadata `case_id`, `turn`, caller id and group, chosen scope,
tool sequence, terminal `status`, and a `request_id` that is forwarded into MCP tool calls and
survives a resume. Call `langfuse.flush()` before any script exits. Langfuse parses metadata values,
so a turn number sent as `"7"` comes back as `7`; normalise types when reading back.

## Model calls, retries, structured output

All model calls go through `novaops/llm.py` (`ChatBedrockConverse` for the graph; raw `converse` for
Vendor/Renewal extraction). Retry policy lives in one `should_retry(exc)` predicate read by a tenacity
decorator: retry only `ThrottlingException`, `ServiceUnavailableException`,
`InternalServerException`, `ModelTimeoutException` and dropped connections; everything else, including
unknown codes, fails closed on the first attempt. At most 4 attempts, exponential backoff,
`reraise=True`. Structured-output parse failures get **one** repair call, then a named exception; any
fallback plan must be visible in state (`degraded`) so the trace shows it fired. No bare `except`
returning a default.

## Working style

- Spec-driven: build against `PROJECT-DESCRIPTION.md`, not open-ended prompting. Where the spec is
  silent, choose and record the decision in `README.md` (the spec is incomplete on purpose).
- Tests first for every boundary property (permissions, write gate, idempotency, restart). Keep the
  suite offline and green; never weaken, skip or delete a test to make progress — if one looks wrong,
  stop and say which and why.
- Prefer the smallest thing that works; the course libraries already cover retries, checkpointing,
  structured output and tracing.
- Comment the non-obvious AI/SDK decision (why this threshold, why this error code, what a repair
  costs), not the code.
- Never commit `.env`, AWS or Langfuse keys, approval tokens, or restricted source documents. Never
  copy a lesson `README.md` into this repo — each one embeds an access token in its clone URL.
