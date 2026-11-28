"""Read the `window.cgiDataNew` object that WeChat article pages embed.

The object tells which kind of post a page is (`item_show_type`) and carries the
content of image posts and text-only posts, which have no `#js_content` DOM.
It is a JavaScript object literal (unquoted keys, single quotes, trailing
commas), so it is parsed with json5 after removing two JS-only constructs.
Approach borrowed from ParseHub (third-party, MIT); implemented independently.
"""

import re
from html import unescape
from typing import Any, Iterable

import json5

from fastfetchbot_shared.utils.logger import logger

PAYLOAD_NAME = "cgiDataNew"

# item_show_type values
ARTICLE = 0
IMAGE_POST = 8
TEXT_POST = 10

_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
_BREAK_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
# Implicit casts such as '0' * 1 are not valid JSON5 values.
_IMPLICIT_INT_RE = re.compile(r"('[^'\n]*'|\"[^\"\n]*\")\s*\*\s*1(?![.\d])")
# The object ends with "};" and is followed by try/catch and IIFE code.
_OBJECT_END_RE = re.compile(r"}\s*;.*$", re.DOTALL)


def load_cgi_data(scripts: Iterable[str]) -> dict[str, Any] | None:
    """Return the page's cgiDataNew object, or None if it is missing or unreadable.

    `scripts` are the texts of the page's <script> tags, e.g. `tree.xpath("//script/text()")`.
    """
    source = next((s for s in scripts if isinstance(s, str) and PAYLOAD_NAME in s), None)
    if source is None:
        return None
    text = source.split(PAYLOAD_NAME, 1)[1]
    start = text.find("{")
    if start == -1:
        logger.warning(f"WeChat {PAYLOAD_NAME} has no object literal")
        return None
    text = _IMPLICIT_INT_RE.sub(r"\1", text[start:])
    text = _OBJECT_END_RE.sub("}", text, count=1)
    try:
        data = json5.loads(text)
    except ValueError as e:
        logger.warning(f"WeChat {PAYLOAD_NAME} could not be parsed: {e}")
        return None
    return data if isinstance(data, dict) else None


def show_type(data: dict[str, Any]) -> int | None:
    try:
        return int(data.get("item_show_type"))
    except (TypeError, ValueError):
        return None


def to_plain_text(source: Any) -> str:
    """HTML fragment (or plain text) -> plain text with line breaks kept."""
    if not isinstance(source, str) or not source:
        return ""
    return unescape(_TAG_RE.sub("", _BREAK_RE.sub("\n", unescape(source)))).strip()


def collect_photos(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Images of an image post: {url, width, height}; original via watermark_info when present."""
    photos = []
    for entry in data.get("picture_page_info_list") or []:
        if not isinstance(entry, dict):
            continue
        original = entry.get("watermark_info") or {}
        url = original.get("cdn_url") or entry.get("cdn_url")
        if not url:
            continue
        photos.append({
            "url": url,
            "width": _positive_int(original.get("width") or entry.get("width")),
            "height": _positive_int(original.get("height") or entry.get("height")),
        })
    return photos


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None
