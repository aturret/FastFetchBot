"""MetadataItem for WeChat Channels (视频号) videos, source `wechat_channels`."""

import html as html_lib
from typing import Any

from fastfetchbot_shared.exceptions import ScraperError
from fastfetchbot_shared.models.metadata_item import MediaFile, MessageType, MetadataItem
from fastfetchbot_shared.services.scrapers.config import JINJA2_ENV, settings
from fastfetchbot_shared.utils.parse import get_html_text_length
from .api import fetch_channels_video

short_text_template = JINJA2_ENV.get_template("wechat_channels_short_text.jinja2")
content_template = JINJA2_ENV.get_template("wechat_channels_content.jinja2")

SHORT_TEXT_LIMIT = 500
TITLE_LIMIT = 30
MISSING_COOKIE = "微信视频号需要配置腾讯元宝登录 Cookie（WECHAT_CHANNELS_YUANBAO_COOKIE）"


class WechatChannels(MetadataItem):
    def __init__(self, url: str, data: Any = None, **kwargs):
        self.url = url
        self.id = None
        self.category = "wechat_channels"
        self.message_type = MessageType.SHORT
        self.title = ""
        self.author = ""
        self.author_url = ""
        self.raw_content = ""
        self.text = ""
        self.content = ""
        self.media_files: list[MediaFile] = []
        self.timestamp = None
        self.cookie = kwargs.get("cookie") or settings.WECHAT_CHANNELS_YUANBAO_COOKIE

    async def get_item(self) -> dict:
        if not self.cookie:
            raise ScraperError(MISSING_COOKIE)
        video = await fetch_channels_video(self.url, self.cookie)
        self._process(video)
        return self.to_dict()

    def _process(self, video) -> None:
        description = video.description.strip()
        self.author = video.author
        first_line = next((line.strip() for line in description.split("\n") if line.strip()), "")
        if len(first_line) > TITLE_LIMIT:
            first_line = first_line[:TITLE_LIMIT] + "…"
        self.title = first_line or (f"{video.author}的视频号" if video.author else "微信视频号")
        # A one-line description is already the title; don't repeat it as the body.
        if description == self.title:
            description = ""
        self.raw_content = description
        self.media_files = [MediaFile(url=video.video_url, media_type="video")]

        data = self.__dict__
        self.text = short_text_template.render(data=data)
        if get_html_text_length(self.text) > SHORT_TEXT_LIMIT:
            self.message_type = MessageType.LONG
        paragraphs = "".join(
            f"<p>{html_lib.escape(line)}</p>" for line in description.split("\n") if line.strip()
        )
        html_body = paragraphs + f'<p><video src="{html_lib.escape(video.video_url, quote=True)}" controls="controls"></video></p>'
        if video.cover_url:
            html_body = f'<p><img src="{html_lib.escape(video.cover_url, quote=True)}" alt=""/></p>' + html_body
        self.content = content_template.render(data={**data, "html_body": html_body})
