#!/usr/bin/env python3
"""Send the "images published" card to Telegram.

DEPLOY_MODE "auto-stage": CI deploys stage itself, so the card has no buttons (vps-ops
offers the promotion to prod once stage is healthy). DEPLOY_MODE "prod-only": the card asks
for approval. Its buttons are handled by the Homelab Deploy Bot, which must run with the
same bot token. callback_data protocol: "<action>|<project>|<tag>", at most 64 bytes.

Writes the message id to $GITHUB_OUTPUT, so the deployment card can reply to this one.

Standard library only, so it runs on any runner without installing dependencies.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Any, Mapping

CALLBACK_DATA_MAX_BYTES = 64
COMMIT_MESSAGE_MAX_CHARS = 300
SHORT_SHA_RE = re.compile(r"[0-9a-f]{7}")
PROJECT_KEY_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")

STATUS = {
    "auto-stage": "Deploying to Stage automatically",
    "prod-only": "Ready for deployment",
}


def callback_data(action: str, project: str, tag: str) -> str:
    """Build callback_data and enforce Telegram's size limit."""
    data = f"{action}|{project}|{tag}"
    size = len(data.encode("utf-8"))
    if size > CALLBACK_DATA_MAX_BYTES:
        raise ValueError(
            f"callback_data {data!r} is {size} bytes, limit is {CALLBACK_DATA_MAX_BYTES}"
        )
    return data


def build_keyboard(mode: str, project: str, short_sha: str) -> dict[str, Any] | None:
    if mode not in STATUS:
        raise ValueError(f"DEPLOY_MODE must be one of {sorted(STATUS)}, got {mode!r}")
    if not PROJECT_KEY_RE.fullmatch(project):
        raise ValueError(f"invalid PROJECT_KEY {project!r}")
    if not SHORT_SHA_RE.fullmatch(short_sha):
        raise ValueError(f"SHORT_SHA must be 7 lowercase hex characters, got {short_sha!r}")
    if mode == "auto-stage":
        return None
    return {
        "inline_keyboard": [
            [
                {"text": "🚀 Deploy to Prod", "callback_data": callback_data("p1", project, short_sha)},
                {"text": "❌ Cancel", "callback_data": callback_data("cn", project, short_sha)},
            ]
        ]
    }


def build_text(env: Mapping[str, str]) -> str:
    """Render the HTML card; every dynamic value is escaped."""

    def esc(name: str) -> str:
        return html.escape(env[name], quote=True)

    subject = next(iter(env["COMMIT_MESSAGE"].splitlines()), "")[:COMMIT_MESSAGE_MAX_CHARS]
    return "\n".join(
        [
            "✅ <b>Docker Images Published Successfully</b>",
            "",
            f"📦 Images: <code>{esc('IMAGES')}</code>",
            f"🏷️ Tag: <code>{esc('SHORT_SHA')}</code>",
            f"🚦 Status: {STATUS[env['DEPLOY_MODE']]}",
            f"🕐 Timestamp: <code>{esc('COMMIT_TIMESTAMP')}</code>",
            "",
            f"📝 Commit: <code>{esc('COMMIT_SHA')}</code>",
            f"Message: {html.escape(subject, quote=True)}",
            f"Author: <code>{esc('COMMIT_AUTHOR')}</code>",
            f"Ref: <code>{esc('REF_NAME')}</code>",
            "",
            f'🔗 <a href="{esc("RUN_URL")}">View Workflow</a>',
            f'🔗 <a href="{esc("PACKAGES_URL")}">View Images</a>',
        ]
    )


def build_payload(env: Mapping[str, str]) -> dict[str, Any]:
    keyboard = build_keyboard(env["DEPLOY_MODE"], env["PROJECT_KEY"], env["SHORT_SHA"])
    payload = {"chat_id": env["TG_CHAT_ID"], "text": build_text(env), "parse_mode": "HTML"}
    if keyboard:
        payload["reply_markup"] = keyboard
    return payload


def send(token: str, payload: dict[str, Any]) -> int:
    """Call sendMessage and return the message id. Raises RuntimeError with a message that never contains the token."""
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return int(json.load(response)["result"]["message_id"])
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"Telegram API returned HTTP {exc.code}: {body}") from None
    except OSError as exc:
        raise RuntimeError(f"Telegram API request failed: {type(exc).__name__}") from None


def main() -> int:
    try:
        token = os.environ["TG_BOT_TOKEN"]
        if not token or not os.environ["TG_CHAT_ID"]:
            raise ValueError("Telegram bot token or chat id secret is not configured")
        message_id = send(token, build_payload(os.environ))
        if output := os.environ.get("GITHUB_OUTPUT"):
            with open(output, "a", encoding="utf-8") as fh:
                fh.write(f"message_id={message_id}\n")
    except KeyError as exc:
        print(f"::error::Missing environment variable {exc}")
        return 1
    except (ValueError, RuntimeError) as exc:
        print(f"::error::{exc}")
        return 1
    print("Card sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
