# TODO: https://rapidapi.com/Glavier/api/twitter135
import asyncio
import datetime
import html
import re
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from typing import Dict, List, Optional, Any, Tuple

import httpx
import jmespath

from fastfetchbot_shared.models.metadata_item import MetadataItem, MediaFile, MessageType
from fastfetchbot_shared.utils.parse import (
    get_html_text_length,
    wrap_text_into_html,
)
from fastfetchbot_shared.exceptions import ScraperError, ScraperParseError
from twitter.scraper import Scraper
from .config import (
    ALL_SCRAPER,
    ALL_SINGLE_SCRAPER,
    X_RAPIDAPI_HOST,
    SCRAPER_INFO,
    SHORT_LIMIT,
)
from fastfetchbot_shared.services.scrapers.config import settings
from fastfetchbot_shared.utils.logger import logger

_STATUS_ID_RE = re.compile(r"/status(?:es)?/(\d+)")


class Twitter(MetadataItem):
    def __init__(
            self,
            url: str,
            data: Optional[Any] = None,
            scraper: Optional[str] = "Twitter135",
            instruction: Optional[str] = "threads",
            **kwargs,
    ):
        # metadata fields
        self.url = url
        self.title = ""
        self.author = ""
        self.author_url = ""
        self.text = ""
        self.content = ""
        self.media_files: list[MediaFile] = []
        self.category = "twitter"
        self.message_type = MessageType.SHORT
        self.timestamp = None
        # auxiliary fields
        # Extract the status id rather than the last path segment, so that
        # links like /status/<id>/photo/1 or /status/<id>/video/1 work too.
        match = _STATUS_ID_RE.search(urlparse(url).path)
        if not match:
            raise ScraperParseError(f"Cannot extract tweet id from URL: {url}")
        self.tid = match.group(1)
        self.text_group = ""
        self.content_group = ""
        self.date = ""
        # reqeust fields
        self.instruction = instruction
        self.scraper = scraper
        self.host = ""
        self.headers = {}
        self.params = {}
        self.include_comments: bool = kwargs.get("include_comments", False)
        self.article_tweet: bool = False

    async def get_item(self) -> dict:
        await self.get_twitter()
        return self.to_dict()

    async def get_twitter(self) -> None:
        tweet_data = await self._get_response_tweet_data()
        self._process_tweet(tweet_data)

    async def _get_response_tweet_data(self) -> Dict:
        scrapers = ALL_SCRAPER if self.instruction == "threads" else ALL_SINGLE_SCRAPER
        for scraper in scrapers:
            self.scraper = scraper
            try:
                if self.scraper.startswith("Twitter"):
                    tweet_data = await self._rapidapi_get_response_tweet_data()
                    return tweet_data
                elif self.scraper == "api-client":
                    tweet_data = await self._api_client_get_response_tweet_data()
                    return tweet_data
            except Exception:
                logger.exception(f"Twitter scraper {self.scraper} failed")
                continue
        raise ScraperError("No valid response from all Twitter scrapers")

    async def _rapidapi_get_response_tweet_data(self) -> Dict:
        async with httpx.AsyncClient() as client:
            self._get_request_headers()
            response = await client.get(
                url=self.host, headers=self.headers, params=self.params
            )
            if response.status_code == 200:
                tweet_data = response.json()
                if (
                        type(tweet_data) == dict
                        and ("errors" in tweet_data or "detail" in tweet_data)
                ) or (
                        type(tweet_data) == str
                        and ("400" in tweet_data or "429" in tweet_data)
                ):
                    raise ScraperParseError("Invalid response from Twitter API")
                else:
                    return tweet_data
            else:
                raise ScraperParseError("Invalid response from Twitter API")

    async def _api_client_get_response_tweet_data(self) -> Dict:
        scraper = Scraper(
            save=False,
            pbar=False,
            debug=0,
            cookies=settings.TWITTER_COOKIES
        )
        tweet_data = await asyncio.to_thread(scraper.tweets_details, [int(self.tid)], limit=1)
        logger.debug(tweet_data)
        return tweet_data[0]

    def _process_tweet(self, tweet_data: Dict):
        # if self.scraper == "api-client":
        #     self.process_twitter_api_client(tweet_data)
        if self.scraper in ["api-client", "Twitter135"]:
            self._process_tweet_twitter135(tweet_data)
        elif self.scraper in ["Twitter154", "twitter-v24"]:
            self._process_tweet_Twitter154(tweet_data)

    def _process_tweet_twitter135(self, tweet_data: Dict):
        tweet_data_instructions = tweet_data["data"]["threaded_conversation_with_injections_v2"][
            "instructions"
        ]
        entries_instruction = next(
            (instr for instr in tweet_data_instructions if 'entries' in instr),
            None
        )
        entries = entries_instruction['entries']
        tweets = []
        for entry in entries:
            content = entry["content"]
            entry_type = content.get("entryType", "")

            if entry_type == "TimelineTimelineItem":
                item_content = content.get("itemContent", {})
                if item_content.get("itemType") == "TimelineTweet":
                    result = item_content.get("tweet_results", {}).get("result")
                    if result:
                        tweets.append(result)

            elif entry_type == "TimelineTimelineModule" and self.include_comments:
                for module_item in content.get("items", []):
                    item_content = module_item.get("item", {}).get("itemContent", {})
                    if item_content.get("itemType") == "TimelineTweet":
                        result = item_content.get("tweet_results", {}).get("result")
                        if result:
                            tweets.append(result)
        for tweet in tweets:
            if tweet["__typename"] == "TweetWithVisibilityResults":
                tweet = tweet["tweet"]
            parsed_tweet_data = self.parse_tweet_data_Twitter135(tweet)
            self.process_single_tweet_Twitter135(parsed_tweet_data)
        self.text += self.text_group
        self.text = self.text[:-1]
        self.content += self.content_group
        self.message_type = (
            MessageType.LONG if (get_html_text_length(self.text) > SHORT_LIMIT or self.article_tweet) else MessageType.SHORT
        )

    def process_single_tweet_Twitter135(self, tweet: Dict, retweeted=False) -> None:
        if tweet.get("tid") == self.tid:
            if tweet.get("article") and tweet["article"].get("title"):
                self.title = tweet["article"]["title"]
                self.article_tweet = True
            else:
                self.title = f"{tweet['name']}'s Tweet"
            self.author = tweet["name"]
            self.author_url = f"https://twitter.com/{tweet['username']}"
            self.date = tweet["date"]
            self.timestamp = _parse_twitter_created_at(tweet["date"])
        tweet_info = self.parse_single_tweet_Twitter135(tweet, retweeted=retweeted)
        self.text_group += tweet_info["text_group"]
        self.content_group += tweet_info["content_group"]
        self.media_files += tweet_info["media_files"]
        if tweet["quoted_tweet"]:
            retweeted_tweet_info = self.parse_tweet_data_Twitter135(
                tweet["quoted_tweet"]
            )
            self.process_single_tweet_Twitter135(retweeted_tweet_info, retweeted=True)
        if tweet.get("tid") == self.tid:
            self.content_group = self.content_group.replace("<hr>", "", 1)

    @staticmethod
    def parse_single_tweet_Twitter135(tweet: Dict, retweeted=False) -> Dict:
        article_html = ""
        tweet_info = {
            "media_files": [],
            "text_group": "",
            "content_group": "<hr>" if not retweeted else "<p>Quoted:</p>",
        }
        user_component = f"<a href='https://twitter.com/{tweet['username']}/status/{tweet['tid']}'>@{tweet['name']}</a>"

        if tweet.get("article"):
            article = tweet["article"]
            article_title = article.get("title", "")
            display_text = article_title if article_title else (
                tweet["full_text"] if tweet.get("full_text") else tweet["text"]
            )
            tweet_info["content_group"] += wrap_text_into_html(f"{user_component}: {display_text}")
            tweet_info["text_group"] += f"{user_component}: {display_text}\n"
            # Kept aside so the "\n" -> "<br>" replacement below does not touch
            # it: parse_article_content already converts newlines in text
            # blocks, and code blocks (<pre>) must keep their raw newlines.
            article_html, article_media = Twitter.parse_article_content(article)
            tweet_info["media_files"] += article_media
        else:
            text = tweet["full_text"] if tweet.get("full_text") else tweet["text"]
            tweet_info["content_group"] += wrap_text_into_html(f"{user_component}: {text}")
            tweet_info["text_group"] += f"{user_component}: {text}\n"

        if tweet["media"]:
            for media in tweet["media"]:
                if media["type"] == "photo":
                    photo_url = media["media_url_https"] + "?name=orig"
                    tweet_info[
                        "content_group"
                    ] += f"<img src='{photo_url}'/>"
                    tweet_info["media_files"].append(
                        MediaFile(
                            media_type="image",
                            url=photo_url,
                            caption="",
                        )
                    )
                elif media["type"] == "video" or media["type"] == "animated_gif":
                    highest_bitrate_item = max(
                        media["video_info"]["variants"],
                        key=lambda x: x.get("bitrate", 0),
                    )
                    tweet_info[
                        "content_group"
                    ] += f'<video controls="controls" src="{highest_bitrate_item["url"]}"></video>'
                    tweet_info["media_files"].append(
                        MediaFile(
                            media_type="video",
                            url=highest_bitrate_item["url"],
                            caption="",
                        )
                    )
        tweet_info["content_group"] = tweet_info["content_group"].replace("\n", "<br>")
        tweet_info["content_group"] += article_html
        return tweet_info

    @staticmethod
    def parse_tweet_data_Twitter135(data: Dict) -> Dict:
        result = jmespath.search(
            """{
            tid: rest_id,
            name: core.user_results.result.core.name || core.user_results.result.legacy.name,
            username: core.user_results.result.core.screen_name || core.user_results.result.legacy.screen_name,
            date: legacy.created_at,
            full_text: note_tweet.note_tweet_results.result.text,
            text: legacy.full_text,
            media: legacy.extended_entities.media,
            quoted_tweet: quoted_status_result.result,
            article: article.article_results.result
            }""",
            data,
        )
        return result

    def _process_tweet_Twitter154(self, tweet_data: Dict):
        pass

    @staticmethod
    def parse_article_content(article: Dict) -> Tuple[str, List[MediaFile]]:
        content_state = article.get("content_state", {})
        blocks = content_state.get("blocks", [])
        entity_map_list = content_state.get("entityMap", [])

        entity_lookup = {}
        for entry in entity_map_list:
            entity_lookup[str(entry["key"])] = entry["value"]

        html_parts = []
        media_files = []
        open_list_tag = None  # "ul" / "ol" while consecutive list items are emitted

        for block in blocks:
            block_type = block.get("type", "unstyled")
            text = block.get("text", "")
            inline_style_ranges = block.get("inlineStyleRanges", [])
            entity_ranges = block.get("entityRanges", [])

            list_tag = _ARTICLE_LIST_TAGS.get(block_type)
            if open_list_tag and list_tag != open_list_tag:
                html_parts.append(f"</{open_list_tag}>")
                open_list_tag = None

            if block_type == "atomic":
                for er in entity_ranges:
                    entity = entity_lookup.get(str(er["key"]))
                    if not entity:
                        continue
                    atomic_html, atomic_media = _render_article_atomic_entity(article, entity)
                    html_parts.append(atomic_html)
                    media_files += atomic_media
                continue

            # Soft line breaks inside a text block must become <br>: the
            # Telegraph converter turns raw newlines outside <pre> into spaces.
            # Code blocks are atomic and handled above, so they keep raw "\n".
            styled_text = _apply_inline_formatting(
                text, inline_style_ranges, entity_ranges, entity_lookup
            ).replace("\n", "<br>")

            if list_tag:
                if open_list_tag is None:
                    html_parts.append(f"<{list_tag}>")
                    open_list_tag = list_tag
                html_parts.append(f"<li>{styled_text}</li>")
            elif block_type in _ARTICLE_BLOCK_TAGS:
                tag = _ARTICLE_BLOCK_TAGS[block_type]
                html_parts.append(f"<{tag}>{styled_text}</{tag}>")
            else:
                html_parts.append(f"<p>{styled_text}</p>")

        if open_list_tag:
            html_parts.append(f"</{open_list_tag}>")

        return "".join(html_parts), media_files

    def _get_request_headers(self):
        self.host = SCRAPER_INFO[self.scraper]["host"]
        self.headers = {
            "X-RapidAPI-Key": settings.X_RAPIDAPI_KEY,
            "X-RapidAPI-Host": SCRAPER_INFO[self.scraper]["top_domain"]
                               + X_RAPIDAPI_HOST,
            "content-type": "application/octet-stream",
        }
        self.params = {
            SCRAPER_INFO[self.scraper]["params"]: self.tid,
        }


