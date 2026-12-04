"""Retry classification and the one-repair structured-output budget (novaops/llm.py)."""

import pytest
from botocore.exceptions import ClientError
from pydantic import BaseModel

from novaops import llm
from tests.fakes import FakeStructuredModel, FlakyModel, RepairableStructuredModel, client_error


class Shape(BaseModel):
    x: int


@pytest.mark.parametrize("code", sorted(llm.TRANSIENT_CODES))
def test_transient_codes_are_retried(code):
    assert llm.should_retry(client_error(code)) is True


@pytest.mark.parametrize("code", ["AccessDeniedException", "ValidationException",
                                  "UnrecognizedClientException", "SomethingNew"])
def test_permanent_and_unknown_codes_fail_closed(code):
    assert llm.should_retry(client_error(code)) is False
    assert llm.should_retry(ValueError("bug in our code")) is False


def test_connection_reset_is_retried():
    assert llm.should_retry(ConnectionError("reset")) is True


async def test_transient_error_recovers_without_the_caller_noticing():
    model = FlakyModel(client_error("ThrottlingException"), fail_times=2)
    result = await llm.call_with_retry(model, [])
    assert result.content == "recovered" and model.calls == 3


async def test_retries_are_bounded_and_the_original_exception_survives():
    model = FlakyModel(client_error("ThrottlingException"), fail_times=99)
    with pytest.raises(ClientError) as info:
        await llm.call_with_retry(model, [])
    assert model.calls == llm.MAX_ATTEMPTS
    assert info.value.response["Error"]["Code"] == "ThrottlingException"


async def test_permanent_error_is_raised_on_the_first_attempt():
    model = FlakyModel(client_error("AccessDeniedException"), fail_times=99)
    with pytest.raises(ClientError):
        await llm.call_with_retry(model, [])
    assert model.calls == 1


async def test_unparseable_output_is_repaired_once():
    model = RepairableStructuredModel(good=Shape(x=1), fail_times=1)
    assert await llm.parse_with_repair(model, [], Shape) == Shape(x=1)
    assert model.calls == 2


async def test_repair_budget_is_bounded_and_failure_is_named():
    model = RepairableStructuredModel(good=Shape(x=1), fail_times=5)
    with pytest.raises(llm.StructuredOutputError):
        await llm.parse_with_repair(model, [], Shape)
    assert model.calls == 2


async def test_a_parse_failure_is_never_silent():
    model = FakeStructuredModel(parsed=None, raw="garbage", parsing_error=ValueError("x"))
    with pytest.raises(llm.StructuredOutputError):
        await llm.parse_with_repair(model, [], Shape)
