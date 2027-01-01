from celery import Celery
from worker_core.config import settings

app = Celery(
    "fastfetchbot_worker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
)

app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    task_time_limit=660,  # hard limit slightly above download timeout
    task_soft_time_limit=600,
    # Recycle each pool process after this many tasks, so memory that yt-dlp
    # and ffmpeg runs leave behind in the long-lived process doesn't accumulate.
    worker_max_tasks_per_child=50,
    result_expires=3600,
)

# Auto-discover tasks
app.autodiscover_tasks(["worker_core"])
