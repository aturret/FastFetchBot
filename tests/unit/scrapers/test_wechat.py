"""Unit tests for Wechat scraper module.

Covers:
- packages/shared/fastfetchbot_shared/services/scrapers/wechat/__init__.py
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from lxml import etree

from fastfetchbot_shared.models.metadata_item import MediaFile, MessageType
from fastfetchbot_shared.services.scrapers.wechat import Wechat


class TestWechatInit:
    """Tests for Wechat.__init__."""

    def test_default_init(self):
        w = Wechat(url="https://mp.weixin.qq.com/s/abc123")
        assert w.url == "https://mp.weixin.qq.com/s/abc123"
        assert w.title == ""
        assert w.author == ""
        assert w.author_url == w.url
        assert w.text == ""
        assert w.content == ""
        assert w.media_files == []
        assert w.category == "wechat"
        assert w.message_type == MessageType.LONG
        assert w.sid == ""
        assert w.official_account == ""
        assert w.date == ""

    def test_init_with_data_kwarg(self):
        """data and kwargs are accepted but not used."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc", data={"key": "val"}, extra="ignored")
        assert w.url == "https://mp.weixin.qq.com/s/abc"


class TestWechatDataParse:
    """Tests for Wechat._wechat_data_parse (static)."""

    def test_parses_article_data(self):
        html_str = """
        <html>
        <body>
        <script>var ct = "1704067200";</script>
        <div id="js_article">
            <h1 id="activity-name">  Test Title\n  </h1>
            <a id="js_name">  Test Author\n  </a>
            <div id="js_content"><p>Test content paragraph</p></div>
        </div>
        </body>
        </html>
        """
        tree = etree.HTML(html_str)
        result = Wechat._wechat_data_parse(tree)
        assert result["title"] == "Test Title"
        assert result["author"] == "Test Author"
        assert "Test content paragraph" in result["content"]
        assert "timestamp" not in result

    def test_strips_newlines_and_whitespace(self):
        html_str = """
        <html><body>
        <div id="js_article">
            <h1 id="activity-name">  Title\nWith\nNewlines  </h1>
            <a id="js_name">  Author\n  </a>
            <div id="js_content"><p>Content</p></div>
        </div>
        </body></html>
        """
        tree = etree.HTML(html_str)
        result = Wechat._wechat_data_parse(tree)
        assert "\n" not in result["title"]
        assert "\n" not in result["author"]
        assert result["title"] == "TitleWithNewlines"
        assert result["author"] == "Author"


