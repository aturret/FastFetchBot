"""Tests for the Douyin scraper: link handling, share page, signed web API, normalization, item."""

import hashlib
import json
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qsl

import httpx
import pytest

from fastfetchbot_shared.exceptions import ScraperError
from fastfetchbot_shared.models.metadata_item import MessageType
from fastfetchbot_shared.services.scrapers.douyin import (
    Douyin,
    extract_aweme_id,
    normalize_aweme,
    parse_share_page,
    resolve_aweme_id,
)
from fastfetchbot_shared.services.scrapers.douyin import api as dy_api

AWEME_ID = "7300000000000000000"
_RealAsyncClient = httpx.AsyncClient

VIDEO_ITEM = {
    "aweme_id": AWEME_ID,
    "desc": "第一行 <b>标题</b>\n#话题 第二行 & 更多",
    "create_time": 1700000000,
    "author": {"nickname": "作者<i>", "sec_uid": "MS4wLjABAAAA"},
    "statistics": {"digg_count": 10, "comment_count": 2, "share_count": 3, "collect_count": 4},
    "video": {
        "duration": 15499,
        "width": 720, "height": 1280,
        "cover": {"url_list": ["https://p.douyinpic.com/c1.jpeg", "https://p.douyinpic.com/c2.jpeg"]},
        "play_addr": {"url_list": ["https://aweme.snssdk.com/aweme/v1/playwm/?video_id=v0&ratio=720p"],
                      "width": 720, "height": 1280},
        "bit_rate": [
            {"is_bytevc1": 1, "bit_rate": 9, "play_addr": {"url_list": ["https://h265/1080.mp4"], "width": 1080, "height": 1920}},
            {"is_bytevc1": 0, "bit_rate": 5, "play_addr": {"url_list": ["https://h264/720.mp4"], "width": 720, "height": 1280}},
            {"is_bytevc1": 0, "bit_rate": 8, "play_addr": {"url_list": ["https://h264/1080wm.mp4?playwm=1", "https://h264/1080b.mp4"],
                                                           "width": 1080, "height": 1920}},
        ],
    },
}

IMAGE_ITEM = {
    "aweme_id": AWEME_ID,
    "desc": "图文",
    "author": {"nickname": "图文作者"},
    "images": [
        {"url_list": ["https://img/a_small.webp", "https://img/a.jpeg"], "width": 1080, "height": 1440},
        {"url_list": ["https://img/live_cover.jpeg"], "width": 1080, "height": 1920,
         "video": {"duration": 2800, "play_addr": {"url_list": ["https://aweme/playwm/live.mp4"], "width": 1080, "height": 1920}}},
        {"url_list": []},
    ],
}


def _share_html(item=None, filter_list=None, key=f"video_(id)/page") -> str:
    info = {"item_list": [item] if item else [], "filter_list": filter_list or []}
    router = {"loaderData": {"layout": {}, key: {"videoInfoRes": info}}}
    return f"<html><script>window._ROUTER_DATA = {json.dumps(router, ensure_ascii=False)}</script></html>"


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------