_ARTICLE_BLOCK_TAGS = {
    "header-one": "h1",
    "header-two": "h2",
    "header-three": "h3",
    "blockquote": "blockquote",
}
_ARTICLE_LIST_TAGS = {
    "unordered-list-item": "ul",
    "ordered-list-item": "ol",
}
_CODE_FENCE_RE = re.compile(r"^\s*```([^\n`]*)\n(.*?)\n?```\s*$", re.DOTALL)


def _render_article_atomic_entity(article: Dict, entity: Dict) -> Tuple[str, List[MediaFile]]:
    """Render one entity of an article ``atomic`` block (media, code block, embedded post)."""
    entity_type = entity.get("type")
    data = entity.get("data", {})
    if entity_type == "MEDIA":
        html_parts = []
        media_files = []
        for media_item in data.get("mediaItems", []):
            media_id = media_item.get("mediaId", "")
            media_type, media_url = _find_article_media(article, media_id)
            if not media_url:
                logger.warning(f"Twitter article media {media_id} not found in media_entities")
                continue
            if media_type == "video":
                html_parts.append(f'<video controls="controls" src="{html.escape(media_url)}"></video>')
            else:
                html_parts.append(f"<img src='{media_url}'/>")
            media_files.append(MediaFile(media_type=media_type, url=media_url, caption=""))
        return "".join(html_parts), media_files
    if entity_type == "MARKDOWN":
        return _markdown_code_to_html(data.get("markdown", "")), []
    if entity_type == "TWEET":
        tweet_id = data.get("tweetId")
        if not tweet_id:
            logger.warning("Twitter article TWEET entity without tweetId")
            return "", []
        # The blockquote uses twitter.com (not x.com) so the Telegraph converter
        # turns it into an embedded post. The converter drops the blockquote's
        # own link, so the post link is also kept as a visible paragraph.
        embed_url = f"https://twitter.com/i/status/{tweet_id}"
        post_url = f"https://x.com/i/status/{tweet_id}"
        return (
            f'<blockquote class="twitter-tweet"><a href="{embed_url}">{post_url}</a></blockquote>'
            f'<p>Embedded post: <a href="{post_url}">{post_url}</a></p>',
            [],
        )
    if entity_type != "LINK":
        logger.warning(f"Unsupported Twitter article atomic entity type: {entity_type}")
    return "", []


