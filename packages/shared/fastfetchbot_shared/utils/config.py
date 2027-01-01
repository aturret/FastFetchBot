"""
patterns for check url type
"""
SOCIAL_MEDIA_WEBSITE_PATTERNS = {
    "weibo": [
        r"(m\.)?weibo.cn\/(status\/)?[0-9a-zA-Z]+",
        r"(www\.)?weibo\.com\/(status\/)?[0-9a-zA-Z]+",
    ],
    "twitter": [r"(twitter|x)\.com\/[^\/]+\/status\/[0-9]+"],
    "instagram": [r"(www\.)?instagram\.com(\/share)?\/(p|reel)\/[A-Za-z0-9_-]+"],
    "zhihu": [
        r"(www\.)?zhihu\.com\/question\/[0-9]+\/answer\/[0-9]+",
        r"(www\.)?zhihu\.com\/answer\/[0-9]+",
        r"(www\.)?zhihu\.com\/aria\/answer\/[0-9]+",
        r"(www\.)?zhihu\.com\/aria\/question\/[0-9]+\/answer\/[0-9]+",
        r"(www\.)?zhihu\.com\/pin\/[0-9]+",
        r"zhuanlan\.zhihu\.com\/p\/[0-9]+",
        r"(www\.)?zhihu\.com\/question\/[0-9]+",
        r"(zhuanlan|www)\.zhihu\.com\/appview\/p\/[0-9]+",
        r"daily\.zhihu\.com\/story\/[0-9]+",
    ],
    "douban": [
        r"(game|music|movie|book)?\.douban\.com\/review\/[0-9]+",
        r"((www|m)\.)?douban\.com\/note\/[0-9]+",
        r"((www|m)\.)?douban\.com\/people\/[^\/]+\/status\/[0-9]+",
        r"((www|m)\.)?douban\.com\/group\/topic\/[0-9]+",
        r"((www|m)\.)?douban\.com\/(game|music|movie|book)\/review\/[0-9]+",
    ],
    "wechat": [r"mp\.weixin\.qq\.com\/s", r"mp\.weixin\.qq\.com\/mp\/appmsg\/show"],
    "douyin": [
        r"^v\.douyin\.com\/[\w-]+",
        r"^(www\.)?douyin\.com\/(video|note)\/\d+",
        r"^(www\.)?iesdouyin\.com\/share\/(video|note|slides)\/\d+",
    ],
    "wechat_channels": [
        r"^weixin\.qq\.com\/sph\/\w+",
        r"^channels\.weixin\.qq\.com\/finder-preview\/pages\/sph",
    ],
    "threads": [r"(www\.)?threads\.net\/@[a-zA-Z0-9]+\/post"],
    "xiaohongshu": [
        r"(www\.)?xiaohongshu\.com\/(discovery\/item|explore)\/[0-9a-zA-Z_-]+",
        r"(www\.)?xhslink\.com\/[0-9a-zA-Z_-]+",
        r"(www\.)?xhslink\.cn\/[0-9a-zA-Z_-]+",
        r"(www\.)?rednote\.com\/(discovery\/item|explore)\/[0-9a-zA-Z_-]+",
        r"^r\.rednote\.com\/[0-9a-zA-Z_-]+",
    ],
    "reddit": [
        r"(www\.)?reddit\.com\/r\/[a-zA-Z0-9_-]+\/comments\/[a-zA-Z0-9_-]+",
        r"(www\.)?reddit\.com\/r\/[a-zA-Z0-9_-]+\/s\/[a-zA-Z0-9_-]+",
    ],
    "bluesky": [
        r"(www\.)?bsky\.app\/profile/[a-zA-Z0-9\.]+\/post\/[a-zA-Z0-9\-_]+",
    ],
    "bilibili_status": [
        r"^t\.bilibili\.com\/[0-9]{18,19}",
        r"^((www|m)\.)?bilibili\.com\/(opus|dynamic)\/[0-9]{18,19}",
    ]
}
VIDEO_WEBSITE_PATTERNS = {
    "youtube": [
        # Matched against host + path; the video ID itself is checked by
        # fastfetchbot_shared.utils.youtube when the URL is canonicalized.
        r"^((www|m|music)\.)?youtube\.com\/watch\/?$",
        r"^((www|m|music)\.)?youtube\.com\/(shorts|live|embed)\/[A-Za-z0-9_-]+",
        r"^(www\.)?youtube-nocookie\.com\/embed\/[A-Za-z0-9_-]+",
        r"^youtu\.be\/[A-Za-z0-9_-]+",
    ],
    "bilibili": [
        r"((www\.)?bilibili\.com\/video\/[A-Za-z0-9]+)",
        r"b23\.tv\/[A-Za-z0-9]+",
        r"bili2233\.cn\/[A-Za-z0-9]+",
    ],
}
BANNED_PATTERNS = [
    r"chatgpt\.com\/share\/[A-Za-z0-9]+",
    r"gemini\.google\.com\/share\/[A-Za-z0-9]+",
    r"g\.co\/gemini\/share\/[A-Za-z0-9]+",
    r"t\.me\/[A-Za-z0-9]+",
    r"github\.com\/[A-Za-z0-9_-]+\/[A-Za-z0-9_-]+",
    r"discord\.gg\/[A-Za-z0-9]+",
    r"linkin\.com\/in\/[A-Za-z0-9]+",
    r"telegra\.ph"
]