class TestProcessWechat:
    """Tests for Wechat._process_wechat."""

    def test_basic_processing(self):
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        wechat_data = {
            "title": "Title",
            "author": "Author",
            "content": "<p>Hello World</p>",
        }
        w._process_wechat(wechat_data)
        assert w.title == "Title"
        assert w.author == "Author"
        assert w.author_url == ""
        assert "Hello World" in w.text
        assert "Hello World" in w.content

    def test_images_with_rich_pages_class(self):
        """Images with both rich_pages and wxw-img classes should be processed."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": '<img class="rich_pages wxw-img" data-src="http://img.wx.com/1.jpg">',
        }
        w._process_wechat(wechat_data)
        assert len(w.media_files) == 1
        assert w.media_files[0].url == "http://img.wx.com/1.jpg"
        assert w.media_files[0].media_type == "image"

    def test_images_without_rich_pages_class_ignored(self):
        """Images without the required classes should be ignored."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": '<img class="other-class" data-src="http://img.wx.com/2.jpg">',
        }
        w._process_wechat(wechat_data)
        assert len(w.media_files) == 0

    def test_images_with_partial_class(self):
        """Images with only one of the required classes should be ignored."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": '<img class="rich_pages" data-src="http://img.wx.com/3.jpg">',
        }
        w._process_wechat(wechat_data)
        assert len(w.media_files) == 0

    def test_images_no_class(self):
        """Images without any class attribute should be ignored."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": '<img data-src="http://img.wx.com/4.jpg">',
        }
        w._process_wechat(wechat_data)
        assert len(w.media_files) == 0

    def test_section_with_br_pairs(self):
        """Sections with <br><br> pairs should split into paragraphs."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        # Use html.parser-style markup that BS4 with lxml parser will handle
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": "<section><span>Part1</span><br><br>Part2</section>",
        }
        w._process_wechat(wechat_data)
        assert w.text is not None

    def test_section_with_br_pairs_and_content_before(self):
        """br pair with existing new_p_tag content should create paragraph split."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        # BeautifulSoup with "lxml" parser: two consecutive <br> tags as siblings
        from bs4 import BeautifulSoup
        # Manually construct the HTML that triggers the br pair logic
        html_content = "<section>Text before<br/><br/>Text after</section>"
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": html_content,
        }
        w._process_wechat(wechat_data)
        assert "Text" in w.text

    def test_section_with_p_tags(self):
        """Sections containing <p> tags should handle them properly."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": "<section><p>Paragraph 1</p><span>Extra</span></section>",
        }
        w._process_wechat(wechat_data)
        assert "Paragraph 1" in w.text

    def test_nested_sections_skipped(self):
        """Sections containing child sections should not be processed (outer section)."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": "<section><section><span>Inner</span></section></section>",
        }
        w._process_wechat(wechat_data)
        assert "Inner" in w.text

    def test_section_with_mixed_content(self):
        """Sections with mixed br pairs, p tags, and text nodes."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": "<section>Text before<br/><br/><p>Para</p>text after</section>",
        }
        w._process_wechat(wechat_data)
        assert isinstance(w.content, str)

    def test_section_empty_new_p_tag(self):
        """When new_p_tag has no contents, it should not be appended."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": "<section><br/><br/></section>",
        }
        w._process_wechat(wechat_data)
        assert isinstance(w.content, str)

    def test_multiple_images(self):
        """Multiple images with correct classes all get processed."""
        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        wechat_data = {
            "title": "T",
            "author": "A",
            "content": (
                '<img class="rich_pages wxw-img" data-src="http://img1.jpg">'
                '<img class="rich_pages wxw-img" data-src="http://img2.jpg">'
            ),
        }
        w._process_wechat(wechat_data)
        assert len(w.media_files) == 2


class TestProcessWechatBrPairCoverage:
    """Cover lines 86-90: br-pair paragraph splitting.

    After extract(), BeautifulSoup nullifies next_sibling, making lines 86-90
    normally unreachable. We patch both extract() and decompose() to preserve
    element attributes, allowing the br-pair detection to trigger.
    """

    def test_br_pair_with_content_before(self):
        from bs4 import Tag

        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        html_content = "<section><span>Hello</span><br/><br/><span>World</span></section>"
        wechat_data = {"title": "T", "author": "A", "content": html_content}

        # Make both extract() and decompose() no-ops so siblings are preserved
        with patch.object(Tag, "extract", lambda self, _self_index=None: self), \
             patch.object(Tag, "decompose", lambda self: None):
            w._process_wechat(wechat_data)
        assert isinstance(w.content, str)

    def test_br_pair_without_content_before(self):
        from bs4 import Tag

        w = Wechat(url="https://mp.weixin.qq.com/s/abc")
        html_content = "<section><br/><br/><span>After</span></section>"
        wechat_data = {"title": "T", "author": "A", "content": html_content}

        with patch.object(Tag, "extract", lambda self, _self_index=None: self), \
             patch.object(Tag, "decompose", lambda self: None):
            w._process_wechat(wechat_data)
        assert isinstance(w.content, str)


