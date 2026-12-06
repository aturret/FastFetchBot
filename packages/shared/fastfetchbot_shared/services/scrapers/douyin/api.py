"""Fetch a Douyin post (aweme) as a raw item dict.

Two sources, tried in order:
1. The public share page (iesdouyin.com/share/...), which embeds the item in
   `window._ROUTER_DATA`. No login and no signing.
2. The web detail API (aweme/v1/web/aweme/detail), signed with `a_bogus` and the
   secsdk web signature, using a logged-in Douyin cookie (DOUYIN_COOKIE).
   Approach and signing ported from ParseHub (third-party, MIT).
ParseHub's mobile-app path (fake device registration) is intentionally not ported.
"""

import asyncio
import hashlib
import json
import re
import time
from urllib.parse import quote, urlparse

import httpx

from fastfetchbot_shared.exceptions import ScraperError
from .abogus import ABogus

MOBILE_USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1"
)
DESKTOP_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
SHARE_PAGE = "https://www.iesdouyin.com/share/{kind}/{aweme_id}/"
WEB_DETAIL_API = "https://www.douyin.com/aweme/v1/web/aweme/detail/"
WEB_SIGN_SALT = "A96D855A08C0A9707F8BEF0D9A527E4E"
WEB_SIGN_UIFID_COOKIES = ("uifid", "uifid_temp", "uifidtemp", "UIFID", "UIFID_TEMP", "UIFIDTEMP")
SHORT_LINK_HOSTS = ("v.douyin.com",)
TIMEOUT = 15.0
# The share page intermittently serves a shell without the post data; retry it.
SHARE_PAGE_ROUNDS = 3
SHARE_PAGE_RETRY_DELAY = 0.5

