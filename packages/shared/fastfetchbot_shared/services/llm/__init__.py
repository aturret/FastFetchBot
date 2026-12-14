"""Provider-agnostic LLM calls, configured through LLM_* environment variables.

    from fastfetchbot_shared.services import llm
    if llm.is_configured():
        text = await llm.complete(system_prompt, user_text, max_tokens=512)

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


def _config_problem() -> Optional[str]:
    """Why the LLM cannot be used, or None when it is fully configured."""
    s = config.settings
    if s.provider not in PROVIDERS:
        return f"unsupported LLM_PROVIDER {s.LLM_PROVIDER!r} (supported: {', '.join(PROVIDERS)})"
    if not s.api_key:
        return "LLM_API_KEY is not set"
    if not s.model:
        return f"LLM_MODEL is required for provider {s.provider!r}"
    return None


def is_configured() -> bool:
    problem = _config_problem()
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
) -> str:
    """Return the model's stripped answer to `user` under the `system` prompt."""
    problem = _config_problem()
    if problem:
        raise ExternalServiceError(f"LLM not configured: {problem}")
    s = config.settings
    call = PROVIDERS[s.provider](
        api_key=s.api_key,
        model=s.model,
        base_url=s.LLM_BASE_URL,
        system=system,
        user=user,
        max_tokens=max_tokens,
    )
    wait = timeout if timeout is not None else s.LLM_TIMEOUT
    try:
        text = await asyncio.wait_for(call, timeout=wait)
    except asyncio.TimeoutError as e:
        raise ExternalServiceError(f"LLM ({s.provider}/{s.model}) timed out after {wait}s") from e
    except Exception as e:
        raise ExternalServiceError(f"LLM ({s.provider}/{s.model}) call failed: {e}") from e
    text = text.strip()
    if not text:
        raise ExternalServiceError(f"LLM ({s.provider}/{s.model}) returned an empty answer")
    return text
