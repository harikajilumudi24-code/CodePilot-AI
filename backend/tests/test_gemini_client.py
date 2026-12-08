from types import SimpleNamespace

import pytest
from pydantic import BaseModel, SecretStr

from app.services.llm.gemini_client import (
    GoogleGenAIClient,
    LLMConfigurationError,
    LLMOutputValidationError,
    LLMProviderError,
    LLMRateLimitError,
)


class SampleSchema(BaseModel):
    title: str
    count: int


class FakeAsyncModels:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[dict[str, object]] = []

    async def generate_content(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        return self._handler(len(self.calls), kwargs)


def _fake_client(handler):
    models = FakeAsyncModels(handler)
    return SimpleNamespace(aio=SimpleNamespace(models=models)), models


@pytest.mark.asyncio
async def test_gemini_client_missing_api_key_and_repr_hides_secret() -> None:
    client = GoogleGenAIClient(api_key=None, model="gemini-2.5-flash")
    assert "Secret" not in repr(client)
    with pytest.raises(LLMConfigurationError):
        await client.generate_structured(
            system_instruction="sys",
            prompt="hello",
            response_schema=SampleSchema,
        )

    secret_client = GoogleGenAIClient(
        api_key=SecretStr("super-secret-key-123"),
        model="gemini-2.5-flash",
    )
    assert "super-secret-key-123" not in repr(secret_client)


@pytest.mark.asyncio
async def test_gemini_client_parses_structured_output_and_usage() -> None:
    def handler(_attempt: int, _kwargs: dict[str, object]):
        return SimpleNamespace(
            parsed=SampleSchema(title="Invoice CLI", count=3),
            text=None,
            usage_metadata=SimpleNamespace(
                prompt_token_count=120,
                candidates_token_count=45,
                total_token_count=165,
            ),
        )

    sdk_client, models = _fake_client(handler)
    client = GoogleGenAIClient(
        api_key=SecretStr("test-key"),
        model="gemini-2.5-flash",
        client=sdk_client,
    )
    res = await client.generate_structured(
        system_instruction="plan",
        prompt="build cli",
        response_schema=SampleSchema,
    )
    assert res.parsed == SampleSchema(title="Invoice CLI", count=3)
    assert res.prompt_tokens == 120
    assert res.completion_tokens == 45
    assert res.total_tokens == 165
    assert len(models.calls) == 1
    cfg = models.calls[0]["config"]
    assert cfg.response_mime_type == "application/json"
    assert cfg.response_schema is SampleSchema


@pytest.mark.asyncio
async def test_gemini_client_rejects_malformed_json_and_missing_fields() -> None:
    def bad_json_handler(_attempt: int, _kwargs: dict[str, object]):
        return SimpleNamespace(parsed=None, text="{not valid json", usage_metadata=None)

    sdk_client, _ = _fake_client(bad_json_handler)
    client = GoogleGenAIClient(api_key=SecretStr("k"), client=sdk_client)
    with pytest.raises(LLMOutputValidationError):
        await client.generate_structured(
            system_instruction="s",
            prompt="p",
            response_schema=SampleSchema,
        )

    def missing_field_handler(_attempt: int, _kwargs: dict[str, object]):
        return SimpleNamespace(parsed=None, text='{"title": "only title"}', usage_metadata=None)

    sdk_client2, _ = _fake_client(missing_field_handler)
    client2 = GoogleGenAIClient(api_key=SecretStr("k"), client=sdk_client2)
    with pytest.raises(LLMOutputValidationError):
        await client2.generate_structured(
            system_instruction="s",
            prompt="p",
            response_schema=SampleSchema,
        )


@pytest.mark.asyncio
async def test_gemini_client_rate_limit_retries_and_provider_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fast_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr("app.services.llm.gemini_client.asyncio.sleep", fast_sleep)

    class RateLimitStubError(Exception):
        code = 429
        status = "RESOURCE_EXHAUSTED"

    def always_rate_limited(_attempt: int, _kwargs: dict[str, object]):
        raise RateLimitStubError("429 quota exceeded")

    sdk_rl, models_rl = _fake_client(always_rate_limited)
    client_rl = GoogleGenAIClient(
        api_key=SecretStr("k"),
        max_retries=2,
        client=sdk_rl,
    )
    with pytest.raises(LLMRateLimitError):
        await client_rl.generate_structured(
            system_instruction="s",
            prompt="p",
            response_schema=SampleSchema,
        )
    assert len(models_rl.calls) == 3

    def generic_failure(_attempt: int, _kwargs: dict[str, object]):
        raise RuntimeError("upstream socket reset")

    sdk_err, _ = _fake_client(generic_failure)
    client_err = GoogleGenAIClient(api_key=SecretStr("k"), max_retries=2, client=sdk_err)
    with pytest.raises(LLMProviderError):
        await client_err.generate_structured(
            system_instruction="s",
            prompt="p",
            response_schema=SampleSchema,
        )
