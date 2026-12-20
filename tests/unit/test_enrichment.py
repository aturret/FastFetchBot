"""Tests for the parts of packages/shared/fastfetchbot_shared/services/enrichment.py that the
async worker tests (tests/unit/async_worker/test_enrichment*.py) do not reach."""

from unittest.mock import AsyncMock, patch

import pytest

from fastfetchbot_shared.services.enrichment import enrich

PDF_EXPORT = "fastfetchbot_shared.services.file_export.pdf_export.PdfExport"
SAVE = "fastfetchbot_shared.database.mongodb.cache.save_metadata"


def _item():
    return {"title": " T ", "content": "<p>c</p>", "telegraph_url": "", "media_files": [], "message_type": "short"}


async def _enrich(item, **kwargs):
    defaults = dict(
        celery_app="celery", timeout=5, store_telegraph=False, store_document=True, store_database=False
    )
    return await enrich(item, **{**defaults, **kwargs})


@pytest.mark.asyncio
async def test_pdf_uses_injected_celery_app_and_uploader():
    upload = AsyncMock(return_value="https://cdn/a.pdf")
    with patch(PDF_EXPORT) as pdf:
        pdf.return_value.export = AsyncMock(return_value="/tmp/a.pdf")
        result = await _enrich(_item(), upload_document=upload)

    assert pdf.call_args.kwargs["celery_app"] == "celery"
    assert pdf.call_args.kwargs["timeout"] == 5
    upload.assert_awaited_once_with("/tmp/a.pdf")
    assert result["media_files"] == [{"media_type": "document", "url": "https://cdn/a.pdf", "caption": ""}]


@pytest.mark.asyncio
async def test_failed_upload_keeps_the_local_pdf():
    with patch(PDF_EXPORT) as pdf:
        pdf.return_value.export = AsyncMock(return_value="/tmp/a.pdf")
        result = await _enrich(_item(), upload_document=AsyncMock(side_effect=RuntimeError("s3 down")))

    assert result["media_files"][0]["url"] == "/tmp/a.pdf"


@pytest.mark.asyncio
async def test_title_is_stripped_before_saving():
    saved = []
    with patch(PDF_EXPORT) as pdf, patch(SAVE, AsyncMock(side_effect=lambda i: saved.append(i["title"]))):
        pdf.return_value.export = AsyncMock(return_value="/tmp/a.pdf")
        await _enrich(_item(), store_database=True)

    assert saved == ["T"]
