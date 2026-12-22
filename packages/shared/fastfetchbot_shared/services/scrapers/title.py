"""Titles for posts that have none (Xiaohongshu, Douyin, WeChat Channels, ...).

`resolve_title` keeps a native title, uses a short first line of the body as is,
and otherwise asks the configured LLM for a summary title, falling back to
truncating the first line when no LLM is configured or the call fails.

Length is measured in display columns: CJK and other wide characters count 2,
everything else 1. The limit is `2 × TITLE_MAX_CHARS` columns, i.e. about
TITLE_MAX_CHARS Chinese characters or twice as many Latin ones.
"""

import re
import unicodedata
from typing import Optional

from fastfetchbot_shared.exceptions import ExternalServiceError
from fastfetchbot_shared.services import llm
from fastfetchbot_shared.services.llm import config as llm_config
from fastfetchbot_shared.services.scrapers.config import settings
from fastfetchbot_shared.utils.logger import logger
from fastfetchbot_shared.utils.parse import first_title_line

ELLIPSIS = "…"
LLM_INPUT_LIMIT = 4000  # characters of body sent to the LLM
LLM_MAX_TOKENS = 4096  # includes reasoning models' thinking; the answer itself is short

TITLE_PROMPT = """You write a title for a social media post.
Rules:
- Use the same language as the post.
- At most {max_chars} Chinese characters, or {max_latin} characters for Latin-script languages.
- Capture the main point; do not invent facts.
- Output only the title: no quotes, no hashtags, no emoji, no trailing punctuation, no explanation."""

_WHITESPACE_RE = re.compile(r"\s+")
_LABEL_RE = re.compile(r"^(标题|title)\s*[:：]\s*", re.IGNORECASE)
# Quote pairs an LLM may wrap its answer in (《》 is left alone: it marks a work's title)
_QUOTE_PAIRS = {'"': '"', "'": "'", "“": "”", "‘": "’", "「": "」", "『": "』"}
_TRAILING_PUNCTUATION = "。.!！?？,，;；:："


def max_title_width(max_chars: Optional[int] = None) -> int:
    return 2 * (max_chars if max_chars is not None else settings.TITLE_MAX_CHARS)


def _char_width(char: str) -> int:
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def display_width(text: str) -> int:
    return sum(_char_width(c) for c in text)


def truncate_title(text: str, max_width: Optional[int] = None) -> str:
    """Collapse whitespace, then cut to `max_width` columns, ending with "…" if cut."""
    max_width = max_title_width() if max_width is None else max_width
    text = _WHITESPACE_RE.sub(" ", text or "").strip()
    if display_width(text) <= max_width:
        return text
    budget = max_width - display_width(ELLIPSIS)
    kept, used = [], 0
    for char in text:
        used += _char_width(char)
        if used > budget:
            break
        kept.append(char)
    return "".join(kept).rstrip() + ELLIPSIS


def _clean_llm_title(text: str) -> str:
    line = next((l.strip() for l in text.splitlines() if l.strip()), "")
    line = _LABEL_RE.sub("", line).strip()
    while True:
        cleaned = line.rstrip(_TRAILING_PUNCTUATION).strip()
        if len(cleaned) >= 2 and _QUOTE_PAIRS.get(cleaned[0]) == cleaned[-1]:
            cleaned = cleaned[1:-1].strip()
        if cleaned == line:
            return line
        line = cleaned


async def summarize_title(body: str, max_chars: Optional[int] = None) -> str:
    """Ask the LLM for a title. Raises ExternalServiceError on failure or empty output."""
    max_chars = max_chars if max_chars is not None else settings.TITLE_MAX_CHARS
    system = TITLE_PROMPT.format(max_chars=max_chars, max_latin=2 * max_chars)
    answer = await llm.complete(
        system,
        body[:LLM_INPUT_LIMIT],
        max_tokens=LLM_MAX_TOKENS,
        low_reasoning=True,
        model=llm_config.settings.title_model,
    )
    title = _clean_llm_title(answer)
    if not title:
        raise ExternalServiceError(f"LLM returned no usable title: {answer[:100]!r}")
    return truncate_title(title, max_title_width(max_chars))


async def resolve_title(
    raw_title: Optional[str],
    body: Optional[str],
    *,
    fallback: str,
    max_chars: Optional[int] = None,
) -> str:
    """Title for a post.

    1. A native `raw_title` is kept (truncated if over the limit).
    2. Else the body's first line (hashtags dropped) is used when it fits.
    3. Else an LLM summary, when an LLM is configured.
    4. Else, or if the LLM fails, the first line truncated.
    5. `fallback` when the body has no text at all. It is deliberately not truncated:
       it is a fixed phrase around an author name, which platforms keep short.
    """
    max_width = max_title_width(max_chars)
    raw_title = (raw_title or "").strip()
    if raw_title:
        return truncate_title(raw_title, max_width)

    line = first_title_line(body or "")
    if not line:
        return fallback
    if display_width(line) <= max_width:
        return line

    if llm.is_configured(model=llm_config.settings.title_model):
        try:
            return await summarize_title(body, max_chars)
        except ExternalServiceError as e:
            logger.warning(f"LLM title generation failed, truncating instead: {e}")
    return truncate_title(line, max_width)
