from fastfetchbot_shared.config import CelerySettings, MongoSettings


class AsyncWorkerSettings(MongoSettings, CelerySettings):
    # ARQ Redis
    ARQ_REDIS_URL: str = "redis://localhost:6379/2"

    # Outbox Redis
    OUTBOX_REDIS_URL: str = "redis://localhost:6379/3"
    OUTBOX_QUEUE_KEY: str = "scrape:outbox"

    # Feature flags
    STORE_TELEGRAPH: bool = True
    STORE_DOCUMENT: bool = False

    # Runtime flag (not loaded from env; set at startup)
    file_id_consumer_ready: bool = False


settings = AsyncWorkerSettings()
