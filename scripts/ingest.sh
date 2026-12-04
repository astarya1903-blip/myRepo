#!/usr/bin/env bash
# Build the per-collection FAISS indexes under var/index (calls Bedrock Titan once per chunk).
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python -m retrieval.ingest "$@"