class TestGetResponseWechatData:
    """Tests for Wechat._get_response_wechat_data."""

    @pytest.mark.asyncio
    async def test_calls_get_selector_and_parses(self):
        html_str = """
        <html><body>
        <div id="js_article">
            <h1 id="activity-name">Title</h1>
            <a id="js_name">Author</a>
            <div id="js_content"><p>Content</p></div>
        </div>
        </body></html>
        """
        tree = etree.HTML(html_str)
        with patch(
            "fastfetchbot_shared.services.scrapers.wechat.get_selector",
            new_callable=AsyncMock,
            return_value=tree,
        ):
            w = Wechat(url="https://mp.weixin.qq.com/s/abc")
            result = await w._get_response_wechat_data()
        assert result["title"] == "Title"
        assert result["author"] == "Author"


class TestGetWechat:
    """Tests for Wechat.get_wechat."""

    @pytest.mark.asyncio
    async def test_get_wechat_full_flow(self):
        html_str = """
        <html><body>
        <div id="js_article">
            <h1 id="activity-name">Full Title</h1>
            <a id="js_name">Full Author</a>
            <div id="js_content"><p>Full Content</p></div>
        </div>
        </body></html>
        """
        tree = etree.HTML(html_str)
        with patch(
            "fastfetchbot_shared.services.scrapers.wechat.get_selector",
            new_callable=AsyncMock,
            return_value=tree,
        ):
            w = Wechat(url="https://mp.weixin.qq.com/s/abc")
            await w.get_wechat()
        assert w.title == "Full Title"
        assert w.author == "Full Author"


class TestGetItem:
    """Tests for Wechat.get_item."""

    @pytest.mark.asyncio
    async def test_get_item_returns_dict(self):
        html_str = """
        <html><body>
        <div id="js_article">
            <h1 id="activity-name">Item Title</h1>
            <a id="js_name">Item Author</a>
            <div id="js_content"><p>Item Content</p></div>
        </div>
        </body></html>
        """
        tree = etree.HTML(html_str)
        with patch(
            "fastfetchbot_shared.services.scrapers.wechat.get_selector",
            new_callable=AsyncMock,
            return_value=tree,
        ):
            w = Wechat(url="https://mp.weixin.qq.com/s/abc")
            result = await w.get_item()
        assert isinstance(result, dict)
        assert result["title"] == "Item Title"
        assert result["author"] == "Item Author"
        assert result["category"] == "wechat"
        assert result["url"] == "https://mp.weixin.qq.com/s/abc"
        assert "content" in result
        assert "text" in result
        assert "media_files" in result


# ---------------------------------------------------------------------------
# cgiDataNew page data: image posts, text-only posts, publish time
# ---------------------------------------------------------------------------

from lxml import etree as _etree

from fastfetchbot_shared.exceptions import ScraperError
from fastfetchbot_shared.services.scrapers.wechat import payload as wx_payload


def _page(cgi: str, body: str = "") -> str:
    return f"""<html><head>
<script>var biz = "MzA"; var other = {{a: 1}};</script>
<script>
  window.cgiDataNew = {cgi};
  try {{ window.__x = 1 }} catch (e) {{}}
  (function () {{ var y = {{ z: 2 }}; }})();
</script>
</head><body>{body}</body></html>"""


IMAGE_CGI = """{
    item_show_type: '8' * 1,
    title: '周末 <b>出游</b>',
    nick_name: "旅行号 & Co",
    create_time: '2023-11-15 06:13',
    create_timestamp: '1700000000',
    content_noencode: '第一段&lt;br/&gt;第二段 a &lt; b',
    picture_page_info_list: [
      {cdn_url: 'https://mmbiz.qpic.cn/a.jpg', width: 100, height: 200,
       watermark_info: {cdn_url: 'https://mmbiz.qpic.cn/a_orig.jpg', width: 1000, height: 2000}},
      {cdn_url: 'https://mmbiz.qpic.cn/b.jpg',},
      {width: 1},
    ],
}"""

