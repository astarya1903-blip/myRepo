"""The one model seam. Every Bedrock call in this repository goes through this module.

Three callers, three entry points:
  get_model()    -> ChatBedrockConverse for the LangGraph agent (tool binding, structured output)
  converse()     -> raw Converse for scripts and the Vendor/Renewal extractors
  embed_texts()  -> Titan v2 embeddings for ingest and retrieval

Nothing else may construct a bedrock-runtime client or a ChatBedrockConverse;
tests/test_single_seam.py enforces that.

Retry and repair live here too (Lesson 12), so every caller inherits one policy:
  should_retry()        the single predicate tenacity reads
  call_with_retry()     model.ainvoke under that policy
  parse_with_repair()   structured output, repaired exactly once, then a named failure
"""

from __future__ import annotations

import functools
import json

import boto3
from botocore.exceptions import ClientError
from langchain_aws import ChatBedrockConverse
from langchain_core.messages import HumanMessage
from pydantic import BaseModel
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from novaops import config

# --- retry policy -------------------------------------------------------------------------
# Each of these means "the service was momentarily unable". Anything else (AccessDenied,
# Validation, UnrecognizedClient, or a code we have never seen) returns the identical error
# on every attempt, so retrying only burns the backoff ladder and deepens a real outage.
# Unknown codes therefore fail closed.
TRANSIENT_CODES = {
    "ThrottlingException",
    "ServiceUnavailableException",
    "InternalServerException",
    "ModelTimeoutException",
}
MAX_ATTEMPTS = 4


def should_retry(exc: BaseException) -> bool:
    """The one place retry policy lives; the tenacity decorators read only this."""
    if isinstance(exc, ClientError):
        return exc.response.get("Error", {}).get("Code") in TRANSIENT_CODES
    # A dropped socket never reaches AWS, so it carries no error code.
    return isinstance(exc, ConnectionError)


_RETRY = dict(
    retry=retry_if_exception(should_retry),
    stop=stop_after_attempt(MAX_ATTEMPTS),
    wait=wait_exponential(multiplier=0.25, max=8),
    reraise=True,  # callers see the real ClientError, not tenacity.RetryError
)


@retry(**_RETRY)
async def call_with_retry(model, messages):
    return await model.ainvoke(messages)


class StructuredOutputError(Exception):
    """The model never produced output matching the schema, even after one repair."""


async def parse_with_repair(model, messages: list, schema: type[BaseModel]):
    """Call a `with_structured_output(..., include_raw=True)` model; repair once.

    A repair costs one more full model call, so the budget is exactly one: a model that
    cannot produce the schema on a second, error-aware attempt will not on a ninth.
    """
    result = await call_with_retry(model, messages)
    if result["parsed"] is not None:
        return result["parsed"]

    raw = message_text(result.get("raw") or "")
    repair = [
        *messages,
        HumanMessage(
            f"Your previous reply did not parse as {schema.__name__} "
            f"({result.get('parsing_error')}). Previous reply:\n{raw[:1000]}\n"
            f"Reply again with only a valid {schema.__name__}."
        ),
    ]
    result = await call_with_retry(model, repair)
    if result["parsed"] is not None:
        return result["parsed"]
    raise StructuredOutputError(
        f"could not parse {schema.__name__} after one repair: {result.get('parsing_error')}"
    )


def message_text(message) -> str:
    """Flatten Bedrock's string-or-content-block message format to plain text."""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in content
        ]
        return "".join(parts).strip()
    return str(content)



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


@retry(**_RETRY)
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


@retry(**_RETRY)
def embed_text(text: str) -> list[float]:
    """Titan v2 embedding, normalized so inner product == cosine similarity in FAISS."""
    body = json.dumps({"inputText": text, "dimensions": config.EMBED_DIM, "normalize": True})
    resp = _bedrock().invoke_model(modelId=config.BEDROCK_EMBEDDING_MODEL_ID, body=body)
    return json.loads(resp["body"].read())["embedding"]


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Titan takes one text per call; this is the batch shape the store expects."""
    return [embed_text(t) for t in texts]
