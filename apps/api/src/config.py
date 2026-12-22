import secrets
from typing import Optional

from pydantic import Field

from fastfetchbot_shared.config import CelerySettings, MongoSettings


class ApiSettings(MongoSettings, CelerySettings):
    # FastAPI
    API_KEY_NAME: str = "pwd"
    API_KEY: str = Field(default_factory=lambda: secrets.token_urlsafe(32))

    # Inoreader
    INOREADER_APP_ID: Optional[str] = None
    INOREADER_APP_KEY: Optional[str] = None
    INOREADER_EMAIL: Optional[str] = None
    INOREADER_PASSWORD: Optional[str] = None

    # Telegram Bot callback URL
    TELEGRAM_BOT_CALLBACK_URL: str = "http://telegram-bot:10451"


settings = ApiSettings()
