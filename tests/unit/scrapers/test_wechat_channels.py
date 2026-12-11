"""Tests for the WeChat Channels (视频号) scraper: Yuanbao lookup, feed info, item output, routing."""

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from fastfetchbot_shared.exceptions import ScraperError
from fastfetchbot_shared.models.metadata_item import MessageType
from fastfetchbot_shared.services.scrapers.wechat_channels import api as ch_api
from fastfetchbot_shared.services.scrapers.wechat_channels import (
    ChannelsVideo,
    WechatChannels,
    extract_share_id,
    fetch_channels_video,
)

SHARE = "https://weixin.qq.com/sph/AbC123xy"
PLAYABLE = "https://channels.weixin.qq.com/finder-preview/pages/feed?token=TOK&eid=EID&other=1"
COOKIE = "yb_session=secret"
_RealAsyncClient = httpx.AsyncClient

YUANBAO_OK = {
    "code": 0,
    "data": {"wx_export_id": "EID", "playable_url": PLAYABLE, "desc": "元宝描述", "author": "元宝作者",
             "cover_url": "https://cover/yb.jpg"},
}
FEED_OK = {
    "errCode": 0,
    "data": {
        "feedInfo": {
            "description": "视频描述",
            "coverUrl": "https://cover/feed.jpg",
            "h264VideoInfo": {"videoUrl": "https://video/h264.mp4"},
            "videoUrl": "https://video/default.mp4",
            "h265VideoInfo": {"videoUrl": "https://video/h265.mp4"},
        },
        "authorInfo": {"nickname": "视频号作者"},
    },
}


