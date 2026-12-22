"""Tests for the provider-agnostic LLM module (fastfetchbot_shared.services.llm)."""

import asyncio
import sys
import types
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from fastfetchbot_shared.exceptions import ExternalServiceError
from fastfetchbot_shared.services import llm
from fastfetchbot_shared.services.llm import config as llm_config
from fastfetchbot_shared.services.llm import providers


@pytest.fixture
def llm_settings(monkeypatch):
    def _set(**values):
        for key, value in values.items():
            monkeypatch.setattr(llm_config.settings, key, value)

    _set(LLM_PROVIDER="openai", LLM_MODEL=None, LLM_TITLE_MODEL=None, LLM_BASE_URL=None, LLM_TIMEOUT=8.0)
    return _set


class TestConfiguration:
    def test_unconfigured_by_default(self, llm_settings):
        assert llm.is_configured() is False

    def test_openai_with_llm_key_uses_default_model(self, llm_settings):
        llm_settings(LLM_API_KEY="sk-llm")
        assert llm.is_configured() is True
        assert llm_config.settings.model == "gpt-5-nano"

    def test_openai_falls_back_to_legacy_key(self, llm_settings):
        llm_settings(OPENAI_API_KEY="sk-legacy")
        assert llm.is_configured() is True
        assert llm_config.settings.api_key == "sk-legacy"

    def test_gemini_ignores_openai_key(self, llm_settings):
        llm_settings(LLM_PROVIDER="gemini", OPENAI_API_KEY="sk-legacy", LLM_MODEL="gemini-x")
        assert llm.is_configured() is False

    def test_gemini_requires_model(self, llm_settings):
        llm_settings(LLM_PROVIDER="gemini", LLM_API_KEY="g-key")
        assert llm.is_configured() is False
        llm_settings(LLM_MODEL="gemini-x")
        assert llm.is_configured() is True

    def test_model_override_satisfies_gemini(self, llm_settings):
        llm_settings(LLM_PROVIDER="gemini", LLM_API_KEY="g-key")
        assert llm.is_configured(model="gemini-lite") is True
        assert llm.is_configured() is False

    def test_title_model_falls_back_to_llm_model(self, llm_settings):
        llm_settings(LLM_MODEL="big")
        assert llm_config.settings.title_model == "big"
        llm_settings(LLM_TITLE_MODEL="small")
        assert llm_config.settings.title_model == "small"

    def test_title_model_falls_back_to_provider_default(self, llm_settings):
        assert llm_config.settings.title_model == "gpt-5-nano"

    def test_unknown_provider(self, llm_settings):
        llm_settings(LLM_PROVIDER="anthropic", LLM_API_KEY="k", LLM_MODEL="m")
        assert llm.is_configured() is False

    def test_provider_is_case_insensitive(self, llm_settings):
        llm_settings(LLM_PROVIDER=" Gemini ", LLM_API_KEY="k", LLM_MODEL="m")
        assert llm.is_configured() is True


class TestComplete:
    @pytest.mark.asyncio
    async def test_not_configured_raises(self, llm_settings):
        with pytest.raises(ExternalServiceError, match="not configured"):
            await llm.complete("sys", "user")

    @pytest.mark.asyncio
    async def test_dispatches_to_provider_and_strips(self, llm_settings):
        llm_settings(LLM_API_KEY="sk", LLM_BASE_URL="https://example.com/v1")
        fake = AsyncMock(return_value="  answer  ")
        with patch.dict(providers.PROVIDERS, {"openai": fake}):
            assert await llm.complete("sys", "user", max_tokens=50) == "answer"
        fake.assert_awaited_once_with(
            api_key="sk", model="gpt-5-nano", base_url="https://example.com/v1",
            system="sys", user="user", max_tokens=50, low_reasoning=False,
        )

    @pytest.mark.asyncio
    async def test_model_override_sent_to_provider(self, llm_settings):
        llm_settings(LLM_API_KEY="sk", LLM_MODEL="big")
        fake = AsyncMock(return_value="ok")
        with patch.dict(providers.PROVIDERS, {"openai": fake}):
            await llm.complete("sys", "user", model="small")
        assert fake.await_args.kwargs["model"] == "small"

    @pytest.mark.asyncio
    async def test_provider_error_wrapped(self, llm_settings):
        llm_settings(LLM_API_KEY="sk")
        with patch.dict(providers.PROVIDERS, {"openai": AsyncMock(side_effect=RuntimeError("boom"))}):
            with pytest.raises(ExternalServiceError, match="boom") as exc:
                await llm.complete("sys", "user")
        assert isinstance(exc.value.__cause__, RuntimeError)

    @pytest.mark.asyncio
    async def test_timeout(self, llm_settings):
        llm_settings(LLM_API_KEY="sk")

        async def slow(**_):
            await asyncio.sleep(1)
            return "late"

        with patch.dict(providers.PROVIDERS, {"openai": slow}):
            with pytest.raises(ExternalServiceError, match="timed out"):
                await llm.complete("sys", "user", timeout=0.01)

    @pytest.mark.asyncio
    async def test_empty_answer(self, llm_settings):
        llm_settings(LLM_API_KEY="sk")
        with patch.dict(providers.PROVIDERS, {"openai": AsyncMock(return_value="  ")}):
            with pytest.raises(ExternalServiceError, match="empty"):
                await llm.complete("sys", "user")


