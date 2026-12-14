"""Thin adapters, one per LLM provider. Each returns the completion text and raises
ExternalServiceError when the model gives no text (with its finish reason).

SDKs are imported lazily so that only the configured provider's package is needed.
To add a provider, write an adapter with the same signature and register it in PROVIDERS.

`low_reasoning` asks reasoning models to think briefly. Their thinking tokens count
against the output limit, so a short task can otherwise spend the whole budget
thinking and return nothing. Models that reject the setting are retried without it.
"""

from typing import Awaitable, Callable, Optional

from fastfetchbot_shared.exceptions import ExternalServiceError
from fastfetchbot_shared.utils.logger import logger

ProviderFn = Callable[..., Awaitable[str]]


def _rejects_param(error: Exception, *names: str) -> bool:
    """True if `error` is a 400 complaining about one of the given request parameters."""
    if getattr(error, "status_code", getattr(error, "code", None)) != 400:
        return False
    message = str(error).lower()
    return any(name in message for name in names)


def _empty_answer(finish_reason) -> ExternalServiceError:
    return ExternalServiceError(f"empty answer (finish_reason={finish_reason})")


async def openai_complete(
    *,
    api_key: str,
    model: str,
    base_url: Optional[str],
    system: str,
    user: str,
    max_tokens: int,
    low_reasoning: bool = False,
) -> str:
    from openai import AsyncOpenAI, BadRequestError

    client = AsyncOpenAI(api_key=api_key, base_url=base_url or None)
    request = dict(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_completion_tokens=max_tokens,
    )
    if low_reasoning:
        try:
            response = await client.chat.completions.create(**request, reasoning_effort="low")
        except BadRequestError as e:
            if not _rejects_param(e, "reasoning"):
                raise
            logger.info(f"Model {model} rejects reasoning_effort, retrying without it")
            response = await client.chat.completions.create(**request)
    else:
        response = await client.chat.completions.create(**request)
    choice = response.choices[0]
    if not choice.message.content:
        raise _empty_answer(choice.finish_reason)
    return choice.message.content


async def gemini_complete(
    *,
    api_key: str,
    model: str,
    base_url: Optional[str],
    system: str,
    user: str,
    max_tokens: int,
    low_reasoning: bool = False,
) -> str:
    from google import genai
    from google.genai import errors, types

    client = genai.Client(api_key=api_key)

    async def generate(thinking: Optional[types.ThinkingConfig]):
        return await client.aio.models.generate_content(
            model=model,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                max_output_tokens=max_tokens,
                thinking_config=thinking,
            ),
        )

    if low_reasoning:
        try:
            response = await generate(types.ThinkingConfig(thinking_level="low"))
        except errors.ClientError as e:
            if not _rejects_param(e, "thinking"):
                raise
            logger.info(f"Model {model} rejects thinking_level, retrying without it")
            response = await generate(None)
    else:
        response = await generate(None)
    if not response.text:
        candidate = response.candidates[0] if response.candidates else None
        raise _empty_answer(candidate.finish_reason if candidate else None)
    return response.text


PROVIDERS: dict[str, ProviderFn] = {
    "openai": openai_complete,
    "gemini": gemini_complete,
}
