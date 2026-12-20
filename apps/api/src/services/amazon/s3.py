"""Dormant: upload of exported PDFs to S3. Nothing imports this module.

It is disconnected on purpose: public S3 links can reveal who owns the bucket or its domain.
No environment variable turns it on. To use it again, install the API's "s3" extra and pass
``upload_document`` to ``enrich()`` in src/services/scrapers/common.py.
"""

from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import aioboto3
import aiofiles.os
from pydantic_settings import BaseSettings, SettingsConfigDict

from fastfetchbot_shared.exceptions import ExternalServiceError
from fastfetchbot_shared.utils.logger import logger


class S3Settings(BaseSettings):
    """The access keys are read by boto itself (AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY)."""

    model_config = SettingsConfigDict(extra="ignore")

    AWS_S3_BUCKET_NAME: str = ""
    AWS_S3_REGION_NAME: str = ""
    AWS_DOMAIN_HOST: str = ""


settings = S3Settings()
session = aioboto3.Session()


async def upload_document(local_path: str) -> str:
    """Move a local file to S3 and return its URL. The local file is kept if the upload fails."""
    path = Path(local_path)
    key = f"documents/{datetime.now():%Y-%m-%d}/{path.name}"
    try:
        async with session.client("s3") as s3:
            with path.open("rb") as file:
                await s3.upload_fileobj(file, settings.AWS_S3_BUCKET_NAME, key)
    except Exception as e:
        raise ExternalServiceError(f"Failed to upload {path.name} to S3") from e
    logger.info(f"Uploaded {key} to S3")
    await aiofiles.os.remove(path)
    host = (
        settings.AWS_DOMAIN_HOST
        or f"{settings.AWS_S3_BUCKET_NAME}.s3.{settings.AWS_S3_REGION_NAME}.amazonaws.com"
    )
    return f"https://{host}/{quote(key)}"