class FakeServers:
    def __init__(self, yuanbao=None, yuanbao_status=200, feed=None, feed_status=200):
        self.yuanbao = YUANBAO_OK if yuanbao is None else yuanbao
        self.yuanbao_status = yuanbao_status
        self.feed = FEED_OK if feed is None else feed
        self.feed_status = feed_status
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "yuanbao.tencent.com":
            if self.yuanbao == "not-json":
                return httpx.Response(self.yuanbao_status, content=b"<html>")
            return httpx.Response(self.yuanbao_status, json=self.yuanbao)
        return httpx.Response(self.feed_status, json=self.feed)

    async def fetch(self, url=SHARE):
        transport = httpx.MockTransport(self.handler)
        with patch.object(ch_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            return await fetch_channels_video(url, COOKIE)


class TestShareId:
    @pytest.mark.parametrize("url, expected", [
        (SHARE, "AbC123xy"),
        ("https://channels.weixin.qq.com/finder-preview/pages/sph?from=x&id=Zz9_k", "Zz9_k"),
        ("https://weixin.qq.com/other/AbC", None),
        # only the exact `id` key counts
        ("https://channels.weixin.qq.com/finder-preview/pages/sph?tracking-id=WRONG&id=RIGHT", "RIGHT"),
        ("https://channels.weixin.qq.com/finder-preview/pages/sph?tracking-id=WRONG", None),
        ("https://channels.weixin.qq.com/finder-preview/pages/sph?id=bad%20id", None),
        ("weixin.qq.com/sph/NoScheme1", "NoScheme1"),
        ("https://evil.example/sph/AbC", None),
        ("https://channels.weixin.qq.com/finder-preview/pages/feed?id=AbC", None),
    ])
    def test_extract(self, url, expected):
        assert extract_share_id(url) == expected


class TestFetchChannelsVideo:
    @pytest.mark.asyncio
    async def test_happy_path(self):
        servers = FakeServers()
        video = await servers.fetch()
        assert video == ChannelsVideo(
            description="视频描述", author="视频号作者",
            video_url="https://video/h264.mp4", cover_url="https://cover/feed.jpg",
        )
        yb, feed = servers.requests
        assert json.loads(yb.content) == {"type": "video_channel_url", "url": SHARE, "scene": 1}
        assert yb.headers["cookie"] == COOKIE
        assert yb.headers["origin"] == "https://yuanbao.tencent.com"
        assert json.loads(feed.content) == {"baseReq": {"generalToken": "TOK"}, "exportId": "EID"}
        assert feed.url.params["_pageUrl"] == ch_api.FEED_PAGE
        assert "-" in feed.url.params["_rid"]
        assert feed.headers["referer"] == PLAYABLE
        assert "cookie" not in feed.headers  # the Yuanbao cookie stays with Yuanbao

    @pytest.mark.asyncio
    async def test_feed_api_201_is_success(self):
        """The live feed API returns HTTP 201 on success."""
        video = await FakeServers(feed_status=201).fetch()
        assert video.video_url == "https://video/h264.mp4"

    @pytest.mark.asyncio
    async def test_finder_preview_link_uses_share_id(self):
        servers = FakeServers()
        await servers.fetch("https://channels.weixin.qq.com/finder-preview/pages/sph?id=Zz9")
        assert json.loads(servers.requests[0].content)["url"] == "https://weixin.qq.com/sph/Zz9"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("feed_info, expected", [
        ({"videoUrl": "https://video/default.mp4", "h265VideoInfo": {"videoUrl": "https://video/h265.mp4"}},
         "https://video/default.mp4"),
        ({"h265VideoInfo": {"videoUrl": "https://video/h265.mp4"}}, "https://video/h265.mp4"),
    ])
    async def test_codec_fallback(self, feed_info, expected):
        feed = {"errCode": 0, "data": {"feedInfo": feed_info}}
        video = await FakeServers(feed=feed).fetch()
        assert video.video_url == expected
        assert (video.description, video.author, video.cover_url) == ("元宝描述", "元宝作者", "https://cover/yb.jpg")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("servers, reason", [
        (FakeServers(yuanbao_status=401), "元宝 Cookie 无效或已过期"),
        (FakeServers(yuanbao={"error": {"code": 20000, "message": "x"}}), "元宝 Cookie 无效或已过期"),
        (FakeServers(yuanbao={"error": {"code": 1, "message": "请求太频繁"}}), "请求太频繁"),
        (FakeServers(yuanbao={"code": 5, "message": "参数错误"}), "参数错误"),
        (FakeServers(yuanbao_status=500), "元宝接口返回 HTTP 500"),
        (FakeServers(yuanbao="not-json"), "元宝接口返回的不是 JSON"),
        (FakeServers(yuanbao={"code": 0, "data": {"playable_url": PLAYABLE}}), "视频不存在或已删除"),
        (FakeServers(yuanbao={"code": 0, "data": {"wx_export_id": "E", "playable_url": "https://x/?token=T"}}),
         "无法获取视频信息"),
        (FakeServers(feed={"errCode": -1, "errMsg": "feed error"}), "feed error"),
        (FakeServers(feed={"errCode": 0, "data": {"errMsg": {"title": "<b>视频已删除</b>", "content": "作者已删除"}}}),
         "视频已删除 作者已删除"),
        (FakeServers(feed={"errCode": 0, "data": {"feedInfo": {}}}), "暂不支持该类型"),
        (FakeServers(feed={"errCode": 0, "data": []}), "视频号接口数据结构异常"),
        (FakeServers(feed_status=503), "视频号接口返回 HTTP 503"),
        # malformed nested data and wrongly typed values
        (FakeServers(feed={"errCode": 0, "data": {"feedInfo": ["x"]}}), r"数据结构异常（feedInfo）"),
        (FakeServers(feed={"errCode": 0, "data": {"feedInfo": {"videoUrl": "https://v"}, "authorInfo": "x"}}),
         r"数据结构异常（authorInfo）"),
        (FakeServers(feed={"errCode": 0, "data": {"feedInfo": {"h264VideoInfo": "x", "videoUrl": "https://v"}}}),
         r"数据结构异常（h264VideoInfo）"),
        (FakeServers(feed={"errCode": 0, "data": {"feedInfo": {"videoUrl": 123}}}), "视频地址的数据类型异常"),
        (FakeServers(feed={"errCode": 0, "data": {"feedInfo": {"videoUrl": "https://v", "description": {"a": 1}}}}),
         "视频描述的数据类型异常"),
        (FakeServers(feed={"errCode": 0, "data": {"feedInfo": {"videoUrl": "https://v"}, "authorInfo": {"nickname": 5}}}),
         "作者的数据类型异常"),
        (FakeServers(feed={"errCode": 0, "data": {"feedInfo": {"videoUrl": "https://v", "coverUrl": ["c"]}}}),
         "封面地址的数据类型异常"),
        (FakeServers(yuanbao={"code": 0, "data": {"wx_export_id": "E", "playable_url": 42}}),
         r"元宝接口数据结构异常（playable_url）"),
    ])
    async def test_errors(self, servers, reason):
        with pytest.raises(ScraperError, match=reason):
            await servers.fetch()

    @pytest.mark.asyncio
    async def test_empty_values_still_fall_back(self):
        """Empty strings and nulls are missing values, so the next candidate is used."""
        feed = {"errCode": 0, "data": {
            "feedInfo": {"h264VideoInfo": {"videoUrl": ""}, "videoUrl": None,
                         "h265VideoInfo": {"videoUrl": "https://video/h265.mp4"},
                         "description": "", "coverUrl": None},
            "authorInfo": None,
        }}
        video = await FakeServers(feed=feed).fetch()
        assert video == ChannelsVideo(description="元宝描述", author="元宝作者",
                                      video_url="https://video/h265.mp4", cover_url="https://cover/yb.jpg")

    @pytest.mark.asyncio
    async def test_network_error(self):
        def boom(request):
            raise httpx.ConnectTimeout("t")

        transport = httpx.MockTransport(boom)
        with patch.object(ch_api.httpx, "AsyncClient", lambda **kw: _RealAsyncClient(transport=transport, **kw)):
            with pytest.raises(ScraperError, match="微信视频号请求失败：ConnectTimeout"):
                await fetch_channels_video(SHARE, COOKIE)

    @pytest.mark.asyncio
    async def test_unsupported_link(self):
        with pytest.raises(ScraperError, match="不支持的微信视频号链接"):
            await fetch_channels_video("https://weixin.qq.com/x", COOKIE)


FETCH_PATCH = "fastfetchbot_shared.services.scrapers.wechat_channels.item.fetch_channels_video"


class TestWechatChannelsItem:
    @pytest.mark.asyncio
    async def test_item_output(self):
        video = ChannelsVideo(description="第一行 <b>标题</b>\n第二行 & 更多", author="作者<i>",
                              video_url="https://video/a.mp4?x=1&y=2", cover_url="https://cover/c.jpg")
        with patch(FETCH_PATCH, AsyncMock(return_value=video)) as fetch:
            result = await WechatChannels(url=SHARE, cookie=COOKIE).get_item()
        fetch.assert_awaited_once_with(SHARE, COOKIE)
        assert result["category"] == "wechat_channels"
        assert result["title"] == "第一行 <b>标题</b>"
        assert result["author"] == "作者<i>"
        assert [(m["media_type"], m["url"]) for m in result["media_files"]] == [("video", "https://video/a.mp4?x=1&y=2")]
        assert result["message_type"] == MessageType.SHORT
        for field in ("text", "content"):
            assert "<b>标题</b>" not in result[field] and "<i>" not in result[field]
        assert "第一行 &lt;b&gt;标题&lt;/b&gt;" in result["text"]
        assert " - 作者&lt;i&gt;\n第一行 &lt;b&gt;" in result["text"]  # description starts on a new line
        assert 'src="https://video/a.mp4?x=1&amp;y=2"' in result["content"]
        assert '<img src="https://cover/c.jpg"' in result["content"]

    @pytest.mark.asyncio
    async def test_title_fallbacks(self):
        long_desc = "长" * 40
        with patch(FETCH_PATCH, AsyncMock(return_value=ChannelsVideo(long_desc, "作者", "https://v", None))):
            result = await WechatChannels(url=SHARE, cookie=COOKIE).get_item()
        assert result["title"] == "长" * 30 + "…"
        with patch(FETCH_PATCH, AsyncMock(return_value=ChannelsVideo("", "作者", "https://v", None))):
            result = await WechatChannels(url=SHARE, cookie=COOKIE).get_item()
        assert result["title"] == "作者的视频号"

    @pytest.mark.asyncio
    async def test_one_line_description_is_not_repeated(self):
        desc = "梦里能找到小美"
        with patch(FETCH_PATCH, AsyncMock(return_value=ChannelsVideo(desc, "作者", "https://v", None))):
            result = await WechatChannels(url=SHARE, cookie=COOKIE).get_item()
        assert result["title"] == desc
        assert result["text"].count(desc) == 1
        assert result["text"].endswith("</a></b> - 作者")
        assert result["content"].count(desc) == 1  # only the <h2> title

    @pytest.mark.asyncio
    async def test_hashtags_are_dropped_from_title_but_kept_in_body(self):
        desc = "梦里能找到小美 #话题#情感"
        with patch(FETCH_PATCH, AsyncMock(return_value=ChannelsVideo(desc, "作者", "https://v", None))):
            result = await WechatChannels(url=SHARE, cookie=COOKIE).get_item()
        assert result["title"] == "梦里能找到小美"
        assert result["text"].endswith(f" - 作者\n{desc}\n")
        assert result["text"].count(desc) == 1
        assert result["content"].count(desc) == 1  # body paragraph

    @pytest.mark.asyncio
    async def test_truncated_title_keeps_full_description(self):
        desc = "长" * 40
        with patch(FETCH_PATCH, AsyncMock(return_value=ChannelsVideo(desc, "作者", "https://v", None))):
            result = await WechatChannels(url=SHARE, cookie=COOKIE).get_item()
        assert desc in result["text"]

    @pytest.mark.asyncio
    async def test_long_description_is_long_message(self):
        with patch(FETCH_PATCH, AsyncMock(return_value=ChannelsVideo("字" * 600, "a", "https://v", None))):
            result = await WechatChannels(url=SHARE, cookie=COOKIE).get_item()
        assert result["message_type"] == MessageType.LONG

    @pytest.mark.asyncio
    async def test_missing_cookie(self):
        from fastfetchbot_shared.services.scrapers.config import settings

        with patch.object(settings, "WECHAT_CHANNELS_YUANBAO_COOKIE", None), patch(FETCH_PATCH, AsyncMock()) as fetch:
            with pytest.raises(ScraperError, match="WECHAT_CHANNELS_YUANBAO_COOKIE"):
                await WechatChannels(url=SHARE).get_item()
        fetch.assert_not_called()

    @pytest.mark.asyncio
    async def test_cookie_from_settings(self):
        from fastfetchbot_shared.services.scrapers.config import settings

        with patch.object(settings, "WECHAT_CHANNELS_YUANBAO_COOKIE", "from_env=1"), \
                patch(FETCH_PATCH, AsyncMock(return_value=ChannelsVideo("d", "a", "https://v", None))) as fetch:
            await WechatChannels(url=SHARE).get_item()
        assert fetch.call_args.args[1] == "from_env=1"


class TestRouting:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("url", [
        SHARE,
        "https://channels.weixin.qq.com/finder-preview/pages/sph?id=Zz9&from=x",
    ])
    async def test_routes_to_wechat_channels_and_keeps_query(self, url):
        from fastfetchbot_shared.utils.parse import get_url_metadata

        meta = (await get_url_metadata(url)).to_dict()
        assert (meta["source"], meta["content_type"], meta["url"]) == ("wechat_channels", "social_media", url)

    @pytest.mark.asyncio
    async def test_article_links_still_wechat(self):
        from fastfetchbot_shared.utils.parse import get_url_metadata

        meta = (await get_url_metadata("https://mp.weixin.qq.com/s/abc")).to_dict()
        assert meta["source"] == "wechat"
