from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Generic, Protocol, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel, SecretStr, ValidationError

from app.core.config import Settings

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class LLMError(Exception):
    """Base exception for Gemini LLM interactions."""


class LLMConfigurationError(LLMError):
    """Raised when Gemini API credentials or model settings are missing/invalid."""


class LLMRateLimitError(LLMError):
    """Raised when Gemini API rate limits are exhausted after retries."""


class LLMProviderError(LLMError):
    """Raised when the Gemini API returns an upstream error or times out."""


class LLMOutputValidationError(LLMError):
    """Raised when Gemini returns invalid JSON or schema-noncompliant structured output."""


@dataclass(frozen=True)
class LLMCallResult(Generic[SchemaT]):
    parsed: SchemaT
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class StructuredLLMClient(Protocol):
    """Protocol for structured Gemini generation so unit tests can inject mocks."""

    async def generate_structured(
        self,
        *,
        system_instruction: str,
        prompt: str,
        response_schema: type[SchemaT],
        temperature: float | None = None,
    ) -> LLMCallResult[SchemaT]: ...


def _is_rate_limit_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    status = str(getattr(exc, "status", "") or "").upper()
    msg = str(exc).lower()
    return code == 429 or "RESOURCE_EXHAUSTED" in status or "429" in msg or "rate limit" in msg


def _is_transient_provider_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    status = str(getattr(exc, "status", "") or "").upper()
    return code in {500, 502, 503, 504} or "UNAVAILABLE" in status or "INTERNAL" in status


class GoogleGenAIClient:
    """Async Gemini client built on the official google-genai SDK."""

    def __init__(
        self,
        *,
        api_key: SecretStr | None,
        model: str = "gemini-2.5-flash",
        default_temperature: float = 0.2,
        max_retries: int = 2,
        client: Any | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._default_temperature = default_temperature
        self._max_retries = max_retries
        self._client = client

    @classmethod
    def from_settings(cls, settings: Settings) -> GoogleGenAIClient:
        return cls(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            default_temperature=settings.gemini_temperature,
            max_retries=settings.gemini_max_retries,
        )

    def __repr__(self) -> str:
        return f"GoogleGenAIClient(model={self._model!r}, configured={self._api_key is not None})"

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        key_value = self._api_key.get_secret_value().strip() if self._api_key is not None else ""
        if not key_value:
            raise LLMConfigurationError("GEMINI_API_KEY is not configured in environment.")
        self._client = genai.Client(api_key=key_value)
        return self._client

    def _parse_response(self, response: Any, response_schema: type[SchemaT]) -> SchemaT:
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, response_schema):
            return parsed
        if parsed is not None:
            try:
                return response_schema.model_validate(parsed)
            except ValidationError as exc:
                raise LLMOutputValidationError(
                    f"Gemini structured output failed schema validation: {exc}"
                ) from exc

        raw_text = getattr(response, "text", None)
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise LLMOutputValidationError("Gemini returned an empty or unparseable response.")

        try:
            return response_schema.model_validate_json(raw_text)
        except (ValidationError, ValueError) as exc:
            raise LLMOutputValidationError(
                f"Gemini returned invalid JSON for {response_schema.__name__}: {exc}"
            ) from exc

    async def generate_structured(
        self,
        *,
        system_instruction: str,
        prompt: str,
        response_schema: type[SchemaT],
        temperature: float | None = None,
    ) -> LLMCallResult[SchemaT]:
        client = self._get_client()
        effective_temp = self._default_temperature if temperature is None else temperature
        config = genai_types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=response_schema,
            temperature=effective_temp,
        )

        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await client.aio.models.generate_content(
                    model=self._model,
                    contents=prompt,
                    config=config,
                )
                validated = self._parse_response(response, response_schema)
                usage = getattr(response, "usage_metadata", None)
                prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
                completion_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
                total_tokens = int(
                    getattr(usage, "total_token_count", 0)
                    or getattr(usage, "total_tokens", 0)
                    or (prompt_tokens + completion_tokens)
                )
                return LLMCallResult(
                    parsed=validated,
                    model=self._model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                )
            except LLMOutputValidationError:
                raise
            except genai_errors.APIError as exc:
                last_exc = exc
                is_rl = _is_rate_limit_error(exc)
                if (is_rl or _is_transient_provider_error(exc)) and attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                if is_rl:
                    raise LLMRateLimitError(f"Gemini API rate limit exceeded: {exc}") from exc
                raise LLMProviderError(f"Gemini API error: {exc}") from exc
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_exc = exc
                if _is_rate_limit_error(exc):
                    if attempt < self._max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise LLMRateLimitError(f"Gemini API rate limit exceeded: {exc}") from exc
                raise LLMProviderError(f"Gemini request failed: {exc}") from exc

        raise LLMProviderError(f"Gemini request failed after retries: {last_exc}")
