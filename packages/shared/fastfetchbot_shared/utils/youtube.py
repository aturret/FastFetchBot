"""YouTube link helpers: pull the video ID out of any supported link form."""

import re
from urllib.parse import parse_qs, urlparse

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
                  "youtube-nocookie.com", "www.youtube-nocookie.com")
_PATH_ID_PREFIXES = ("shorts", "live", "embed", "v")


def extract_video_id(url: str) -> str | None:
    """Video ID from youtu.be/ID, /watch?v=ID, /shorts/ID, /live/ID or /embed/ID links."""
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    segments = [s for s in parsed.path.split("/") if s]
    video_id = None
    if host == "youtu.be":
        video_id = segments[0] if segments else None
    elif host in _YOUTUBE_HOSTS:
        if segments[:1] == ["watch"]:
            video_id = (parse_qs(parsed.query).get("v") or [None])[0]
        elif len(segments) >= 2 and segments[0] in _PATH_ID_PREFIXES:
            video_id = segments[1]
    return video_id if video_id and _VIDEO_ID_RE.match(video_id) else None


def canonical_video_url(url: str) -> str:
    """https://www.youtube.com/watch?v=ID for any supported link; unchanged otherwise.

    Drops tracking (si=, feature=), playlist (list=, index=) and timestamp params,
    and needs no network request for youtu.be short links.
    """
    video_id = extract_video_id(url)
    return f"https://www.youtube.com/watch?v={video_id}" if video_id else url