class TestLinks:
    @pytest.mark.parametrize("url, expected", [
        (f"https://www.douyin.com/video/{AWEME_ID}", AWEME_ID),
        (f"https://www.douyin.com/note/{AWEME_ID}?x=1", AWEME_ID),
        (f"https://www.iesdouyin.com/share/video/{AWEME_ID}/?region=CN", AWEME_ID),
        (f"https://www.iesdouyin.com/share/slides/{AWEME_ID}/", AWEME_ID),
        (f"https://www.douyin.com/jingxuan?modal_id={AWEME_ID}", AWEME_ID),
        ("https://www.douyin.com/user/abc", None),
    ])
    def test_extract_aweme_id(self, url, expected):
        assert extract_aweme_id(url) == expected

    @pytest.mark.asyncio
    async def test_short_link_is_expanded(self):
        def handler(request):
            if request.url.host == "v.douyin.com":
                return httpx.Response(302, headers={"Location": f"https://www.iesdouyin.com/share/video/{AWEME_ID}/?from=web"})
            return httpx.Response(200, text="ok")

        transport = httpx.MockTransport(handler)
        with patch.object(dy_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            assert await resolve_aweme_id("https://v.douyin.com/iAbC123/") == AWEME_ID

    @pytest.mark.asyncio
    async def test_non_post_link(self):
        with pytest.raises(ScraperError, match="不是抖音作品链接"):
            await resolve_aweme_id("https://www.douyin.com/user/abc")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("url", [
        "https://v.douyin.com/iAbC123/",
        "https://v.douyin.com/-CSZjss0paU/",  # short codes may start with "-"
        f"https://www.douyin.com/video/{AWEME_ID}",
        f"https://www.douyin.com/note/{AWEME_ID}",
        f"https://www.iesdouyin.com/share/video/{AWEME_ID}/",
    ])
    async def test_routing(self, url):
        from fastfetchbot_shared.utils.parse import get_url_metadata

        meta = (await get_url_metadata(url)).to_dict()
        assert (meta["source"], meta["content_type"]) == ("douyin", "social_media")


    @pytest.mark.asyncio
    @pytest.mark.parametrize("url", [
        f"https://www.douyin.com/jingxuan?modal_id={AWEME_ID}",
        f"https://douyin.com/discover?modal_id={AWEME_ID}&from=x",
        f"https://www.douyin.com/user/abc?modal_id={AWEME_ID}",
    ])
    async def test_modal_links_route_to_canonical_post(self, url):
        from fastfetchbot_shared.utils.parse import get_url_metadata

        meta = (await get_url_metadata(url)).to_dict()
        assert (meta["source"], meta["content_type"]) == ("douyin", "social_media")
        assert meta["url"] == f"https://www.douyin.com/video/{AWEME_ID}"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("url", [
        "https://www.douyin.com/jingxuan",
        "https://www.douyin.com/jingxuan?modal_id=abc",
    ])
    async def test_non_post_douyin_pages_are_not_routed(self, url):
        from fastfetchbot_shared.utils.parse import get_url_metadata

        assert (await get_url_metadata(url)).to_dict()["source"] == "unknown"


# ---------------------------------------------------------------------------
# Share page
# ---------------------------------------------------------------------------


class TestSharePage:
    def test_parse_item(self):
        assert parse_share_page(_share_html(VIDEO_ITEM))["aweme_id"] == AWEME_ID

    def test_filter_reason(self):
        html = _share_html(filter_list=[{"filter_reason": "status_self_see", "detail_msg": "作品仅作者可见"}])
        with pytest.raises(ScraperError, match="status_self_see 作品仅作者可见"):
            parse_share_page(html)

    @pytest.mark.parametrize("html, reason", [
        ("<html></html>", "没有作品数据"),
        ("<script>window._ROUTER_DATA = {bad json}</script>", "不是合法的 JSON"),
        ("<script>window._ROUTER_DATA = {\"loaderData\": []}</script>", "数据结构异常"),
        (_share_html(), "作品不存在或不可见"),
        ("<script>window._ROUTER_DATA = " + json.dumps({"loaderData": {"video_(id)/page": {
            "videoInfoRes": {"item_list": {"0": {"aweme_id": "1"}}}}}}) + "</script>", "数据结构异常"),
        ("<script>window._ROUTER_DATA = " + json.dumps({"loaderData": {"video_(id)/page": {
            "videoInfoRes": {"item_list": [{}]}}}}) + "</script>", "作品不存在或不可见"),
    ])
    def test_errors(self, html, reason):
        with pytest.raises(ScraperError, match=reason):
            parse_share_page(html)

    def test_empty_shell_is_not_ready(self):
        shell = {"loaderData": {"video_layout": None,
                                "video_(id)/page": {"ua": "x", "isSpider": False, "webId": "1"}}}
        html = f"<script>window._ROUTER_DATA = {json.dumps(shell)}</script>"
        with pytest.raises(dy_api.SharePageNotReady, match="暂时没有返回作品数据"):
            parse_share_page(html)

    @pytest.mark.asyncio
    async def test_empty_shell_is_retried(self):
        shell = {"loaderData": {"note_(id)/page": {"ua": "x"}}}
        shell_html = f"<script>window._ROUTER_DATA = {json.dumps(shell)}</script>"
        responses = iter([shell_html, shell_html, shell_html, _share_html(IMAGE_ITEM, key="note_(id)/page")])
        transport = httpx.MockTransport(lambda request: httpx.Response(200, text=next(responses)))
        with patch.object(dy_api, "SHARE_PAGE_RETRY_DELAY", 0), \
                patch.object(dy_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            item = await dy_api.fetch_from_share_page(AWEME_ID)
        assert item["desc"] == "图文"

    @pytest.mark.asyncio
    async def test_empty_shell_gives_up_after_rounds(self):
        shell = {"loaderData": {"note_(id)/page": {"ua": "x"}}}
        shell_html = f"<script>window._ROUTER_DATA = {json.dumps(shell)}</script>"
        calls = []

        def handler(request):
            calls.append(1)
            return httpx.Response(200, text=shell_html)

        transport = httpx.MockTransport(handler)
        with patch.object(dy_api, "SHARE_PAGE_RETRY_DELAY", 0), \
                patch.object(dy_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            with pytest.raises(ScraperError, match="暂时没有返回作品数据"):
                await dy_api.fetch_from_share_page(AWEME_ID)
        assert len(calls) == dy_api.SHARE_PAGE_ROUNDS * 2

    @pytest.mark.asyncio
    async def test_hidden_post_is_not_retried(self):
        calls = []

        def handler(request):
            calls.append(1)
            return httpx.Response(200, text=_share_html(filter_list=[{"filter_reason": "deleted"}]))

        transport = httpx.MockTransport(handler)
        with patch.object(dy_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            with pytest.raises(ScraperError, match="deleted"):
                await dy_api.fetch_from_share_page(AWEME_ID)
        assert len(calls) == 2  # video + note, one round only

    @pytest.mark.asyncio
    async def test_falls_back_to_note_page(self):
        seen = []

        def handler(request):
            seen.append(request.url.path)
            if "/share/video/" in request.url.path:
                return httpx.Response(200, text=_share_html())
            return httpx.Response(200, text=_share_html(IMAGE_ITEM, key="note_(id)/page"))

        transport = httpx.MockTransport(handler)
        with patch.object(dy_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            item = await dy_api.fetch_from_share_page(AWEME_ID)
        assert item["desc"] == "图文"
        assert seen == [f"/share/video/{AWEME_ID}/", f"/share/note/{AWEME_ID}/"]

    @pytest.mark.asyncio
    async def test_transport_error_falls_back_to_note_page(self):
        def handler(request):
            if "/share/video/" in request.url.path:
                raise httpx.ReadTimeout("slow", request=request)
            return httpx.Response(200, text=_share_html(IMAGE_ITEM, key="note_(id)/page"))

        transport = httpx.MockTransport(handler)
        with patch.object(dy_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            item = await dy_api.fetch_from_share_page(AWEME_ID)
        assert item["desc"] == "图文"

    @pytest.mark.asyncio
    async def test_transport_errors_on_both_pages_are_reported(self):
        def handler(request):
            if "/share/video/" in request.url.path:
                raise httpx.ReadTimeout("slow", request=request)
            raise httpx.ConnectError("refused", request=request)

        transport = httpx.MockTransport(handler)
        with patch.object(dy_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            with pytest.raises(ScraperError, match="video: 请求失败 ReadTimeout；note: 请求失败 ConnectError"):
                await dy_api.fetch_from_share_page(AWEME_ID)

    @pytest.mark.asyncio
    async def test_both_pages_fail(self):
        transport = httpx.MockTransport(lambda request: httpx.Response(404))
        with patch.object(dy_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            with pytest.raises(ScraperError, match="video: HTTP 404；note: HTTP 404"):
                await dy_api.fetch_from_share_page(AWEME_ID)


# ---------------------------------------------------------------------------
# Signed web API
# ---------------------------------------------------------------------------

COOKIE = "UIFID_TEMP=uif; s_v_web_id=verify_x; sessionid=sid"


class TestWebApi:
    def test_signed_query(self):
        with patch.object(dy_api.time, "time", return_value=1700000000):
            query, headers = dy_api._signed_query({"aweme_id": AWEME_ID}, dy_api.parse_cookie(COOKIE))
        pairs = dict(parse_qsl(query))
        assert pairs["aweme_id"] == AWEME_ID and pairs["a_bogus"]
        assert pairs["verifyFp"] == pairs["fp"] == "verify_x"
        assert (pairs["uifid"], pairs["timestamp"]) == ("uif", "1700000000")
        unsigned = query.rsplit("&x-secsdk-web-signature=", 1)[0]
        expected = hashlib.md5(f"uif_1700000000_{dy_api.WEB_SIGN_SALT}_{unsigned}".encode()).hexdigest()
        assert pairs["x-secsdk-web-signature"] == headers["x-secsdk-web-signature"] == expected
        assert headers["uifid"] == "uif" and headers["x-secsdk-web-expire"] == "1700000000"

    def test_cookie_without_uifid(self):
        with pytest.raises(ScraperError, match="缺少 UIFID_TEMP"):
            dy_api._signed_query({"aweme_id": AWEME_ID}, dy_api.parse_cookie("sessionid=sid"))

    async def _fetch(self, response):
        transport = httpx.MockTransport(lambda request: response)
        with patch.object(dy_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            return await dy_api.fetch_from_web_api(AWEME_ID, COOKIE)

    @pytest.mark.asyncio
    async def test_success(self):
        assert (await self._fetch(httpx.Response(200, json={"aweme_detail": VIDEO_ITEM})))["aweme_id"] == AWEME_ID

    @pytest.mark.asyncio
    @pytest.mark.parametrize("response, reason", [
        (httpx.Response(403), "HTTP 403"),
        (httpx.Response(200, content=b""), "返回空响应"),
        (httpx.Response(200, content=b"<html>"), "不是 JSON"),
        (httpx.Response(200, json=[1]), "数据结构异常"),
        (httpx.Response(200, json={"aweme_detail": None, "filter_detail": {"filter_reason": "deleted", "notice": "作品已删除"}}),
         "作品不可见：deleted 作品已删除"),
        (httpx.Response(200, json={"aweme_detail": None}), "没有返回作品详情"),
    ])
    async def test_errors(self, response, reason):
        with pytest.raises(ScraperError, match=reason):
            await self._fetch(response)


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


class TestNormalize:
    def test_video_prefers_best_h264_without_watermark(self):
        post = normalize_aweme(VIDEO_ITEM)
        assert post["is_image_post"] is False
        [video] = post["media"]
        assert video["url"] == "https://h264/1080wm.mp4?play=1"  # best h264, playwm -> play
        assert (video["width"], video["height"], video["duration"]) == (1080, 1920, 15)
        assert post["author_url"] == "https://www.douyin.com/user/MS4wLjABAAAA"
        assert post["timestamp"] == 1700000000
        assert post["stats"] == {"like": 10, "comment": 2, "share": 3, "collect": 4}

    def test_video_without_bit_rate_uses_play_addr(self):
        item = {**VIDEO_ITEM, "video": {**VIDEO_ITEM["video"], "bit_rate": []}}
        [video] = normalize_aweme(item)["media"]
        assert video["url"] == "https://aweme.snssdk.com/aweme/v1/play/?video_id=v0&ratio=720p"
        assert (video["width"], video["height"]) == (720, 1280)

    def test_skips_ranked_rendition_without_urls(self):
        streams = [
            {"is_bytevc1": 0, "bit_rate": 9, "play_addr": {"url_list": [], "width": 1080, "height": 1920}},
            *VIDEO_ITEM["video"]["bit_rate"][:2],
        ]
        item = {**VIDEO_ITEM, "video": {**VIDEO_ITEM["video"], "bit_rate": streams}}
        [video] = normalize_aweme(item)["media"]
        assert video["url"] == "https://h264/720.mp4"
        assert (video["width"], video["height"]) == (720, 1280)

    def test_only_h265_streams_are_still_used(self):
        item = {**VIDEO_ITEM, "video": {"bit_rate": [VIDEO_ITEM["video"]["bit_rate"][0]]}}
        assert normalize_aweme(item)["media"][0]["url"] == "https://h265/1080.mp4"

    def test_image_post_with_live_photo(self):
        post = normalize_aweme(IMAGE_ITEM)
        assert post["is_image_post"] is True
        assert [(m["type"], m["url"], m["video_url"]) for m in post["media"]] == [
            ("image", "https://img/a.jpeg", None),
            ("live_photo", "https://img/live_cover.jpeg", "https://aweme/play/live.mp4"),
        ]
        assert post["media"][1]["duration"] == 3

    def test_image_post_info_format(self):
        item = {"aweme_id": AWEME_ID, "image_post_info": {"images": [
            {"display_image": {"url_list": ["https://img/x1", "https://img/x2"], "width": 10, "height": 20}},
            {"display_image": {}},
        ]}}
        post = normalize_aweme(item)
        assert [(m["url"], m["width"], m["height"]) for m in post["media"]] == [("https://img/x2", 10, 20)]

    def test_fallback_urls_prefer_other_cdn_hosts(self):
        item = {"aweme_id": AWEME_ID, "images": [{"url_list": [
            "https://p26-sign.douyinpic.com/a.webp?s=1",
            "https://p5-sign.douyinpic.com/a.webp?s=2",
            "https://p11-sign.douyinpic.com/a.webp?s=3",
            "https://p26-sign.douyinpic.com/a.jpeg?s=4",
        ]}]}
        [image] = normalize_aweme(item)["media"]
        assert image["url"] == "https://p26-sign.douyinpic.com/a.jpeg?s=4"
        assert image["fallback_urls"] == [
            "https://p5-sign.douyinpic.com/a.webp?s=2",
            "https://p11-sign.douyinpic.com/a.webp?s=3",
            "https://p26-sign.douyinpic.com/a.webp?s=1",
        ]

    def test_video_and_live_photo_fallback_urls(self):
        [video] = normalize_aweme(VIDEO_ITEM)["media"]
        assert video["fallback_urls"] == ["https://h264/1080b.mp4"]
        image, live = normalize_aweme(IMAGE_ITEM)["media"]
        assert image["fallback_urls"] == ["https://img/a_small.webp"]
        assert live["fallback_urls"] == [] and live["video_fallback_urls"] == []

    @pytest.mark.asyncio
    async def test_item_media_files_carry_fallback_urls(self):
        p1, p2, p3 = _patches(share=AsyncMock(return_value=IMAGE_ITEM))
        with p1, p2, p3:
            result = await Douyin(url=f"https://www.douyin.com/note/{AWEME_ID}").get_item()
        first, cover, live = result["media_files"]
        assert first["fallback_urls"] == ["https://img/a_small.webp"]
        assert "fallback_urls" not in cover and "fallback_urls" not in live

    def test_malformed_fields_are_ignored(self):
        post = normalize_aweme({"aweme_id": AWEME_ID, "author": "x", "statistics": [], "video": "x", "images": "x"})
        assert post["media"] == [] and post["author"] == ""
        with pytest.raises(ScraperError):
            normalize_aweme(["not", "a", "dict"])


# ---------------------------------------------------------------------------
# Douyin item
# ---------------------------------------------------------------------------

ITEM_MOD = "fastfetchbot_shared.services.scrapers.douyin.item"


def _patches(share=None, web=None):
    return (
        patch(f"{ITEM_MOD}.resolve_aweme_id", AsyncMock(return_value=AWEME_ID)),
        patch(f"{ITEM_MOD}.fetch_from_share_page", share or AsyncMock(return_value=VIDEO_ITEM)),
        patch(f"{ITEM_MOD}.fetch_from_web_api", web or AsyncMock(return_value=VIDEO_ITEM)),
    )


class TestDouyinItem:
    @pytest.mark.asyncio
    async def test_video_item(self):
        p1, p2, p3 = _patches()
        with p1, p2, p3 as web:
            result = await Douyin(url="https://v.douyin.com/x/", cookie=None).get_item()
        web.assert_not_called()
        assert result["category"] == "douyin"
        assert result["url"] == f"https://www.douyin.com/video/{AWEME_ID}"
        assert result["title"] == "第一行 <b>标题</b>"
        assert result["author"] == "作者<i>"
        assert result["timestamp"] == 1700000000
        assert [(m["media_type"], m["width"], m["height"], m["duration"]) for m in result["media_files"]] == [
            ("video", 1080, 1920, 15)]
        assert result["message_type"] == MessageType.SHORT
        for field in ("text", "content"):
            assert "<b>标题</b>" not in result[field] and "<i>" not in result[field]
        assert "第一行 &lt;b&gt;标题&lt;/b&gt;" in result["text"]
        assert "作者&lt;i&gt;</a>\n第一行 &lt;b&gt;" in result["text"]  # description starts on a new line
        assert "点赞：10 评论：2 分享：3 收藏：4" in result["content"]

    @pytest.mark.asyncio
    async def test_image_item_with_live_photo(self):
        p1, p2, p3 = _patches(share=AsyncMock(return_value=IMAGE_ITEM))
        with p1, p2, p3:
            result = await Douyin(url="u", cookie=None).get_item()
        assert result["url"] == f"https://www.douyin.com/note/{AWEME_ID}"
        assert [m["media_type"] for m in result["media_files"]] == ["image", "image", "video"]
        assert result["title"] == "图文"
        assert result["text"].count("图文") == 2  # title + author name, body not repeated

    @pytest.mark.asyncio
    async def test_share_page_failure_without_cookie(self):
        from fastfetchbot_shared.services.scrapers.config import settings

        p1, p2, p3 = _patches(share=AsyncMock(side_effect=ScraperError("作品不存在或不可见")))
        # cookie=None falls back to settings.DOUYIN_COOKIE; pin it so a configured env can't leak in.
        with p1, p2, p3 as web, patch.object(settings, "DOUYIN_COOKIE", None):
            with pytest.raises(ScraperError, match="抖音作品获取失败：作品不存在或不可见"):
                await Douyin(url="u", cookie=None).get_item()
        web.assert_not_called()

    @pytest.mark.asyncio
    async def test_share_page_failure_falls_back_to_web_api(self):
        p1, p2, p3 = _patches(share=AsyncMock(side_effect=ScraperError("分享页失败")))
        with p1, p2, p3 as web:
            result = await Douyin(url="u", cookie=COOKIE).get_item()
        web.assert_awaited_once_with(AWEME_ID, COOKIE)
        assert result["title"] == "第一行 <b>标题</b>"

    @pytest.mark.asyncio
    async def test_both_sources_fail(self):
        p1, p2, p3 = _patches(share=AsyncMock(side_effect=ScraperError("A")),
                              web=AsyncMock(side_effect=ScraperError("B")))
        with p1, p2, p3:
            with pytest.raises(ScraperError, match="分享页：A；网页接口：B"):
                await Douyin(url="u", cookie=COOKIE).get_item()

    @pytest.mark.asyncio
    async def test_hashtags_are_dropped_from_title(self):
        item = {**VIDEO_ITEM, "desc": "今天去爬山 #旅行 #vlog"}
        p1, p2, p3 = _patches(share=AsyncMock(return_value=item))
        with p1, p2, p3:
            result = await Douyin(url="u", cookie=None).get_item()
        assert result["title"] == "今天去爬山"
        assert "今天去爬山 #旅行 #vlog" in result["text"]  # hashtags kept in the body
        assert "<p>今天去爬山 #旅行 #vlog</p>" in result["content"]

    @pytest.mark.asyncio
    async def test_no_media(self):
        p1, p2, p3 = _patches(share=AsyncMock(return_value={"aweme_id": AWEME_ID, "desc": "x"}))
        with p1, p2, p3:
            with pytest.raises(ScraperError, match="没有可用的视频或图片"):
                await Douyin(url="u", cookie=None).get_item()

    @pytest.mark.asyncio
    async def test_cookie_from_settings(self):
        from fastfetchbot_shared.services.scrapers.config import settings

        with patch.object(settings, "DOUYIN_COOKIE", "from_env=1"):
            assert Douyin(url="u").cookie == "from_env=1"
