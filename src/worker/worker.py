from dotenv import load_dotenv

load_dotenv()

from celery import Celery

from config.settings import settings

worker_app = Celery("usd_builder")
worker_app.conf.update(
    broker_url=settings.CELERY_BROKER_URL, imports=settings.CELERY_IMPORTS
)