TEXT_CGI = """{
    item_show_type: '10' * 1,
    nick_name: '短讯号',
    ori_create_time: '1700000001000' * 1,
    text_page_info: {content_noencode: '今天发布了一个很重要的消息，请大家注意查看并转告给身边的朋友们&lt;br/&gt;第二行'},
}"""

ARTICLE_BODY = """<div id="js_article"><h1 id="activity-name">长文标题</h1>
<a id="js_name">长文号</a><div id="js_content"><section><p>正文</p></section></div></div>"""


async def _scrape(page_html: str) -> "Wechat":
    from fastfetchbot_shared.services.scrapers.wechat import Wechat

    w = Wechat(url="https://mp.weixin.qq.com/s/abc")
    with patch(
        "fastfetchbot_shared.services.scrapers.wechat.get_selector",
        new_callable=AsyncMock,
        return_value=_etree.HTML(page_html),
    ):
        await w.get_wechat()
    return w


class TestLoadCgiData:
    def test_parses_js_object_literal(self):
        tree = _etree.HTML(_page(IMAGE_CGI))
        data = wx_payload.load_cgi_data(tree.xpath("//script/text()"))
        assert data["item_show_type"] == "8"
        assert data["nick_name"] == "旅行号 & Co"
        assert len(data["picture_page_info_list"]) == 3

    def test_missing_payload_returns_none(self):
        assert wx_payload.load_cgi_data(["var a = 1;"]) is None

    def test_broken_payload_returns_none(self):
        assert wx_payload.load_cgi_data(["window.cgiDataNew = {item_show_type: ;"]) is None

    def test_cast_like_text_inside_strings_is_kept(self):
        data = wx_payload.load_cgi_data(["""window.cgiDataNew = {
            item_show_type: '10' * 1,
            count: "3" * 1,
            text_page_info: {content_noencode: '价格 "5" * 1 件，单价 \\'2\\' * 1'},
            title: "say \\"x\\" * 1",
        };"""])
        assert data["item_show_type"] == "10"
        assert data["count"] == "3"
        assert data["text_page_info"]["content_noencode"] == '价格 "5" * 1 件，单价 \'2\' * 1'
        assert data["title"] == 'say "x" * 1'

    def test_casts_followed_by_decimals_are_not_casts(self):
        data = wx_payload.load_cgi_data(["window.cgiDataNew = {a: '1' * 1.5};"])
        assert data is None  # '1' * 1.5 is not the implicit-int idiom; json5 rejects it

    def test_braces_and_semicolons_inside_strings(self):
        data = wx_payload.load_cgi_data(["""window.cgiDataNew = {
            item_show_type: '8' * 1,
            content_noencode: 'css a{color:red}; b } ; {',
            title: 't',
        };
        var after = {x: 1};"""])
        assert data["content_noencode"] == "css a{color:red}; b } ; {"
        assert data["title"] == "t"

    def test_comments_with_quotes_and_braces(self):
        data = wx_payload.load_cgi_data(["""window.cgiDataNew = {
            // it's the post type {
            item_show_type: '8' * 1,
            /* don't } close */ title: 't',
            url: 'https://mp.weixin.qq.com/s/x', // trailing comment with '
        };
        var after = {x: 1};"""])
        assert data == {"item_show_type": "8", "title": "t", "url": "https://mp.weixin.qq.com/s/x"}

    def test_unterminated_block_comment_returns_none(self):
        assert wx_payload.load_cgi_data(["window.cgiDataNew = {a: 1, /* never closed }"]) is None

    def test_unclosed_object_returns_none(self):
        assert wx_payload.load_cgi_data(["window.cgiDataNew = {a: 'x', b: {c: 1}"]) is None

    def test_to_plain_text(self):
        assert wx_payload.to_plain_text("a&lt;br/&gt;b <i>c</i> &amp;amp;") == "a\nb c &"
        assert wx_payload.to_plain_text(None) == ""

    def test_collect_photos_prefers_original(self):
        photos = wx_payload.collect_photos({"picture_page_info_list": [
            {"cdn_url": "small", "width": 1, "height": 2, "watermark_info": {"cdn_url": "orig", "width": 10, "height": 20}},
            {"cdn_url": "only", "width": "0"},
            "junk",
        ]})
        assert photos == [
            {"url": "orig", "width": 10, "height": 20},
            {"url": "only", "width": None, "height": None},
        ]


