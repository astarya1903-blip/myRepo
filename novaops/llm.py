"""The one model seam. Every Bedrock call in this repository goes through this module.

Three callers, three entry points:
  get_model()    -> ChatBedrockConverse for the LangGraph agent (tool binding, structured output)
  converse()     -> raw Converse for scripts and the Vendor/Renewal extractors
  embed_texts()  -> Titan v2 embeddings for ingest and retrieval

Nothing else may construct a bedrock-runtime client or a ChatBedrockConverse;
tests/test_single_seam.py enforces that. Retry policy (tenacity, Lesson 12) is added
here in Milestone 2 so the whole repo inherits it.
"""

from __future__ import annotations

import functools
import json

import boto3
from langchain_aws import ChatBedrockConverse

from novaops import config


@functools.lru_cache(maxsize=1)
def _bedrock():
    return boto3.client("bedrock-runtime", region_name=config.AWS_REGION)


def get_model(**kwargs) -> ChatBedrockConverse:
    """The chat model. Temperature zero so run-to-run drift comes from context, not sampling."""
    return ChatBedrockConverse(
        model=config.BEDROCK_MODEL_ID,
        region_name=config.AWS_REGION,
        temperature=0,
        **kwargs,
    )


def converse(
    user: str,
    *,
    system: str | None = None,
    max_tokens: int = 800,
    temperature: float = 0.0,
) -> str:
    """One-shot text completion over the raw Converse API; returns the assistant text."""
    kwargs = {
        "modelId": config.BEDROCK_MODEL_ID,
        "messages": [{"role": "user", "content": [{"text": user}]}],
        "inferenceConfig": {"maxTokens": max_tokens, "temperature": temperature},
    }
    if system:
        kwargs["system"] = [{"text": system}]
    resp = _bedrock().converse(**kwargs)
    return "".join(
        block.get("text", "") for block in resp["output"]["message"]["content"]
    ).strip()


def embed_text(text: str) -> list[float]:
    """Titan v2 embedding, normalized so inner product == cosine similarity in FAISS."""
    body = json.dumps({"inputText": text, "dimensions": config.EMBED_DIM, "normalize": True})
    resp = _bedrock().invoke_model(modelId=config.BEDROCK_EMBEDDING_MODEL_ID, body=body)
    return json.loads(resp["body"].read())["embedding"]


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Titan takes one text per call; this is the batch shape the store expects."""
    return [embed_text(t) for t in texts]
