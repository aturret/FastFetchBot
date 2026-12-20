"""Tests for how the API scraper routes turn requests into InfoExtractService arguments."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from src.config import settings
from src.main import app
from src.routers import scraper, wechat

URL = "https://x.com/user/status/1"


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def auth():
    return {settings.API_KEY_NAME: settings.API_KEY}


@pytest.fixture
def service():
    with patch.object(scraper, "InfoExtractService") as mock:
        mock.return_value.get_item = AsyncMock(return_value={"title": "t"})
        yield mock


def test_typed_params_are_converted(client, auth, service):
    params = {"url": URL, "download": "false", "hd": "true", "store_document": "False", "database_cache_ttl": "0"}
    response = client.post("/scraper/getItem", params={**params, **auth})

    assert response.status_code == 200
    assert service.call_args.kwargs == {
        "download": False, "hd": True, "store_document": False, "database_cache_ttl": 0,
    }


def test_unknown_params_reach_the_scraper_but_the_api_key_does_not(client, auth, service):
    client.post("/scraper/getItem", params={"url": URL, "method": "fxzhihu", **auth})

    assert service.call_args.kwargs == {"method": "fxzhihu"}


@pytest.mark.parametrize("value, expected", [("true", {"database_cache_ttl": -1}), ("false", {})])
def test_force_refresh_cache_bypasses_the_cache(client, auth, service, value, expected):
    client.post("/scraper/getItem", params={"url": URL, "force_refresh_cache": value, **auth})

    assert service.call_args.kwargs == expected


@pytest.mark.parametrize("params", [{}, {"url": URL, "download": "maybe"}])
def test_invalid_params_are_rejected(client, auth, service, params):
    assert client.post("/scraper/getItem", params={**params, **auth}).status_code == 422
    service.assert_not_called()


@pytest.mark.parametrize("ban_list, source", [("weibo, twitter", "banned"), ("weibo", "twitter"), ("nottwitter", "twitter")])
def test_ban_list_is_split_on_commas(client, auth, ban_list, source):
    response = client.post("/scraper/getUrlMetadata", params={"url": URL, "ban_list": ban_list, **auth})

    assert response.json()["source"] == source


def test_wechat_reads_url_metadata_from_the_body(client, auth):
    body = {"url": "https://mp.weixin.qq.com/s/a", "source": "wechat", "type": "social_media"}
    with patch.object(wechat, "InfoExtractService") as mock:
        mock.return_value.get_item = AsyncMock(return_value={"title": "t"})
        response = client.post("/wechat/gzh", params=auth, json=body)

    assert response.json() == {"title": "t"}
    assert mock.call_args.args[0].url == body["url"]


def test_wechat_without_url_or_body(client, auth):
    response = client.post("/wechat/gzh", params=auth)

    assert response.json() == "url or url metadata not found"
