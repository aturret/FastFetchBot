import os
import tempfile
from urllib.parse import quote_plus

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SharedSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    # Filesystem
    TEMP_DIR: str = tempfile.gettempdir()
    WORK_DIR: str = os.getcwd()
    DOWNLOAD_DIR: str = ""
    DEBUG_MODE: bool = False

    # Logging
    LOG_FILE_PATH: str = ""
    LOG_LEVEL: str = "DEBUG"

    # Utils
    HTTP_REQUEST_TIMEOUT: int = 30

    # XHS (Xiaohongshu) shared configuration
    XHS_COOKIE_PATH: str = ""

    @model_validator(mode="after")
    def _resolve_derived(self) -> "SharedSettings":
        if not self.DOWNLOAD_DIR:
            self.DOWNLOAD_DIR = os.path.join(self.WORK_DIR, "download")
        if not self.LOG_FILE_PATH:
            self.LOG_FILE_PATH = self.TEMP_DIR
        return self


class MongoSettings(BaseSettings):
    """MongoDB settings shared by the apps that store scraped content."""

    model_config = SettingsConfigDict(extra="ignore")

    DATABASE_ON: bool = False
    DATABASE_CACHE_TTL: int = 86400  # seconds; 0 = never expire
    MONGODB_HOST: str = "localhost"
    MONGODB_PORT: int = 27017
    MONGODB_USERNAME: str = ""
    MONGODB_PASSWORD: str = ""
    MONGODB_URL: str = ""
    MONGODB_DATABASE: str = "telegram_bot"

    @model_validator(mode="after")
    def _resolve_mongodb_url(self) -> "MongoSettings":
        if not self.MONGODB_URL:
            credentials = ""
            if self.MONGODB_USERNAME and self.MONGODB_PASSWORD:
                credentials = f"{quote_plus(self.MONGODB_USERNAME)}:{quote_plus(self.MONGODB_PASSWORD)}@"
            self.MONGODB_URL = f"mongodb://{credentials}{self.MONGODB_HOST}:{self.MONGODB_PORT}"
        return self


class CelerySettings(BaseSettings):
    """Settings shared by the apps that submit file export tasks to the Celery worker."""

    model_config = SettingsConfigDict(extra="ignore")

    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/1"
    DOWNLOAD_VIDEO_TIMEOUT: int = 600


settings = SharedSettings()
