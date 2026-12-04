"""Every model call goes through novaops/llm.py. Nothing else may touch Bedrock directly."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEAM = ROOT / "novaops" / "llm.py"
FORBIDDEN = ("bedrock-runtime", "ChatBedrockConverse(", "invoke_model(", "BedrockEmbeddings")
SKIP_DIRS = {".venv", "var", "data", ".git", "__pycache__"}


def python_files():
    for p in ROOT.rglob("*.py"):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if p == SEAM or p == Path(__file__):
            continue
        yield p


def test_no_bedrock_client_outside_llm_seam():
    offenders = []
    for path in python_files():
        text = path.read_text(encoding="utf-8")
        for token in FORBIDDEN:
            if token in text:
                offenders.append(f"{path.relative_to(ROOT)}: {token}")
    assert offenders == [], "model calls must go through novaops/llm.py:\n" + "\n".join(offenders)
