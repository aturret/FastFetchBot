"""Tests for the API InfoExtractService: config injection, shared enrichment, Inoreader."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from fastfetchbot_shared.models.url_metadata import UrlMetadata
from src.services.amazon import s3
from src.services.celery_client import celery_app
from src.services.inoreader.process import process_inoreader_data
from src.services.scrapers import common
from src.services.scrapers.common import InfoExtractService


def _service(source="twitter", content_type="social_media", **kwargs):
    return InfoExtractService(
        UrlMetadata(url="https://example.com/1", source=source, content_type=content_type), **kwargs
    )


@pytest.mark.asyncio
async def test_video_scraper_gets_the_api_celery_app():
    downloader = MagicMock()
    downloader.return_value.get_item = AsyncMock(return_value={"title": "t"})
    with patch.object(InfoExtractService, "_get_video_downloader", return_value=downloader), \
            patch.object(common, "enrich", AsyncMock(side_effect=lambda item, **_: item)):
        await _service("youtube", "video", audio_only=True).get_item()

    kwargs = downloader.call_args.kwargs
    assert kwargs["celery_app"] is celery_app
    assert kwargs["timeout"] == common.settings.DOWNLOAD_VIDEO_TIMEOUT
    assert kwargs["audio_only"] is True


@pytest.mark.asyncio
async def test_process_item_uses_shared_enrichment_without_uploading():
    item = {"title": "t"}
    with patch.object(common, "enrich", AsyncMock(return_value=item)) as enrich:
        await _service(store_telegraph=False, store_document=True, store_database=True).process_item(item)

    enrich.assert_awaited_once_with(
        item,
        celery_app=celery_app,
        timeout=common.settings.DOWNLOAD_VIDEO_TIMEOUT,
        store_telegraph=False,
        store_document=True,
        store_database=True,
    )


@pytest.mark.asyncio
async def test_upload_document_keeps_local_file_when_upload_fails(tmp_path):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"pdf")
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=MagicMock(upload_fileobj=AsyncMock(side_effect=OSError("down"))))
    client.__aexit__ = AsyncMock(return_value=False)
    with patch.object(s3.session, "client", return_value=client):
        with pytest.raises(s3.ExternalServiceError):
            await s3.upload_document(str(pdf))

    assert pdf.exists()


@pytest.mark.asyncio
async def test_upload_document_removes_local_file_after_upload(tmp_path):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"pdf")
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=MagicMock(upload_fileobj=AsyncMock()))
    client.__aexit__ = AsyncMock(return_value=False)
    with patch.object(s3.session, "client", return_value=client):
        url = await s3.upload_document(str(pdf))

    assert url.startswith("https://") and "/documents/" in url and url.endswith("/a.pdf")
    assert not pdf.exists()


@pytest.mark.asyncio
async def test_inoreader_item_is_scraped_with_its_own_category():
    item = {
        "aurl": "https://blog.example.com/post",
        "title": "Post",
        "author": "Blog",
        "author_url": "https://blog.example.com",
        "content": '<p>Hello</p><img src="https://blog.example.com/a.jpg">',
        "category": "news",
        "message": "note",
        "timestamp": 1700000000,
    }
    callback = AsyncMock()
    with patch.object(common, "enrich", AsyncMock(side_effect=lambda i, **_: i)):
        await process_inoreader_data([item], True, "-100", message_callback=callback)

    result, chat_id = callback.await_args.args
    assert chat_id == "-100"
    assert result["category"] == "news"
    assert result["message"] == "note"
    assert result["media_files"][0]["url"] == "https://blog.example.com/a.jpg"
