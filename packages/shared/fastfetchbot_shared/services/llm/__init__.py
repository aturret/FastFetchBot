"""Provider-agnostic LLM calls, configured through LLM_* environment variables.

    from fastfetchbot_shared.services import llm
    if llm.is_configured():
        text = await llm.complete(system_prompt, user_text, max_tokens=4096, low_reasoning=True)

Pass `model=` to both to use a task-specific model (e.g. LLM_TITLE_MODEL); None means LLM_MODEL.

`complete` raises ExternalServiceError on any failure (missing config, provider error,
timeout, empty answer); callers decide how to fall back.
"""

import asyncio
from typing import Optional

from fastfetchbot_shared.exceptions import ExternalServiceError
from fastfetchbot_shared.services.llm import config
from fastfetchbot_shared.services.llm.providers import PROVIDERS
from fastfetchbot_shared.utils.logger import logger

__all__ = ["complete", "is_configured"]

_warned_problems: set[str] = set()


def _config_problem(model: Optional[str]) -> Optional[str]:
    """Why the LLM cannot be used with `model`, or None when it is fully configured."""
    s = config.settings
    if s.provider not in PROVIDERS:
        return f"unsupported LLM_PROVIDER {s.LLM_PROVIDER!r} (supported: {', '.join(PROVIDERS)})"
    if not s.api_key:
        return "LLM_API_KEY is not set"
    if not model:
        return f"LLM_MODEL is required for provider {s.provider!r}"
    return None


def _resolve_model(model: Optional[str]) -> Optional[str]:
    return model or config.settings.model


def is_configured(model: Optional[str] = None) -> bool:
    problem = _config_problem(_resolve_model(model))
    if problem and config.settings.LLM_API_KEY and problem not in _warned_problems:
        # A key was given, so the user meant to use an LLM: tell them (once) what is wrong.
        _warned_problems.add(problem)
        logger.warning(f"LLM disabled: {problem}")
    return problem is None


async def complete(
    system: str,
    user: str,
    *,
    max_tokens: int = 1024,
    timeout: Optional[float] = None,
    low_reasoning: bool = False,
    model: Optional[str] = None,
) -> str:
    """Return the model's stripped answer to `user` under the `system` prompt.

    `max_tokens` includes a reasoning model's thinking tokens. Set `low_reasoning`
    for short tasks so the model does not spend the budget (and the timeout) thinking.
    `model` overrides LLM_MODEL for this call.
    """
    model = _resolve_model(model)
    problem = _config_problem(model)
    if problem:
        raise ExternalServiceError(f"LLM not configured: {problem}")
    s = config.settings
    call = PROVIDERS[s.provider](
        api_key=s.api_key,
        model=model,
        base_url=s.LLM_BASE_URL,
        system=system,
        user=user,
        max_tokens=max_tokens,
        low_reasoning=low_reasoning,
    )
    wait = timeout if timeout is not None else s.LLM_TIMEOUT
    try:
        text = await asyncio.wait_for(call, timeout=wait)
    except asyncio.TimeoutError as e:
        raise ExternalServiceError(f"LLM ({s.provider}/{model}) timed out after {wait}s") from e
    except Exception as e:
        raise ExternalServiceError(f"LLM ({s.provider}/{model}) call failed: {e}") from e
    text = text.strip()
    if not text:
        raise ExternalServiceError(f"LLM ({s.provider}/{model}) returned an empty answer")
    return text
