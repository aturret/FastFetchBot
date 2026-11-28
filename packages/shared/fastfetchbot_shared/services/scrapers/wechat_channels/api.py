"""WeChat Channels (视频号) video lookup through Tencent Yuanbao.

Flow (approach borrowed from ParseHub, third-party, MIT; implemented independently):
1. POST the share link to Yuanbao's `get_parse_result` with a logged-in Yuanbao
   cookie; it returns a Channels preview URL carrying `token` and `eid`.
2. POST those to the Channels web `get_feed_info` API to get the video URL,
   cover, description and author.
Yuanbao's API is internal, so it may change without notice.
"""

import html
import re
import secrets
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import httpx

from fastfetchbot_shared.exceptions import ScraperError

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36"
)
SHARE_URL = "https://weixin.qq.com/sph/{}"
YUANBAO_API = "https://yuanbao.tencent.com/api/weixin/get_parse_result"
FEED_API = "https://channels.weixin.qq.com/finder-preview/api/feed/get_feed_info"
FEED_PAGE = "https://channels.weixin.qq.com/finder-preview/pages/feed"
TIMEOUT = 30.0
YUANBAO_AUTH_ERROR = "20000"

_SHARE_ID_RE = re.compile(
    r"(?:weixin\.qq\.com/sph/(\w+)|channels\.weixin\.qq\.com/finder-preview/pages/sph\?[^#]*?\bid=(\w+))"
)


@dataclass
class ChannelsVideo:
    description: str
    author: str
    video_url: str
    cover_url: str | None


def extract_share_id(url: str) -> str | None:
    match = _SHARE_ID_RE.search(url)
    return (match.group(1) or match.group(2)) if match else None


def _strip_html(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]*>", "", value)).strip()


async def fetch_channels_video(url: str, cookie: str, proxy: str | None = None) -> ChannelsVideo:
    """Resolve a Channels share link to its video. Raises ScraperError with a user-facing reason."""
    share_id = extract_share_id(url)
    if not share_id:
        raise ScraperError(f"不支持的微信视频号链接：{url}")
    try:
        async with httpx.AsyncClient(proxy=proxy, timeout=TIMEOUT) as client:
            parse_data = await _yuanbao_parse(client, SHARE_URL.format(share_id), cookie)
            playable_url = parse_data["playable_url"]
            query = parse_qs(urlparse(playable_url).query)
            token = (query.get("token") or [""])[0]
            export_id = (query.get("eid") or [""])[0]
            if not token or not export_id:
                raise ScraperError("微信视频号解析失败：无法获取视频信息")
            feed_data = await _feed_info(client, token, export_id, playable_url)
    except httpx.HTTPError as e:
        raise ScraperError(f"微信视频号请求失败：{type(e).__name__}") from e

    feed_info = feed_data.get("feedInfo") or {}
    video_url = (
        (feed_info.get("h264VideoInfo") or {}).get("videoUrl")
        or feed_info.get("videoUrl")
        or (feed_info.get("h265VideoInfo") or {}).get("videoUrl")
    )
    if not video_url:
        raise ScraperError("微信视频号解析失败：暂不支持该类型")
    author_info = feed_data.get("authorInfo") or {}
    return ChannelsVideo(
        description=feed_info.get("description") or parse_data.get("desc") or "",
        author=author_info.get("nickname") or parse_data.get("author") or "",
        video_url=video_url,
        cover_url=feed_info.get("coverUrl") or parse_data.get("cover_url") or None,
    )


async def _yuanbao_parse(client: httpx.AsyncClient, share_url: str, cookie: str) -> dict:
    resp = await client.post(
        YUANBAO_API,
        json={"type": "video_channel_url", "url": share_url, "scene": 1},
        headers={
            "content-type": "application/json",
            "User-Agent": USER_AGENT,
            "origin": "https://yuanbao.tencent.com",
            "referer": "https://yuanbao.tencent.com/",
            "cookie": cookie,
        },
    )
    if resp.status_code == 401:
        raise ScraperError("微信视频号解析失败：元宝 Cookie 无效或已过期")
    if not resp.is_success:
        raise ScraperError(f"微信视频号解析失败：元宝接口返回 HTTP {resp.status_code}")
    result = _json_object(resp, "元宝接口")
    error = result.get("error")
    if error:
        code = str(error.get("code")) if isinstance(error, dict) else ""
        if code == YUANBAO_AUTH_ERROR:
            raise ScraperError("微信视频号解析失败：元宝 Cookie 无效或已过期")
        message = error.get("message") if isinstance(error, dict) else error
        raise ScraperError(f"微信视频号解析失败：{message or error}")
    if result.get("code") != 0:
        raise ScraperError(f"微信视频号解析失败：{result.get('message') or '元宝接口返回错误'}")
    data = result.get("data")
    if not isinstance(data, dict) or not data.get("wx_export_id") or not data.get("playable_url"):
        raise ScraperError("微信视频号视频不存在或已删除")
    return data


async def _feed_info(client: httpx.AsyncClient, token: str, export_id: str, referer: str) -> dict:
    rid = f"{int(time.time()):x}-{secrets.token_hex(4)}"
    resp = await client.post(
        FEED_API,
        params={"_rid": rid, "_pageUrl": FEED_PAGE},
        json={"baseReq": {"generalToken": token}, "exportId": export_id},
        headers={
            "content-type": "application/json",
            "User-Agent": USER_AGENT,
            "origin": "https://channels.weixin.qq.com",
            "referer": referer,
        },
    )
    # The feed API answers successful requests with 201, so accept any 2xx.
    if not resp.is_success:
        raise ScraperError(f"微信视频号解析失败：视频号接口返回 HTTP {resp.status_code}")
    result = _json_object(resp, "视频号接口")
    if result.get("errCode") != 0:
        raise ScraperError(f"微信视频号解析失败：{result.get('errMsg') or '视频号接口返回错误'}")
    data = result.get("data")
    if not isinstance(data, dict):
        raise ScraperError("微信视频号解析失败：视频号接口数据结构异常")
    err = data.get("errMsg")
    if isinstance(err, dict):
        text = " ".join(_strip_html(str(err.get(k) or "")) for k in ("title", "content")).strip()
        if text:
            raise ScraperError(f"微信视频号解析失败：{text}")
    return data


def _json_object(resp: httpx.Response, what: str) -> dict:
    try:
        data = resp.json()
    except ValueError as e:
        raise ScraperError(f"微信视频号解析失败：{what}返回的不是 JSON") from e
    if not isinstance(data, dict):
        raise ScraperError(f"微信视频号解析失败：{what}数据结构异常")
    return data
