from typing import Annotated, Optional

from fastapi import APIRouter, Query, Security
from pydantic import BaseModel, ConfigDict

from src.auth import verify_api_key
from src.config import settings
from src.services.scrapers.common import InfoExtractService
from fastfetchbot_shared.utils.logger import logger
from fastfetchbot_shared.utils.parse import get_url_metadata

router = APIRouter(prefix="/scraper")


class UrlQuery(BaseModel):
    url: str
    ban_list: Optional[str] = None  # comma-separated sources

    @property
    def banned_sources(self) -> list[str]:
        return [source.strip() for source in (self.ban_list or "").split(",") if source.strip()]


class ItemQuery(UrlQuery):
    """Options that need a type. Any other query parameter is passed to the scraper as a string."""

    model_config = ConfigDict(extra="allow")

    store_telegraph: Optional[bool] = None
    store_document: Optional[bool] = None
    store_database: Optional[bool] = None
    database_cache_ttl: Optional[int] = None
    force_refresh_cache: bool = False
    include_comments: Optional[bool] = None
    # Video options
    download: Optional[bool] = None
    audio_only: Optional[bool] = None
    hd: Optional[bool] = None
    transcribe: Optional[bool] = None

    def service_options(self) -> dict:
        options = self.model_dump(
            exclude_unset=True,
            exclude={"url", "ban_list", "force_refresh_cache", settings.API_KEY_NAME},
        )
        if self.force_refresh_cache:
            options["database_cache_ttl"] = -1
        return options


@router.post("/getItem", dependencies=[Security(verify_api_key)])
async def get_item_route(query: Annotated[ItemQuery, Query()]):
    options = query.service_options()
    logger.debug(f"get_item_route: url: {query.url}, options: {options}")
    url_metadata = await get_url_metadata(query.url, query.banned_sources)
    result = await InfoExtractService(url_metadata, **options).get_item()
    logger.debug(f"getItem result: {result}")
    return result


@router.post("/getUrlMetadata", dependencies=[Security(verify_api_key)])
async def get_url_metadata_route(query: Annotated[UrlQuery, Query()]):
    url_metadata = await get_url_metadata(query.url, query.banned_sources)
    return url_metadata.to_dict()