def _openai_client(content="hi", finish_reason="stop"):
    client = MagicMock()
    choice = MagicMock()
    choice.message.content = content
    choice.finish_reason = finish_reason
    client.chat.completions.create = AsyncMock(return_value=MagicMock(choices=[choice]))
    return client


def _openai_bad_request(message):
    import httpx
    from openai import BadRequestError

    response = httpx.Response(400, request=httpx.Request("POST", "https://x"))
    return BadRequestError(message, response=response, body=None)


OPENAI_ARGS = dict(api_key="sk", model="m", base_url=None, system="s", user="u", max_tokens=10)


class TestOpenAIProvider:
    @pytest.mark.asyncio
    async def test_request_and_response(self):
        client = _openai_client()
        with patch("openai.AsyncOpenAI", return_value=client) as cls:
            result = await providers.openai_complete(**OPENAI_ARGS)
        assert result == "hi"
        cls.assert_called_once_with(api_key="sk", base_url=None)
        kwargs = client.chat.completions.create.await_args.kwargs
        assert kwargs["model"] == "m"
        assert kwargs["max_completion_tokens"] == 10
        assert "reasoning_effort" not in kwargs
        assert kwargs["messages"] == [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
        ]

    @pytest.mark.asyncio
    async def test_low_reasoning(self):
        client = _openai_client()
        with patch("openai.AsyncOpenAI", return_value=client):
            await providers.openai_complete(**OPENAI_ARGS, low_reasoning=True)
        assert client.chat.completions.create.await_args.kwargs["reasoning_effort"] == "low"

    @pytest.mark.asyncio
    async def test_low_reasoning_retried_without_when_rejected(self):
        client = _openai_client()
        ok = client.chat.completions.create.return_value
        client.chat.completions.create = AsyncMock(
            side_effect=[_openai_bad_request("Unsupported parameter: 'reasoning_effort'"), ok]
        )
        with patch("openai.AsyncOpenAI", return_value=client):
            assert await providers.openai_complete(**OPENAI_ARGS, low_reasoning=True) == "hi"
        assert "reasoning_effort" not in client.chat.completions.create.await_args.kwargs

    @pytest.mark.asyncio
    async def test_other_bad_request_not_retried(self):
        client = _openai_client()
        client.chat.completions.create = AsyncMock(side_effect=_openai_bad_request("bad model"))
        with patch("openai.AsyncOpenAI", return_value=client):
            with pytest.raises(Exception, match="bad model"):
                await providers.openai_complete(**OPENAI_ARGS, low_reasoning=True)
        assert client.chat.completions.create.await_count == 1

    @pytest.mark.asyncio
    async def test_empty_content_reports_finish_reason(self):
        client = _openai_client(content=None, finish_reason="length")
        with patch("openai.AsyncOpenAI", return_value=client):
            with pytest.raises(ExternalServiceError, match="finish_reason=length"):
                await providers.openai_complete(**OPENAI_ARGS)


def _gemini_client(text="gem", finish_reason="STOP"):
    client = MagicMock()
    candidate = MagicMock(finish_reason=finish_reason)
    client.aio.models.generate_content = AsyncMock(
        return_value=MagicMock(text=text, candidates=[candidate])
    )
    return client


GEMINI_ARGS = dict(api_key="g", model="gemini-x", base_url=None, system="s", user="u", max_tokens=10)


class TestGeminiProvider:
    @pytest.mark.asyncio
    async def test_request_and_response(self):
        client = _gemini_client()
        with patch("google.genai.Client", return_value=client) as cls:
            result = await providers.gemini_complete(**GEMINI_ARGS)
        assert result == "gem"
        cls.assert_called_once_with(api_key="g")
        kwargs = client.aio.models.generate_content.await_args.kwargs
        assert kwargs["model"] == "gemini-x"
        assert kwargs["contents"] == "u"
        assert kwargs["config"].system_instruction == "s"
        assert kwargs["config"].max_output_tokens == 10
        assert kwargs["config"].thinking_config is None

    @pytest.mark.asyncio
    async def test_low_reasoning_sets_thinking_level(self):
        client = _gemini_client()
        with patch("google.genai.Client", return_value=client):
            await providers.gemini_complete(**GEMINI_ARGS, low_reasoning=True)
        config = client.aio.models.generate_content.await_args.kwargs["config"]
        assert config.thinking_config.thinking_level.value.lower() == "low"

    @pytest.mark.asyncio
    async def test_low_reasoning_retried_without_when_rejected(self):
        from google.genai import errors

        client = _gemini_client()
        ok = client.aio.models.generate_content.return_value
        rejected = errors.ClientError(
            400, {"error": {"code": 400, "message": "Thinking level LOW is not supported for this model.", "status": "INVALID_ARGUMENT"}}
        )
        client.aio.models.generate_content = AsyncMock(side_effect=[rejected, ok])
        with patch("google.genai.Client", return_value=client):
            assert await providers.gemini_complete(**GEMINI_ARGS, low_reasoning=True) == "gem"
        assert client.aio.models.generate_content.await_args.kwargs["config"].thinking_config is None

    @pytest.mark.asyncio
    async def test_empty_text_reports_finish_reason(self):
        # Thinking used the whole output budget: no text, finish_reason MAX_TOKENS
        client = _gemini_client(text=None, finish_reason="MAX_TOKENS")
        with patch("google.genai.Client", return_value=client):
            with pytest.raises(ExternalServiceError, match="finish_reason=MAX_TOKENS"):
                await providers.gemini_complete(**GEMINI_ARGS)