def _markdown_code_to_html(markdown: str) -> str:
    """Convert a fenced markdown code block from an article into ``<pre><code>``."""
    if not markdown.strip():
        return ""
    match = _CODE_FENCE_RE.match(markdown)
    if match:
        lang, body = match.group(1).strip(), match.group(2)
    else:
        lang, body = "", markdown
    class_attr = f' class="language-{html.escape(lang)}"' if lang else ""
    return f"<pre><code{class_attr}>{html.escape(body, quote=False)}</code></pre>"


def _find_article_media(article: Dict, media_id: str) -> Tuple[str, str]:
    """Return ``(media_type, url)`` for an article media id, or ``("", "")`` if not found."""
    for entity in article.get("media_entities", []):
        if str(entity.get("media_id")) != str(media_id):
            continue
        media_info = entity.get("media_info", {})
        if media_info.get("__typename") == "ApiVideo":
            mp4_variants = [
                v for v in media_info.get("variants", [])
                if v.get("content_type") == "video/mp4" and v.get("url")
            ]
            if not mp4_variants:
                return "", ""
            best = max(mp4_variants, key=lambda v: v.get("bit_rate", 0))
            return "video", best["url"]
        return "image", media_info.get("original_img_url", "")
    return "", ""


def _find_article_media_url(article: Dict, media_id: str) -> str:
    return _find_article_media(article, media_id)[1]


