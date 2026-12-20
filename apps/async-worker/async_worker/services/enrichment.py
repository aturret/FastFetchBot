"""Enrichment with the async worker's config. The steps live in fastfetchbot_shared."""

from fastfetchbot_shared.services.enrichment import enrich as shared_enrich
from async_worker.celery_client import celery_app
from async_worker.config import settings


async def enrich(
    metadata_item: dict,
    store_telegraph: bool | None = None,
    store_document: bool | None = None,
    store_database: bool | None = None,
) -> dict:
    """Enrich a scraped item; flags left as ``None`` fall back to the worker settings."""
    return await shared_enrich(
        metadata_item,
        celery_app=celery_app,
        timeout=settings.DOWNLOAD_VIDEO_TIMEOUT,
        store_telegraph=settings.STORE_TELEGRAPH if store_telegraph is None else store_telegraph,
        store_document=settings.STORE_DOCUMENT if store_document is None else store_document,
        store_database=settings.DATABASE_ON if store_database is None else store_database,
    )
