"""Enrichment applied to freshly scraped items: Telegraph publishing, PDF export, MongoDB storage.

Used by both the API server and the async worker. No app-specific config is imported here:
each app passes its own Celery client, timeout and storage flags.
"""

from typing import Awaitable, Callable, Optional

from fastfetchbot_shared.models.metadata_item import MessageType
from fastfetchbot_shared.services.file_export import pdf_export
from fastfetchbot_shared.services.telegraph import Telegraph
from fastfetchbot_shared.utils.logger import logger


async def enrich(
    metadata_item: dict,
    *,
    celery_app,
    timeout: int,
    store_telegraph: bool,
    store_document: bool,
    store_database: bool,
    upload_document: Optional[Callable[[str], Awaitable[str]]] = None,
) -> dict:
    """Enrich ``metadata_item`` in place and return it.

    A failing step is logged and skipped, so the user still receives the scraped content.

    Args:
        metadata_item: Scraper output dict. Must not come from the database cache.
        celery_app: Celery client used to submit the PDF export task.
        timeout: Timeout in seconds for the PDF export task.
        store_telegraph: Publish to Telegraph. Always done for long messages.
        store_document: Export a PDF. Always done when there is no Telegraph page.
        store_database: Save the result to MongoDB as a new version.
        upload_document: Optional uploader that takes the local PDF path and returns its URL.
    """
    metadata_item["title"] = metadata_item["title"].strip()

    if metadata_item.get("message_type") == MessageType.LONG:
        store_telegraph = True
        logger.info("Message type is long, forcing Telegraph publish")

    if store_telegraph:
        try:
            metadata_item["telegraph_url"] = await Telegraph.from_dict(metadata_item).get_telegraph()
        except Exception:
            logger.exception("Error publishing to Telegraph")
            metadata_item["telegraph_url"] = ""

    if store_document or metadata_item.get("telegraph_url") == "":
        try:
            document_url = await _export_pdf(metadata_item, celery_app, timeout, upload_document)
            metadata_item["media_files"].append(
                {"media_type": "document", "url": document_url, "caption": ""}
            )
        except Exception:
            logger.exception("Error exporting PDF")

    if store_database:
        try:
            # Imported lazily: beanie is only installed with the "mongodb" extra
            from fastfetchbot_shared.database.mongodb.cache import save_metadata

            await save_metadata(metadata_item)
        except Exception:
            logger.exception("Error saving to MongoDB")

    return metadata_item


async def _export_pdf(metadata_item: dict, celery_app, timeout: int, upload_document) -> str:
    local_path = await pdf_export.PdfExport(
        title=metadata_item["title"],
        html_string=metadata_item["content"],
        celery_app=celery_app,
        timeout=timeout,
    ).export()
    if upload_document is None:
        return local_path
    try:
        return await upload_document(local_path)
    except Exception:
        logger.exception(f"Error uploading {local_path}, using the local file")
        return local_path
