"""Thin adapters, one per LLM provider. Each returns the raw completion text.

SDKs are imported lazily so that only the configured provider's package is needed.
To add a provider, write an adapter with the same signature and register it in PROVIDERS.
"""

from typing import Awaitable, Callable, Optional

ProviderFn = Callable[..., Awaitable[str]]


async def openai_complete(
    *, api_key: str, model: str, base_url: Optional[str], system: str, user: str, max_tokens: int
) -> str:
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=api_key, base_url=base_url or None)
    response = await client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_completion_tokens=max_tokens,
    )
    return response.choices[0].message.content or ""


async def gemini_complete(
    *, api_key: str, model: str, base_url: Optional[str], system: str, user: str, max_tokens: int
) -> str:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    response = await client.aio.models.generate_content(
        model=model,
        contents=user,
        config=types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=max_tokens,
        ),
    )
    return response.text or ""


PROVIDERS: dict[str, ProviderFn] = {
    "openai": openai_complete,
    "gemini": gemini_complete,
}
