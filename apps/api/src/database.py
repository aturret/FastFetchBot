from fastfetchbot_shared.database.mongodb import init_mongodb, close_mongodb
from src.config import settings


async def startup() -> None:
    await init_mongodb(settings.MONGODB_URL, settings.MONGODB_DATABASE)


async def shutdown() -> None:
    await close_mongodb()
