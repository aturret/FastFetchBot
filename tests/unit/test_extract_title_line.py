"""Tests for extract_title_line: post titles without trailing hashtags."""

import pytest

from fastfetchbot_shared.utils.parse import extract_title_line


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
        ("没有标签的标题", "没有标签的标题"),
    ],
)
def test_extract_title_line(text, expected):
    assert extract_title_line(text, 30) == expected


def test_truncates_after_removing_hashtags():
    assert extract_title_line("长" * 40 + " #话题", 30) == "长" * 30 + "…"
    assert extract_title_line("长" * 30 + " #话题", 30) == "长" * 30
