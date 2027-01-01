"""YouTube link routing (utils/config.py patterns) and video ID extraction (utils/youtube.py)."""

import pytest

from fastfetchbot_shared.utils.parse import get_url_metadata
from fastfetchbot_shared.utils.youtube import canonical_video_url, extract_video_id

VID = "dQw4w9WgXcQ"


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    f"https://www.youtube.com/watch?v={VID}&list=PL1&si=abc",
    f"https://youtube.com/watch?v={VID}",
    f"https://m.youtube.com/watch?v={VID}",
    f"https://music.youtube.com/watch?v={VID}",
    f"https://youtu.be/{VID}?si=abc&t=30",
    f"https://www.youtube.com/shorts/{VID}",
    f"https://youtube.com/shorts/{VID}?si=x",
    f"https://music.youtube.com/shorts/{VID}",
    f"https://www.youtube.com/live/{VID}",
    f"https://www.youtube.com/embed/{VID}",
    f"https://www.youtube-nocookie.com/embed/{VID}",
])
async def test_video_links_route_to_youtube(url):
    meta = (await get_url_metadata(url)).to_dict()
    assert (meta["source"], meta["content_type"]) == ("youtube", "video")


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "https://www.youtube.com/",
    "https://www.youtube.com/@SomeChannel",
    "https://www.youtube.com/@SomeChannel/live",
    "https://www.youtube.com/playlist?list=PL1",
    "https://www.youtube.com/feed/subscriptions",
    "https://notyoutube.com/watch?v=x",
])
async def test_non_video_pages_are_not_routed(url):
    assert (await get_url_metadata(url)).to_dict()["source"] != "youtube"


@pytest.mark.parametrize("url, expected", [
    (f"https://youtu.be/{VID}", VID),
    (f"youtu.be/{VID}", VID),
    (f"https://www.youtube.com/watch/?v={VID}", VID),
    (f"https://www.youtube.com/v/{VID}", VID),
    ("https://www.youtube.com/watch", None),
    ("https://www.youtube.com/watch?v=bad%20id", None),
    ("https://www.youtube.com/shorts/", None),
    (f"https://example.com/watch?v={VID}", None),
])
def test_extract_video_id(url, expected):
    assert extract_video_id(url) == expected


def test_canonical_url_keeps_unknown_links():
    assert canonical_video_url("https://example.com/x") == "https://example.com/x"
