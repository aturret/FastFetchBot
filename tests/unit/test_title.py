"""Tests for post titles: first_title_line, truncation, and LLM-backed resolve_title."""

from unittest.mock import AsyncMock, patch

import pytest

from fastfetchbot_shared.exceptions import ExternalServiceError
from fastfetchbot_shared.services.scrapers import title as title_mod
from fastfetchbot_shared.services.scrapers.title import (
    display_width,
    resolve_title,
    truncate_title,
)
from fastfetchbot_shared.utils.parse import first_title_line


@pytest.mark.parametrize(
    "text, expected",
    [
        ("标题 #a #b", "标题"),
        ("标题#a", "标题"),
        ("标题　＃a", "标题"),
        ("  标题  \n第二行", "标题"),
        ("#a #b\n第二行标题", "第二行标题"),
        ("\n\n标题", "标题"),
        ("#a #b", ""),
        ("", ""),
        (None, ""),
        ("没有标签的标题", "没有标签的标题"),
    ],
)
def test_first_title_line(text, expected):
    assert first_title_line(text) == expected


class TestTruncateTitle:
    def test_width_counts_cjk_as_two(self):
        assert display_width("中文ab") == 6

    def test_short_text_unchanged(self):
        assert truncate_title("长" * 20, 40) == "长" * 20
        assert truncate_title("a" * 40, 40) == "a" * 40

    def test_cjk_cut_with_ellipsis_within_limit(self):
        result = truncate_title("长" * 30, 40)
        assert result == "长" * 19 + "…"
        assert display_width(result) <= 40

    def test_latin_cut(self):
        assert truncate_title("a" * 50, 40) == "a" * 39 + "…"

    def test_mixed_script_and_emoji(self):
        result = truncate_title("今天去爬山🏔️ hiking with friends all day long", 20)
        assert display_width(result) <= 20
        assert result.endswith("…")

    def test_whitespace_collapsed(self):
        assert truncate_title("  第一行\n\n第二行\t", 40) == "第一行 第二行"

    def test_default_uses_setting(self):
        with patch.object(title_mod.settings, "TITLE_MAX_CHARS", 10):
            result = truncate_title("长" * 30)
        assert result == "长" * 9 + "…"


class TestResolveTitle:
    @pytest.mark.asyncio
    async def test_native_title_kept(self):
        with patch.object(title_mod, "summarize_title", AsyncMock()) as summarize:
            assert await resolve_title("原生标题", "正文" * 100, fallback="fb") == "原生标题"
        summarize.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_long_native_title_truncated_without_llm(self):
        with patch.object(title_mod.llm, "is_configured", return_value=True), \
                patch.object(title_mod, "summarize_title", AsyncMock()) as summarize:
            result = await resolve_title("长" * 30, "", fallback="fb")
        assert result == "长" * 19 + "…"
        summarize.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_short_first_line_used_without_llm(self):
        with patch.object(title_mod.llm, "is_configured", return_value=True), \
                patch.object(title_mod, "summarize_title", AsyncMock()) as summarize:
            result = await resolve_title(None, "今天去爬山 #户外\n" + "正文" * 100, fallback="fb")
        assert result == "今天去爬山"
        summarize.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_empty_body_uses_fallback(self):
        assert await resolve_title("", "#a #b", fallback="作者的小红书笔记") == "作者的小红书笔记"
        assert await resolve_title(None, None, fallback="fb") == "fb"

    @pytest.mark.asyncio
    async def test_fallback_is_not_truncated(self):
        result = await resolve_title(None, "#a", fallback="作者的小红书笔记", max_chars=5)
        assert result == "作者的小红书笔记"

    @pytest.mark.asyncio
    async def test_no_llm_truncates(self):
        # conftest leaves the LLM unconfigured
        result = await resolve_title(None, "长" * 100, fallback="fb")
        assert result == "长" * 19 + "…"

    @pytest.mark.asyncio
    async def test_llm_title_used(self):
        with patch.object(title_mod.llm, "is_configured", return_value=True), \
                patch.object(title_mod.llm, "complete", AsyncMock(return_value="「周末爬山记」。")) as complete:
            result = await resolve_title(None, "长" * 100, fallback="fb")
        assert result == "周末爬山记"
        system, user = complete.await_args.args
        assert complete.await_args.kwargs == {
            "max_tokens": 4096, "low_reasoning": True, "model": "gpt-5-nano",
        }
        assert "20 Chinese characters" in system
        assert user == "长" * 100

    @pytest.mark.asyncio
    async def test_llm_uses_title_model(self, monkeypatch):
        from fastfetchbot_shared.services.llm import config as llm_config

        monkeypatch.setattr(llm_config.settings, "LLM_TITLE_MODEL", "fast-lite")
        with patch.object(title_mod.llm, "is_configured", return_value=True) as configured, \
                patch.object(title_mod.llm, "complete", AsyncMock(return_value="标题")) as complete:
            await resolve_title(None, "长" * 100, fallback="fb")
        assert configured.call_args.kwargs == {"model": "fast-lite"}
        assert complete.await_args.kwargs["model"] == "fast-lite"

    @pytest.mark.asyncio
    async def test_llm_label_and_extra_lines_stripped(self):
        with patch.object(title_mod.llm, "is_configured", return_value=True), \
                patch.object(title_mod.llm, "complete", AsyncMock(return_value="标题：周末爬山\n解释：...")):
            assert await resolve_title(None, "长" * 100, fallback="fb") == "周末爬山"

    @pytest.mark.asyncio
    async def test_llm_overlong_answer_truncated(self):
        with patch.object(title_mod.llm, "is_configured", return_value=True), \
                patch.object(title_mod.llm, "complete", AsyncMock(return_value="很" * 50)):
            result = await resolve_title(None, "长" * 100, fallback="fb")
        assert result == "很" * 19 + "…"

    @pytest.mark.asyncio
    async def test_llm_failure_falls_back_to_truncation(self):
        with patch.object(title_mod.llm, "is_configured", return_value=True), \
                patch.object(title_mod.llm, "complete", AsyncMock(side_effect=ExternalServiceError("timeout"))):
            result = await resolve_title(None, "长" * 100, fallback="fb")
        assert result == "长" * 19 + "…"

    @pytest.mark.asyncio
    async def test_llm_unusable_answer_falls_back(self):
        with patch.object(title_mod.llm, "is_configured", return_value=True), \
                patch.object(title_mod.llm, "complete", AsyncMock(return_value="“”")):
            result = await resolve_title(None, "长" * 100, fallback="fb")
        assert result == "长" * 19 + "…"

    @pytest.mark.asyncio
    async def test_max_chars_setting(self):
        with patch.object(title_mod.settings, "TITLE_MAX_CHARS", 10):
            assert await resolve_title(None, "长" * 15, fallback="fb") == "长" * 9 + "…"
            assert await resolve_title(None, "长" * 10, fallback="fb") == "长" * 10


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("「周末爬山记」。", "周末爬山记"),
        ('"Weekend hike."', "Weekend hike"),
        ("“周末”去爬山", "“周末”去爬山"),
        ("《三体》读后感", "《三体》读后感"),
        ("Title: Weekend hike", "Weekend hike"),
        ("\n\n  周末爬山  \n其他", "周末爬山"),
        ("“”", ""),
    ],
)
def test_clean_llm_title(answer, expected):
    assert title_mod._clean_llm_title(answer) == expected