_AWEME_ID_PATTERNS = (
    re.compile(r"/(?:share/)?(?:video|note|slides)/(\d+)"),
    re.compile(r"[?&]modal_id=(\d+)"),
    re.compile(r"[?&]vid=(\d+)"),
)
_ROUTER_DATA_RE = re.compile(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", re.S)


def extract_aweme_id(url: str) -> str | None:
    for pattern in _AWEME_ID_PATTERNS:
        match = pattern.search(url)
        if match:
            return match.group(1)
    return None


async def resolve_aweme_id(url: str) -> str:
    """Aweme ID from a Douyin link; v.douyin.com short links are expanded first."""
    if "://" not in url:
        url = "https://" + url
    host = (urlparse(url).hostname or "").lower()
    if host in SHORT_LINK_HOSTS:
        try:
            async with httpx.AsyncClient(
                follow_redirects=True, timeout=TIMEOUT, headers={"User-Agent": MOBILE_USER_AGENT}
            ) as client:
                url = str((await client.get(url)).url)
        except httpx.HTTPError as e:
            raise ScraperError(f"抖音短链展开失败：{type(e).__name__}") from e
    aweme_id = extract_aweme_id(url)
    if not aweme_id:
        raise ScraperError(f"不是抖音作品链接：{url}")
    return aweme_id


# ---------------------------------------------------------------------------
# Share page
# ---------------------------------------------------------------------------


class SharePageNotReady(ScraperError):
    """The share page came back without the post data (an intermittent empty shell)."""


async def fetch_from_share_page(aweme_id: str) -> dict:
    """Item dict from the public share page. Raises ScraperError.

    Both the video and note pages carry the post; they are tried in turn, and
    rounds are repeated only while the page is an empty shell.
    """
    errors: list[str] = []
    async with httpx.AsyncClient(
        follow_redirects=True, timeout=TIMEOUT,
        headers={"User-Agent": MOBILE_USER_AGENT, "Referer": "https://www.douyin.com/"},
    ) as client:
        for round_no in range(SHARE_PAGE_ROUNDS):
            if round_no:
                await asyncio.sleep(SHARE_PAGE_RETRY_DELAY)
            errors.clear()
            retry = False
            for kind in ("video", "note"):
                try:
                    resp = await client.get(SHARE_PAGE.format(kind=kind, aweme_id=aweme_id))
                except httpx.HTTPError as e:
                    errors.append(f"{kind}: 请求失败 {type(e).__name__}")
                    continue
                if not resp.is_success:
                    errors.append(f"{kind}: HTTP {resp.status_code}")
                    continue
                try:
                    return parse_share_page(resp.text)
                except SharePageNotReady as e:
                    errors.append(f"{kind}: {e}")
                    retry = True
                except ScraperError as e:
                    errors.append(f"{kind}: {e}")
            if not retry:
                break
    raise ScraperError("抖音分享页获取失败：" + "；".join(errors))


def parse_share_page(html: str) -> dict:
    match = _ROUTER_DATA_RE.search(html)
    if not match:
        raise ScraperError("页面里没有作品数据")
    try:
        router = json.loads(match.group(1))
    except ValueError as e:
        raise ScraperError("作品数据不是合法的 JSON") from e
    loader = router.get("loaderData") if isinstance(router, dict) else None
    if not isinstance(loader, dict):
        raise ScraperError("作品数据结构异常")
    pages = [page for page in loader.values() if isinstance(page, dict)]
    for page in pages:
        info = page.get("videoInfoRes")
        if not isinstance(info, dict):
            continue
        items = info.get("item_list") or []
        if not isinstance(items, list):
            raise ScraperError("作品数据结构异常")
        if items and isinstance(items[0], dict) and items[0]:
            return items[0]
        raise ScraperError(_filter_reason(info.get("filter_list")) or "作品不存在或不可见")
    if pages:
        # e.g. {"ua": ..., "isSpider": ..., "webId": ...} without videoInfoRes
        raise SharePageNotReady("页面暂时没有返回作品数据")
    raise ScraperError("作品数据结构异常")


def _filter_reason(filters) -> str | None:
    if isinstance(filters, list) and filters and isinstance(filters[0], dict):
        f = filters[0]
        reason = " ".join(str(f.get(k)) for k in ("filter_reason", "detail_msg", "notice") if f.get(k))
        return reason or None
    return None


# ---------------------------------------------------------------------------
# Web detail API (signed, needs cookie)
# ---------------------------------------------------------------------------


def parse_cookie(cookie: str) -> dict[str, str]:
    pairs = (part.strip().partition("=") for part in (cookie or "").split(";"))
    return {key: value for key, _, value in pairs if key and value}


def _signed_query(params: dict[str, str], cookie: dict[str, str]) -> tuple[str, dict[str, str]]:
    uifid = next((value for name in WEB_SIGN_UIFID_COOKIES if (value := cookie.get(name))), None)
    if not uifid:
        raise ScraperError("抖音 Cookie 缺少 UIFID_TEMP，无法生成网页签名")
    pairs = [*params.items(), ("a_bogus", ABogus().get_value(params))]
    if verify_fp := cookie.get("s_v_web_id"):
        pairs += [("verifyFp", verify_fp), ("fp", verify_fp)]
    timestamp = str(int(time.time()))
    pairs += [("uifid", uifid), ("timestamp", timestamp)]
    query = "&".join(f"{quote(k, safe='*-._')}={quote(str(v), safe='*-._')}" for k, v in pairs)
    signature = hashlib.md5(f"{uifid}_{timestamp}_{WEB_SIGN_SALT}_{query}".encode()).hexdigest()
    headers = {"uifid": uifid, "x-secsdk-web-signature": signature, "x-secsdk-web-expire": timestamp}
    return f"{query}&x-secsdk-web-signature={signature}", headers


def _web_params(aweme_id: str) -> dict[str, str]:
    return {
        "device_platform": "webapp", "aid": "6383", "channel": "channel_pc_web",
        "pc_client_type": "1", "version_code": "290100", "version_name": "29.1.0",
        "cookie_enabled": "true", "screen_width": "1920", "screen_height": "1080",
        "browser_language": "zh-CN", "browser_platform": "Win32", "browser_name": "Chrome",
        "browser_version": "130.0.0.0", "browser_online": "true", "engine_name": "Blink",
        "engine_version": "130.0.0.0", "os_name": "Windows", "os_version": "10",
        "cpu_core_num": "12", "device_memory": "8", "platform": "PC", "downlink": "10",
        "effective_type": "4g", "aweme_id": aweme_id,
    }


async def fetch_from_web_api(aweme_id: str, cookie: str) -> dict:
    """Item dict from the signed web detail API. Raises ScraperError."""
    cookies = parse_cookie(cookie)
    query, sign_headers = _signed_query(_web_params(aweme_id), cookies)
    headers = {
        "User-Agent": DESKTOP_USER_AGENT,
        "Referer": "https://www.douyin.com/",
        "Accept-Language": "zh-CN,zh;q=0.9",
        **sign_headers,
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, cookies=cookies) as client:
            resp = await client.get(f"{WEB_DETAIL_API}?{query}", headers=headers)
    except httpx.HTTPError as e:
        raise ScraperError(f"抖音网页接口请求失败：{type(e).__name__}") from e
    if not resp.is_success:
        raise ScraperError(f"抖音网页接口返回 HTTP {resp.status_code}")
    if not resp.content:
        raise ScraperError("抖音网页接口返回空响应（Cookie 可能失效或被限流）")
    try:
        payload = resp.json()
    except ValueError as e:
        raise ScraperError("抖音网页接口返回的不是 JSON") from e
    if not isinstance(payload, dict):
        raise ScraperError("抖音网页接口数据结构异常")
    item = payload.get("aweme_detail")
    if isinstance(item, dict) and item:
        return item
    filter_detail = payload.get("filter_detail")
    reason = _filter_reason([filter_detail]) if isinstance(filter_detail, dict) else None
    raise ScraperError(f"抖音作品不可见：{reason}" if reason else "抖音网页接口没有返回作品详情")