def _parse_twitter_created_at(created_at: str | None) -> int | None:
    if not created_at:
        return None
    try:
        parsed = parsedate_to_datetime(created_at)
    except (TypeError, ValueError, IndexError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return int(parsed.timestamp())


def _apply_inline_formatting(
        text: str,
        style_ranges: List[Dict],
        entity_ranges: List[Dict],
        entity_lookup: Dict,
) -> str:
    if not text or (not style_ranges and not entity_ranges):
        return html.escape(text, quote=False)

    n = len(text)
    bold = [False] * n
    italic = [False] * n
    link_url = [None] * n

    for sr in style_ranges:
        start = sr["offset"]
        end = start + sr["length"]
        for i in range(start, min(end, n)):
            if sr["style"] == "Bold":
                bold[i] = True
            elif sr["style"] == "Italic":
                italic[i] = True

    for er in entity_ranges:
        entity = entity_lookup.get(str(er["key"]))
        if entity and entity.get("type") == "LINK":
            url = entity.get("data", {}).get("url", "")
            start = er["offset"]
            end = start + er["length"]
            for i in range(start, min(end, n)):
                link_url[i] = url

    result = []
    i = 0
    while i < n:
        cur_bold = bold[i]
        cur_italic = italic[i]
        cur_link = link_url[i]
        j = i
        while j < n and bold[j] == cur_bold and italic[j] == cur_italic and link_url[j] == cur_link:
            j += 1
        segment = html.escape(text[i:j], quote=False)
        if cur_bold:
            segment = f"<b>{segment}</b>"
        if cur_italic:
            segment = f"<i>{segment}</i>"
        if cur_link:
            segment = f"<a href='{html.escape(cur_link)}'>{segment}</a>"
        result.append(segment)
        i = j

    return "".join(result)
