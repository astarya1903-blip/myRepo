"""Offline stand-ins. No network, no credentials."""

from __future__ import annotations

import hashlib
import re

import numpy as np

DIM = 64


class FakeEmbedder:
    """Deterministic bag-of-words hashing into a unit vector.

    Texts sharing words land near each other, which is enough to test that the permission
    filter, not similarity, decides what comes back.
    """

    def __init__(self, dim: int = DIM):
        self.dim = dim
        self.calls: list[list[str]] = []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> list[float]:
        v = np.zeros(self.dim, dtype="float32")
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            h = int(hashlib.md5(word.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0
        n = np.linalg.norm(v)
        return (v / n if n else v).tolist()


# --- model and tool fakes (from the Lesson 12 test suite) -------------------------------

import uuid  # noqa: E402
from typing import Any  # noqa: E402

from botocore.exceptions import ClientError  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from langchain_core.tools import BaseTool  # noqa: E402


def client_error(code: str, message: str = "simulated") -> ClientError:
    """A real botocore ClientError: retry classifiers reach into exc.response["Error"]["Code"]."""
    return ClientError(
        {"Error": {"Code": code, "Message": message}, "ResponseMetadata": {"HTTPStatusCode": 500}},
        "Converse",
    )


class FlakyModel:
    """Raises `error` for the first `fail_times` calls, then returns `then`."""

    def __init__(self, error: BaseException, fail_times: int = 1, then: Any = None):
        self.error = error
        self.fail_times = fail_times
        self.then = then if then is not None else AIMessage(content="recovered")
        self.calls = 0

    async def ainvoke(self, *_args, **_kwargs):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise self.error
        return self.then

    def bind_tools(self, _tools):
        return self

    def with_structured_output(self, _schema, **_kwargs):
        return self


class FakeStructuredModel:
    """Mimics `.with_structured_output(Schema, include_raw=True)`: a {raw, parsed, parsing_error} dict."""

    def __init__(self, parsed: Any = None, raw: str = "", parsing_error: Exception | None = None):
        self.parsed = parsed
        self.raw = raw
        self.parsing_error = parsing_error
        self.calls = 0

    async def ainvoke(self, *_args, **_kwargs) -> dict:
        self.calls += 1
        return {"raw": AIMessage(content=self.raw), "parsed": self.parsed, "parsing_error": self.parsing_error}

    def bind_tools(self, _tools):
        return self

    def with_structured_output(self, _schema, **_kwargs):
        return self


class RepairableStructuredModel:
    """Fails to parse `fail_times` times, then succeeds — for testing the repair budget."""

    def __init__(self, good: Any, fail_times: int = 1, raw: str = '{"broken": '):
        self.good = good
        self.fail_times = fail_times
        self.raw = raw
        self.calls = 0

    async def ainvoke(self, *_args, **_kwargs) -> dict:
        self.calls += 1
        if self.calls <= self.fail_times:
            return {"raw": AIMessage(content=self.raw), "parsed": None, "parsing_error": ValueError("bad json")}
        return {"raw": AIMessage(content="ok"), "parsed": self.good, "parsing_error": None}


class ScriptedModel:
    """Returns the supplied messages in order, then repeats the last one. Records what it was bound with."""

    def __init__(self, *messages: AIMessage):
        self.messages = list(messages) or [AIMessage(content="")]
        self.calls = 0
        self.bound: list[list[str]] = []
        self.seen: list[list] = []

    async def ainvoke(self, messages, *_args, **_kwargs) -> AIMessage:
        self.seen.append(list(messages))
        index = min(self.calls, len(self.messages) - 1)
        self.calls += 1
        # Fresh ids every call: add_messages dedupes by id, and a real model never repeats one.
        template = self.messages[index]
        return AIMessage(
            content=template.content,
            tool_calls=[{**c, "id": f"{c['id']}_{self.calls}"} for c in (template.tool_calls or [])],
            id=f"scripted_{uuid.uuid4().hex[:8]}_{self.calls}",
        )

    def bind_tools(self, tools):
        self.bound.append(sorted(getattr(t, "name", str(t)) for t in tools))
        return self

    def with_structured_output(self, _schema, **_kwargs):
        return self


def tool_call(name: str, args: dict | None = None, call_id: str = "call_1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args or {}, "id": call_id, "type": "tool_call"}],
    )


class FakeTool(BaseTool):
    """One MCP-style async tool. Give it a `result`, or a `raises` to blow up with. Records calls."""

    name: str
    description: str = "fake tool"
    result: Any = "ok"
    raises: Any = None
    calls: list = []

    def __init__(self, name: str, result: Any = "ok", raises: BaseException | None = None):
        super().__init__(name=name, description=f"fake {name}", result=result, raises=raises, calls=[])

    def _run(self, **kwargs):  # pragma: no cover - ToolNode calls the async path
        raise NotImplementedError("async only")

    async def _arun(self, **kwargs):
        self.calls.append(kwargs)
        if self.raises is not None:
            raise self.raises
        return self.result
