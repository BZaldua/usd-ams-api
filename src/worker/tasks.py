import time

from celery.utils.log import get_task_logger

from .worker import worker_app

logger = get_task_logger(__name__)


@worker_app.task
def demo_task() -> str:
    time.sleep(5)
    logger.info("WORKER DONE!")
    return "Done"
