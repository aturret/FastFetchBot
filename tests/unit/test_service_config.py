"""Tests for the settings shared by the API server and the async worker."""

import pytest
from pymongo.uri_parser import parse_uri

from fastfetchbot_shared.config import MongoSettings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("HOST", "PORT", "USERNAME", "PASSWORD", "URL"):
        monkeypatch.delenv(f"MONGODB_{name}", raising=False)


def test_mongodb_url_without_credentials():
    assert MongoSettings(MONGODB_HOST="mongo").MONGODB_URL == "mongodb://mongo:27017"


def test_mongodb_url_with_credentials():
    settings = MongoSettings(MONGODB_HOST="mongo", MONGODB_USERNAME="u", MONGODB_PASSWORD="p")
    assert settings.MONGODB_URL == "mongodb://u:p@mongo:27017"


def test_explicit_mongodb_url_wins():
    settings = MongoSettings(MONGODB_URL="mongodb://x", MONGODB_USERNAME="u", MONGODB_PASSWORD="p")
    assert settings.MONGODB_URL == "mongodb://x"


def test_special_characters_in_credentials_are_escaped():
    settings = MongoSettings(MONGODB_HOST="mongo", MONGODB_USERNAME="u@x", MONGODB_PASSWORD="p@ss:/w%rd+1")

    parsed = parse_uri(settings.MONGODB_URL)

    assert (parsed["username"], parsed["password"]) == ("u@x", "p@ss:/w%rd+1")
    assert parsed["nodelist"] == [("mongo", 27017)]
