from typing import Optional, Any

from fastfetchbot_shared.models.url_metadata import UrlMetadata
from fastfetchbot_shared.services.enrichment import enrich
from fastfetchbot_shared.services.scrapers.common import InfoExtractService as CoreInfoExtractService
from src.config import settings
from src.services.celery_client import celery_app
from src.services.inoreader import Inoreader


class InfoExtractService(CoreInfoExtractService):
    """Core scraping service with the API's config, Inoreader items and the shared enrichment."""

    service_classes: dict = {
        **CoreInfoExtractService.service_classes,
        "inoreader": Inoreader,
    }

    def __init__(
            self,
            url_metadata: UrlMetadata,
            data: Any = None,
            store_database: Optional[bool] = None,
            store_telegraph: Optional[bool] = True,
            store_document: Optional[bool] = False,
            database_cache_ttl: Optional[int] = None,
            **kwargs,
    ):
        if store_database is None:
            store_database = settings.DATABASE_ON
        if database_cache_ttl is None:
            database_cache_ttl = settings.DATABASE_CACHE_TTL
        # Needed by the video downloader; the other scrapers ignore them
        kwargs.update(celery_app=celery_app, timeout=settings.DOWNLOAD_VIDEO_TIMEOUT)
        super().__init__(
            url_metadata,
            data=data,
            store_database=store_database,
            store_telegraph=store_telegraph,
            store_document=store_document,
            database_cache_ttl=database_cache_ttl,
            **kwargs,
        )

    async def process_item(self, metadata_item: dict) -> dict:
        # Cache hits never get here: get_item() returns them directly
        return await enrich(
            metadata_item,
            celery_app=celery_app,
            timeout=settings.DOWNLOAD_VIDEO_TIMEOUT,
            store_telegraph=self.store_telegraph,
            store_document=self.store_document,
            store_database=self.store_database,
        )
