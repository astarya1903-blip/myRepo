# NovaOps Brain

NovaOps' operational company brain: one conversational agent with two scopes — **Maya**
(HR and onboarding, read-only) and **Webex** (IT operations, writes only after a recorded
approval) — over a permission-sensitive document corpus and an operational database. The
assessment reads this repository and the Langfuse traces; nothing is executed by the grader,
so every behaviour claimed below names the file that implements it.

Spec: `PROJECT-DESCRIPTION.md`. Working conventions: `CLAUDE.md`. Submission form: `SUBMISSION.md`.

## Stack

| Concern | Choice | Where |
| --- | --- | --- |
| Model calls | AWS Bedrock, Nova 2 Lite (`us.amazon.nova-2-lite-v1:0`), one seam | `novaops/llm.py` |
| Embeddings | Bedrock Titan Text v2, 1024-d, normalized | `novaops/llm.py::embed_texts` |
| Retrieval store | FAISS, **one index per document collection**, persisted under `var/index/` | `retrieval/store.py` |
| Database | SQLite file (`var/novaops.sqlite`) built from the dataset's `schema.sql` + `seed.sql` | `novaops/db.py` |
| Tool boundary | MCP, FastMCP 1.x (`mcp<2`), streamable-http on `127.0.0.1:9877` | `mcp_server/` |
| Agent framework | LangGraph (Milestone 2) | `agent/` |
| Tracing | Langfuse (Milestone 5) | `agent/tracing.py` |
| Clock | pinned to `2026-07-01` (`NOVAOPS_AS_OF`) | `novaops/config.py::today` |

## Decisions the spec left to us

- **Permission filter = which indexes open.** Each collection has its own FAISS index; a
  caller's audiences decide which indexes are searched at all (`retrieval/filters.py`,
  `retrieval/search.py`). `documents/manager_playbook/` is the only `audience: manager`
  collection; `handbook/` is `audience: all`; the other five carry no front matter and are
  unrestricted. Fail-closed applies within the restricted collection only, never across the corpus.
- **Manager rule.** A caller is a manager when some employee's `manager_id` equals their id
  (`novaops/identity.py`). `user_group` is never consulted: Yael Romano `E018` is `UG_REGULAR`
  and manages three people. Unknown callers get `{all}`.
- **Caller identity is an application input.** `search_documents` takes `caller_employee_id`
  as an argument that the application supplies (Milestone 2 hides it from the model's tool
  schema); the server resolves it to audiences from the data.
- **Chunk = `##` section.** The golden retrieval expectations name sections, so a chunk is one
  section with the document title and heading prepended; sections over 300 words are windowed
  250/50 (Lesson 7 default); a document with no `##` is one chunk. Citation =
  `documents/<collection>/<file>.md § <section>` (`retrieval/documents.py`).
- **Inherited tool names kept verbatim** (the Lesson 10 ten + Lesson 8 `create_ticket`) so the
  golden datasets' `expected_tools` keep their meaning.
- **File-backed SQLite, `reseed()` per case.** `schema.sql` begins with `DROP TABLE`, so schema +
  seed is a clean reset (`novaops/db.py::reseed`). The server seeds only when empty
  (`ensure_seeded`), so writes survive a restart — Milestone 4 depends on that.
- **Timestamps we write** use the pinned date with the real UTC time of day (`config.now_iso`).

## Tool inventory

The spec says the inherited inventory is incomplete. What the server exposes, and why:

| Tool | Origin | Reads/Writes |
| --- | --- | --- |
| `list_policies`, `get_policy` | Lesson 10 | policy files |
| `search_knowledge_base` (it_kb), `search_hr_documents` (employment + internal_memos) | Lesson 10 | FAISS, unrestricted collections |
| `get_employee`, `check_software_subscription`, `list_onboarding_tasks`, `check_asset_inventory`, `list_employee_tickets` | Lesson 10 | SQLite |
| `create_access_request` | Lesson 10 | **write** |
| `create_ticket` | Lesson 8 homework | **write** |
| `search_documents(query, caller_employee_id, collections)` | **gap closed** | all collections the caller may see, audience-filtered before search |
| `list_access_requests(employee_id, status)` | **gap closed** | lets a workflow reuse `AR001` instead of filing a duplicate |
| `get_contract(query)` | **gap closed** | contract terms + `document_path` to the clause in the corpus |
| `check_seat_assignment(employee_id, software)` | **gap closed** | reports that seat assignment is *not recorded* (no employee-to-seat table) plus what is: subscription counts, role entitlement, requests, tasks, tickets |

Deferred to Milestone 4, where the write gate exists: approval read/record tools,
`audit_log` append on writes, idempotency keys on both write tools.

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # fill AWS + Langfuse keys

.venv/bin/python -m pytest                       # offline: no network, no .env needed
scripts/ingest.sh                                # build var/index (≈3.5 min, one Titan call per chunk)
scripts/run_server.sh                            # MCP server, keep running
.venv/bin/python scripts/ask.py --list-tools
.venv/bin/python scripts/ask.py "What is the remote equipment budget?" --caller E010
.venv/bin/python -m evals.retrieval_check        # golden retrieval expectations
```

## Milestone 1 — Foundation: evidence

Verified 2026-12-04.

| Claim | Evidence |
| --- | --- |
| Corpus ingested with `audience` preserved | `retrieval/ingest.py` output: 102 docs, 705 chunks; `manager_playbook` 205 chunks all `manager`, every other collection `all`. Test: `tests/test_documents.py` |
| Permission boundary enforced at retrieval | `tests/test_permission_filter.py`, `tests/test_server_inventory.py::test_search_documents_filters_by_caller`. Live: "How should I run 1:1s?" as `E001` cites only handbook and says evidence is missing; as `E018` cites `manager_playbook/1-1s.md § Purpose/Cadence/Agenda` |
| Database loaded and reseedable | `tests/test_db.py::test_reseed_is_idempotent`, `test_ensure_seeded_does_not_wipe_writes` |
| 15 tools behind the MCP boundary | `tests/test_server_inventory.py`; `scripts/ask.py --list-tools` over streamable-http |
| One model-call seam | `tests/test_single_seam.py` greps the repo for any other Bedrock client |
| **Done when**: a policy question returns a cited answer from the right document | `scripts/ask.py "What is the remote equipment budget?" --caller E010` → answer cites `internal_memos/remote_equipment_budget_update.md` and `handbook/benefits-and-perks.md § Work Support and Perks`; `policies/equipment_policy.md § Standard issue` in sources |
| Gap tools answer their cases | `tests/test_server_inventory.py::test_gap_tools_over_mcp`: `AR001` reused, `C001` with document path, `E003`/Webex → `seat_assignment_recorded: false`, `entitled_by_role: false` |

### Retrieval baseline (`evals/retrieval_check.py`, k=8, no rerank)

| Set | Cases | ≥1 expected doc in top 5 | Mean recall@8 |
| --- | --- | --- | --- |
| `retrieval_expectations` | 5 | **5 / 5** | 0.60 |
| `single_turn_cases` (with `.md` expectations) | 19 | 17 / 19 | 0.72 |

Misses to work on in Milestone 3 (rerank, subject hints): `SIMPLE_016` and `SIMPLE_020` find none
of their expected documents in the top 8; `access_management_policy.md` is under-retrieved
across four cases. Full per-case output in `evals/results/` (git-ignored; regenerate with the command above).
