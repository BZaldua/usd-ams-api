from dotenv import load_dotenv

load_dotenv()

from celery import Celery

from config.settings import settings

worker_app = Celery("usd_builder")
worker_app.conf.update(
    broker_url=settings.CELERY_BROKER_URL,
    imports=settings.CELERY_IMPORTS,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
)
