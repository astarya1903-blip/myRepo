#!/usr/bin/env bash
# Start the NovaOps MCP tool server (foreground). Needs var/index from scripts/ingest.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python -m mcp_server.server