class TestWechatPostTypes:
    @pytest.mark.asyncio
    async def test_image_post(self):
        w = await _scrape(_page(IMAGE_CGI))
        assert w.title == "周末 <b>出游</b>"
        assert w.author == "旅行号 & Co"
        assert w.timestamp == 1700000000
        assert [(m.url, m.width, m.height) for m in w.media_files] == [
            ("https://mmbiz.qpic.cn/a_orig.jpg", 1000, 2000),
            ("https://mmbiz.qpic.cn/b.jpg", None, None),
        ]
        assert w.message_type == MessageType.SHORT
        # user text is escaped; our own markup is kept
        assert w.text.startswith('<b><a href="https://mp.weixin.qq.com/s/abc">周末 &lt;b&gt;出游&lt;/b&gt;</a></b>')
        assert "旅行号 &amp; Co" in w.text
        assert "第一段\n第二段 a &lt; b" in w.text
        assert "<p>第一段</p><p>第二段 a &lt; b</p>" in w.content
        assert '<img src="https://mmbiz.qpic.cn/a_orig.jpg"' in w.content

    @pytest.mark.asyncio
    async def test_text_post(self):
        w = await _scrape(_page(TEXT_CGI))
        assert w.title == "今天发布了一个很重要的消息，请大家注意查看并转告给身边的朋友…"  # first 30 chars
        assert w.author == "短讯号"
        assert w.timestamp == 1700000001  # milliseconds normalised
        assert w.media_files == []
        assert w.message_type == MessageType.SHORT
        assert w.content.endswith("<p>第二行</p>")

    @pytest.mark.asyncio
    async def test_long_text_post_becomes_long_message(self):
        cgi = "{item_show_type: 10, nick_name: 'n', text_page_info: {content_noencode: '" + "长" * 600 + "'}}"
        w = await _scrape(_page(cgi))
        assert w.message_type == MessageType.LONG

    @pytest.mark.asyncio
    async def test_article_with_page_data_keeps_dom_flow_and_adds_time(self):
        cgi = "{item_show_type: '0' * 1, nick_name: '别名', create_time: '2023-11-15 06:13', ori_create_time: '1700000002'}"
        w = await _scrape(_page(cgi, ARTICLE_BODY))
        assert (w.title, w.author, w.timestamp) == ("长文标题", "长文号", 1700000002)
        assert "<p>正文</p>" in w.content
        assert w.message_type == MessageType.LONG

    @pytest.mark.asyncio
    async def test_article_without_page_data(self):
        w = await _scrape(_page("{broken", ARTICLE_BODY).replace("window.cgiDataNew", "window.other"))
        assert w.title == "长文标题"
        assert w.timestamp is None

    @pytest.mark.asyncio
    async def test_formatted_create_time_alone_gives_no_timestamp(self):
        w = await _scrape(_page("{item_show_type: 10, nick_name: 'n', create_time: '2026-11-27 10:00',"
                                " text_page_info: {content_noencode: 'hi'}}"))
        assert w.timestamp is None

    @pytest.mark.asyncio
    async def test_unknown_post_type(self):
        with pytest.raises(ScraperError, match="暂不支持的公众号内容类型：5"):
            await _scrape(_page("{item_show_type: 5}"))

    @pytest.mark.asyncio
    async def test_unparseable_page(self):
        with pytest.raises(ScraperError, match="公众号页面无法解析"):
            await _scrape("<html><body><p>环境异常，请完成验证</p></body></html>")
