import html as html_lib
from typing import Dict, Any, Optional

from lxml import etree
from bs4 import BeautifulSoup, NavigableString

from fastfetchbot_shared.exceptions import ScraperError
from fastfetchbot_shared.models.metadata_item import MetadataItem, MediaFile, MessageType
from fastfetchbot_shared.utils.logger import logger
from fastfetchbot_shared.utils.network import get_selector, HEADERS
from fastfetchbot_shared.utils.parse import get_html_text_length
from .payload import (
    ARTICLE,
    IMAGE_POST,
    TEXT_POST,
    collect_photos,
    load_cgi_data,
    show_type,
    to_plain_text,
)

SHORT_TEXT_LIMIT = 500
TITLE_FROM_TEXT_LIMIT = 30
# cgiDataNew fields, checked against live pages: `nick_name` is the account
# name (`author` is the article's byline); `create_time` is a formatted string
# such as "2026-11-27 10:00", the Unix timestamps live in these fields.
ACCOUNT_NAME_KEYS = ("nick_name",)
PUBLISH_TIME_KEYS = ("create_timestamp", "ori_create_time", "ori_send_time")


def _e(value: Any) -> str:
    return html_lib.escape(str(value), quote=True)


def _first_value(data: dict, keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value
    return None


def _unix_seconds(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    return number // 1000 if number > 10_000_000_000 else number


class Wechat(MetadataItem):
    def __init__(self, url: str, data: Optional[Any] = None, **kwargs):
        self.url = url
        self.title = ""
        self.author = ""
        self.author_url = self.url
        self.text = ""
        self.content = ""
        self.media_files: list[MediaFile] = []
        self.category = "wechat"
        self.message_type = MessageType.LONG
        self.timestamp = None
        # auxiliary fields
        self.sid = ""
        self.official_account = ""
        self.date = ""

    async def get_item(self) -> dict:
        await self.get_wechat()
        return self.to_dict()

    async def get_wechat(self) -> None:
        tree = await get_selector(self.url, headers=HEADERS)
        page_data = load_cgi_data(tree.xpath("//script/text()"))
        kind = show_type(page_data) if page_data else None
        if kind is None or kind == ARTICLE:
            self._process_wechat(self._wechat_data_parse(tree))
        elif kind == IMAGE_POST:
            self._process_image_post(page_data)
        elif kind == TEXT_POST:
            self._process_text_post(page_data)
        else:
            raise ScraperError(f"暂不支持的公众号内容类型：{kind}")
        if page_data:
            self._apply_page_meta(page_data)

    async def _get_response_wechat_data(self) -> Dict:
        wechat_data = await get_selector(self.url, headers=HEADERS)
        wechat_data = self._wechat_data_parse(wechat_data)
        return wechat_data

    @staticmethod
    def _wechat_data_parse(wechat_data: etree.HTML) -> Dict:
        articles = wechat_data.xpath('//div[@id="js_article"]')
        contents = wechat_data.xpath('//div[@id="js_content"]')
        if not articles or not contents:
            raise ScraperError("公众号页面无法解析（可能需要验证或内容已删除）")
        article = articles[0]
        meta_data = {
            "title": article.xpath('string(//h1[@id="activity-name"])'),
            "author": article.xpath('string(//a[@id="js_name"])'),
            "content": str(
                etree.tostring(contents[0], encoding="utf-8"),
                encoding="utf-8",
            ),
        }
        for k, v in meta_data.items():
            if v is None:
                continue
            new_string = v.replace("\n", "")
            meta_data[k] = new_string.strip()
        return meta_data

    def _process_wechat(self, wechat_data: Dict) -> None:
        self.title = wechat_data["title"]
        self.author = wechat_data["author"]
        self.author_url = ""
        soup = BeautifulSoup(wechat_data["content"], "lxml")
        for img_item in soup.find_all("img"):
            if img_item.get("class") and all(
                    elem in img_item.get("class") for elem in ["rich_pages", "wxw-img"]
            ):
                img_url = img_item["data-src"]
                img_item["src"] = img_url
                img_item["data-src"] = img_url
                self.media_files.append(MediaFile(url=img_url, media_type="image"))
        for section_tag in soup.find_all("section"):
            # if no p tag in section tag, then we consider that all text tags are span tags. We divide paragraphs by
            # <br/><br/> tags pair, unwrap all other tags, and wrap them with <p> tags.
            if not section_tag.find_all("section"):
                new_p_tag = soup.new_tag("p")
                contents = section_tag.contents[:]
                for content in contents:
                    content.extract()
                for content in contents:
                    if (
                            content.name == "br"
                            and content.next_sibling
                            and content.next_sibling.name == "br"
                    ):
                        content.decompose()
                        content.next_sibling.decompose()
                        if new_p_tag.contents:
                            section_tag.append(new_p_tag)
                            new_p_tag = soup.new_tag("p")
                    elif content.name == "p":
                        if new_p_tag.contents:
                            section_tag.append(new_p_tag)
                            new_p_tag = soup.new_tag("p")
                        section_tag.append(content)
                    else:
                        new_p_tag.append(content)
                if new_p_tag.contents:
                    section_tag.append(new_p_tag)
        self.raw_content = str(soup)
        self.content = self.raw_content
        self.text = soup.get_text()

    # -- image posts (item_show_type 8) and text-only posts (item_show_type 10) --

    def _process_image_post(self, data: dict) -> None:
        account = _first_value(data, ACCOUNT_NAME_KEYS) or ""
        text = to_plain_text(data.get("content_noencode"))
        self.author = str(account)
        self.title = (data.get("title") or "").strip() or (f"{account}的图片消息" if account else "公众号图片消息")
        self.media_files = [
            MediaFile(url=photo["url"], media_type="image", width=photo["width"], height=photo["height"])
            for photo in collect_photos(data)
        ]
        self._set_short_post(text)

    def _process_text_post(self, data: dict) -> None:
        account = _first_value(data, ACCOUNT_NAME_KEYS) or ""
        text = to_plain_text((data.get("text_page_info") or {}).get("content_noencode"))
        self.author = str(account)
        first_line = next((line.strip() for line in text.split("\n") if line.strip()), "")
        if len(first_line) > TITLE_FROM_TEXT_LIMIT:
            first_line = first_line[:TITLE_FROM_TEXT_LIMIT] + "…"
        self.title = first_line or (f"{account}的公众号消息" if account else "公众号消息")
        self.media_files = []
        self._set_short_post(text)

    def _set_short_post(self, text: str) -> None:
        """Telegram text, Telegraph HTML and message type for a post without #js_content."""
        self.author_url = ""
        header = f'<b><a href="{_e(self.url)}">{_e(self.title)}</a></b>'
        if self.author:
            header += f" - {_e(self.author)}"
        self.text = header + ("\n" + _e(text) if text else "")
        paragraphs = "".join(f"<p>{_e(line)}</p>" for line in text.split("\n") if line.strip())
        images = "".join(
            f'<p><img src="{_e(m.url)}" alt=""/></p>' for m in self.media_files if m.media_type == "image"
        )
        self.raw_content = paragraphs + images
        self.content = self.raw_content
        self.message_type = (
            MessageType.LONG if get_html_text_length(self.text) > SHORT_TEXT_LIMIT else MessageType.SHORT
        )
        if not text and not self.media_files:
            logger.warning(f"WeChat post has neither text nor images: {self.url}")

    def _apply_page_meta(self, data: dict) -> None:
        """Fill author and publish time from the page data when the page itself lacks them."""
        if not self.author:
            self.author = str(_first_value(data, ACCOUNT_NAME_KEYS) or "")
        if self.timestamp is None:
            self.timestamp = _unix_seconds(_first_value(data, PUBLISH_TIME_KEYS))
