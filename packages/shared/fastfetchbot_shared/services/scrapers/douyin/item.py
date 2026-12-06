"""MetadataItem for Douyin (抖音) videos and image posts, source `douyin`."""

import html as html_lib
from typing import Any
from urllib.parse import urlparse

from fastfetchbot_shared.exceptions import ScraperError
from fastfetchbot_shared.models.metadata_item import MediaFile, MessageType, MetadataItem
from fastfetchbot_shared.services.scrapers.config import JINJA2_ENV, settings
from fastfetchbot_shared.utils.logger import logger
from fastfetchbot_shared.utils.parse import get_html_text_length
from .api import fetch_from_share_page, fetch_from_web_api, resolve_aweme_id

short_text_template = JINJA2_ENV.get_template("douyin_short_text.jinja2")
content_template = JINJA2_ENV.get_template("douyin_content.jinja2")

SHORT_TEXT_LIMIT = 500
TITLE_LIMIT = 30


class Douyin(MetadataItem):
    def __init__(self, url: str, data: Any = None, **kwargs):
        self.url = url
        self.id = None
        self.category = "douyin"
        self.message_type = MessageType.SHORT
        self.title = ""
        self.author = ""
        self.author_url = ""
        self.raw_content = ""
        self.text = ""
        self.content = ""
        self.media_files: list[MediaFile] = []
        self.timestamp = None
        self.like_count = None
        self.comment_count = None
        self.share_count = None
        self.collect_count = None
        self.cookie = kwargs.get("cookie") or settings.DOUYIN_COOKIE

    async def get_item(self) -> dict:
        aweme_id = await resolve_aweme_id(self.url)
        item = await self._fetch(aweme_id)
        self._process(normalize_aweme(item), aweme_id)
        return self.to_dict()

    async def _fetch(self, aweme_id: str) -> dict:
        """Share page first; the signed web API only when a cookie is configured."""
        try:
            return await fetch_from_share_page(aweme_id)
        except ScraperError as share_error:
            if not self.cookie:
                raise ScraperError(f"抖音作品获取失败：{share_error}") from share_error
            logger.warning(f"Douyin share page failed, trying web API: {share_error}")
            try:
                return await fetch_from_web_api(aweme_id, self.cookie)
            except ScraperError as web_error:
                raise ScraperError(
                    f"抖音作品获取失败：分享页：{share_error}；网页接口：{web_error}"
                ) from web_error

    def _process(self, post: dict, aweme_id: str) -> None:
        self.id = post["id"] or aweme_id
        self.url = f"https://www.douyin.com/{'note' if post['is_image_post'] else 'video'}/{self.id}"
        self.author = post["author"]
        self.author_url = post["author_url"]
        self.timestamp = post["timestamp"]
        self.like_count, self.comment_count = post["stats"]["like"], post["stats"]["comment"]
        self.share_count, self.collect_count = post["stats"]["share"], post["stats"]["collect"]

        desc = post["desc"]
        first_line = next((line.strip() for line in desc.split("\n") if line.strip()), "")
        title = first_line[:TITLE_LIMIT] + ("…" if len(first_line) > TITLE_LIMIT else "")
        self.title = title or (f"{self.author}的抖音作品" if self.author else "抖音作品")
        # A one-line description is already the title; don't repeat it.
        self.raw_content = "" if desc == self.title else desc

        for media in post["media"]:
            size = {"width": media["width"], "height": media["height"]}
            if media["type"] == "video":
                self.media_files.append(MediaFile(
                    url=media["url"], media_type="video", duration=media["duration"],
                    fallback_urls=media["fallback_urls"] or None, **size,
                ))
                continue
            self.media_files.append(MediaFile(
                url=media["url"], media_type="image",
                fallback_urls=media["fallback_urls"] or None, **size,
            ))
            if media["type"] == "live_photo" and media["video_url"]:
                self.media_files.append(MediaFile(
                    url=media["video_url"], media_type="video", duration=media["duration"],
                    fallback_urls=media["video_fallback_urls"] or None, **size,
                ))
        if not self.media_files:
            raise ScraperError("抖音作品里没有可用的视频或图片")

        data = self.__dict__
        self.text = short_text_template.render(data=data)
        if get_html_text_length(self.text) > SHORT_TEXT_LIMIT:
            self.message_type = MessageType.LONG
        e = html_lib.escape
        body = "".join(f"<p>{e(line)}</p>" for line in self.raw_content.split("\n") if line.strip())
        for media in self.media_files:
            if media.media_type == "image":
                body += f'<p><img src="{e(media.url, quote=True)}" alt=""/></p>'
            else:
                body += f'<p><video src="{e(media.url, quote=True)}" controls="controls"></video></p>'
        self.content = content_template.render(data={**data, "html_body": body})


# ---------------------------------------------------------------------------
# Normalization (share page item and web aweme_detail share this shape)
# ---------------------------------------------------------------------------


