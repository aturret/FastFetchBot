"""Tests for .github/scripts/notify_telegram.py (images published card)."""

import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "notify_telegram.py"
spec = importlib.util.spec_from_file_location("notify_telegram", SCRIPT)
notify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notify)


@pytest.fixture
def env():
    return {
        "TG_BOT_TOKEN": "123:secret-token",
        "TG_CHAT_ID": "-100123",
        "PROJECT_KEY": "fastfetchbot",
        "DEPLOY_MODE": "auto-stage",
        "SHORT_SHA": "b3c09be",
        "IMAGES": "fastfetchbot-{api,tgbot,worker,async-worker}",
        "COMMIT_SHA": "b3c09be" + "0" * 33,
        "COMMIT_MESSAGE": 'fix: <b>tags</b> & "quotes"\n\nbody is not shown',
        "COMMIT_TIMESTAMP": "2026-12-18T00:00:00Z",
        "COMMIT_AUTHOR": "aturret",
        "REF_NAME": "main",
        "RUN_URL": "https://github.com/o/r/actions/runs/1",
        "PACKAGES_URL": "https://github.com/o?tab=packages&repo_name=r",
    }


def test_auto_stage_card_has_no_buttons(env):
    payload = notify.build_payload(env)
    assert "reply_markup" not in payload
    assert "Status: Deploying to Stage automatically" in payload["text"]


def test_prod_only_card_asks_for_approval(env):
    env["DEPLOY_MODE"] = "prod-only"
    payload = json.loads(json.dumps(notify.build_payload(env)))
    assert payload["chat_id"] == "-100123"
    assert payload["parse_mode"] == "HTML"
    assert payload["reply_markup"] == {
        "inline_keyboard": [
            [
                {"text": "🚀 Deploy to Prod", "callback_data": "p1|fastfetchbot|b3c09be"},
                {"text": "❌ Cancel", "callback_data": "cn|fastfetchbot|b3c09be"},
            ]
        ]
    }


def test_text_is_escaped_and_uses_only_the_subject_line(env):
    text = notify.build_payload(env)["text"]
    assert "Message: fix: &lt;b&gt;tags&lt;/b&gt; &amp; &quot;quotes&quot;" in text
    assert "body is not shown" not in text
    assert 'href="https://github.com/o?tab=packages&amp;repo_name=r"' in text


def test_empty_and_huge_commit_messages(env):
    env["COMMIT_MESSAGE"] = ""
    assert "Message: \n" in notify.build_text(env)
    env["COMMIT_MESSAGE"] = "&" * 10_000
    assert len(notify.build_text(env)) < 4096


def test_callback_data_limit_is_64_bytes():
    assert len(notify.callback_data("st", "p", "a" * 59).encode()) == 64
    with pytest.raises(ValueError, match="65 bytes"):
        notify.callback_data("st", "p", "a" * 60)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("DEPLOY_MODE", "other"),
        ("PROJECT_KEY", "bad|key"),
        ("SHORT_SHA", "b3c09b"),
        ("SHORT_SHA", "B3C09BE"),
        ("SHORT_SHA", ""),
    ],
)
def test_invalid_inputs_are_rejected(env, key, value):
    env[key] = value
    with pytest.raises(ValueError):
        notify.build_payload(env)


def test_main_outputs_the_message_id(env, monkeypatch, tmp_path):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(
        notify.urllib.request,
        "urlopen",
        lambda request, timeout: io.BytesIO(b'{"ok": true, "result": {"message_id": 321}}'),
    )
    assert notify.main() == 0
    assert output.read_text() == "message_id=321\n"


def test_main_fails_without_leaking_the_token(env, monkeypatch, capsys):
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    def fail(request, timeout):
        raise urllib.error.HTTPError(
            request.full_url, 400, "Bad Request", {}, io.BytesIO(b'{"description":"chat not found"}')
        )

    monkeypatch.setattr(notify.urllib.request, "urlopen", fail)
    assert notify.main() == 1
    output = capsys.readouterr().out
    assert "chat not found" in output
    assert "secret-token" not in output
