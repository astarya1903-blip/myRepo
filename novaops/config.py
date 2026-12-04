"""Configuration: paths, the pinned clock, and model ids. Read once, imported everywhere.

Every path resolves from the repository root, never from the current working directory,
so `python -m mcp_server.server` and `pytest` agree on where the data is.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timezone
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(usecwd=True))

REPO_ROOT = Path(__file__).resolve().parents[1]


def _path(env: str, default: str) -> Path:
    raw = Path(os.environ.get(env, default))
    return raw if raw.is_absolute() else REPO_ROOT / raw


DATA_ROOT = _path("NOVAOPS_DATA_ROOT", "data/novaops")
DOCUMENTS_DIR = DATA_ROOT / "documents"
DATABASE_DIR = DATA_ROOT / "database"
WORKFLOWS_DIR = DATA_ROOT / "workflows"

# Runtime state lives under var/ (git-ignored). The DB is a file, not :memory:, because
# Milestone 4 requires a pending approval to survive a process restart.
DB_PATH = _path("NOVAOPS_DB_PATH", "var/novaops.sqlite")
INDEX_DIR = _path("NOVAOPS_INDEX_DIR", "var/index")
# LangGraph checkpoints (AsyncSqliteSaver). A file, so a paused approval outlives the process.
CHECKPOINT_PATH = _path("NOVAOPS_CHECKPOINT_PATH", "var/checkpoints.sqlite")

# The dataset's as_of_date is 2026-07-02; the spec pins every case to the day before so
# "currently blocked", start dates and renewal windows evaluate the same way every run.
AS_OF = date.fromisoformat(os.environ.get("NOVAOPS_AS_OF", "2026-07-01"))

MCP_SERVER_URL = os.environ.get("MCP_SERVER_URL", "http://127.0.0.1:9877/mcp")
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
BEDROCK_MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "us.amazon.nova-2-lite-v1:0")
BEDROCK_EMBEDDING_MODEL_ID = os.environ.get(
    "BEDROCK_EMBEDDING_MODEL_ID", "amazon.titan-embed-text-v2:0"
)
EMBED_DIM = 1024  # Titan v2 default; the FAISS indexes are built at this width.

# The seven document collections and the one that is restricted. Audience is read from
# each document's front matter at ingest; this list only names what exists on disk.
COLLECTIONS = (
    "contracts",
    "employment",
    "handbook",
    "internal_memos",
    "it_kb",
    "manager_playbook",
    "policies",
)


def today() -> date:
    """The pinned business date. Use this, never date.today()."""
    return AS_OF


def now_iso() -> str:
    """Timestamp for records we write: the pinned date with the real UTC time of day.

    Keeps ordering between two writes in one run meaningful while every record still
    falls on the pinned business day.
    """
    t = datetime.now(timezone.utc).time().replace(microsecond=0)
    return f"{AS_OF.isoformat()}T{t.isoformat()}Z"