def normalize_aweme(item: dict) -> dict:
    """{id, desc, author, author_url, timestamp, stats, is_image_post, media[]}.

    media items: {type: video|image|live_photo, url, fallback_urls, video_url,
    video_fallback_urls, width, height, duration}. `fallback_urls` are the same
    file on other CDN hosts (each URL is signed separately).
    """
    if not isinstance(item, dict):
        raise ScraperError("抖音作品数据结构异常")
    author = _dict(item.get("author"))
    stats = _dict(item.get("statistics"))
    sec_uid = author.get("sec_uid")
    images = item.get("images")
    image_post = _dict(item.get("image_post_info")).get("images")
    if isinstance(images, list) and images:
        media, is_image_post = [_image_media(img) for img in images if isinstance(img, dict)], True
    elif isinstance(image_post, list) and image_post:
        media = [_display_image_media(img) for img in image_post if isinstance(img, dict)]
        is_image_post = True
    else:
        video = _video_media(_dict(item.get("video")))
        media, is_image_post = ([video] if video else []), False
    return {
        "id": str(item.get("aweme_id") or ""),
        "desc": str(item.get("desc") or "").strip(),
        "author": str(author.get("nickname") or ""),
        "author_url": f"https://www.douyin.com/user/{sec_uid}" if sec_uid else "",
        "timestamp": _positive_int(item.get("create_time")),
        "stats": {
            "like": _positive_int(stats.get("digg_count")),
            "comment": _positive_int(stats.get("comment_count")),
            "share": _positive_int(stats.get("share_count")),
            "collect": _positive_int(stats.get("collect_count")),
        },
        "is_image_post": is_image_post,
        "media": [m for m in media if m and m["url"]],
    }


def _image_media(image: dict) -> dict | None:
    """Old `images` format; an entry with `video` is a live photo."""
    urls = _url_candidates(image.get("url_list"))
    live = _video_media(_dict(image.get("video"))) if image.get("video") else None
    if live:
        still = urls or ([live["cover"]] if live.get("cover") else [""])
        return {**live, "type": "live_photo", "url": still[0], "fallback_urls": still[1:],
                "video_url": live["url"], "video_fallback_urls": live["fallback_urls"]}
    return _still(urls, image)


def _display_image_media(image: dict) -> dict | None:
    """New `image_post_info.images[].display_image` format."""
    display = _dict(image.get("display_image"))
    return _still(_url_candidates(display.get("url_list")), display)


def _still(urls: list[str], source: dict) -> dict | None:
    if not urls:
        return None
    return {"type": "image", "url": urls[0], "fallback_urls": urls[1:],
            "video_url": None, "video_fallback_urls": [],
            "width": _positive_int(source.get("width")), "height": _positive_int(source.get("height")),
            "duration": None}


def _video_media(video: dict) -> dict | None:
    """Best watermark-free stream: h264 bit_rate entries by resolution/size, else play_addr."""
    streams = [b for b in video.get("bit_rate") or [] if isinstance(b, dict)]
    h264 = [b for b in streams if not b.get("is_bytevc1")]
    candidates = sorted(
        h264 or streams,
        key=lambda b: (
            (_positive_int(_dict(b.get("play_addr")).get("width")) or 0)
            * (_positive_int(_dict(b.get("play_addr")).get("height")) or 0),
            _positive_int(_dict(b.get("play_addr")).get("data_size")) or 0,
            _positive_int(b.get("bit_rate")) or 0,
        ),
        reverse=True,
    )
    # First ranked rendition with a usable URL; the top-level play_addr is the last resort.
    for play_addr in [*(_dict(b.get("play_addr")) for b in candidates), _dict(video.get("play_addr"))]:
        urls = [u for u in play_addr.get("url_list") or [] if isinstance(u, str) and u]
        if urls:
            break
    if not urls:
        return None
    duration_ms = _positive_int(video.get("duration"))
    urls = list(dict.fromkeys(u.replace("playwm", "play") for u in urls))
    return {
        "type": "video",
        "url": urls[0],
        "fallback_urls": urls[1:],
        "video_url": None,
        "video_fallback_urls": [],
        "width": _positive_int(play_addr.get("width")) or _positive_int(video.get("width")),
        "height": _positive_int(play_addr.get("height")) or _positive_int(video.get("height")),
        "duration": (duration_ms + 500) // 1000 if duration_ms else None,
        "cover": _last(_dict(video.get("cover")).get("url_list")),
    }


def _url_candidates(values) -> list[str]:
    """Image URLs, best first: the last entry (usually jpeg) is primary, then the
    others with hosts other than the primary's first, so a fallback is a different CDN."""
    urls = list(dict.fromkeys(v for v in values or [] if isinstance(v, str) and v)) if isinstance(values, list) else []
    if not urls:
        return []
    primary, rest = urls[-1], urls[:-1]
    host = urlparse(primary).hostname
    return [primary, *sorted(rest, key=lambda u: urlparse(u).hostname == host)]


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _last(values) -> str | None:
    if isinstance(values, list):
        strings = [v for v in values if isinstance(v, str) and v]
        return strings[-1] if strings else None
    return None


def _positive_int(value) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None
