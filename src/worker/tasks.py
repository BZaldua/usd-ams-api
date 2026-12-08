import asyncio

import redis
from celery.utils.log import get_task_logger
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from config.settings import settings
from src.dependencies import create_usd_ams

from .worker import worker_app

logger = get_task_logger(__name__)


@worker_app.task(
    name="tasks.build_master",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def build_master(self, asset_id: int) -> str | None:
    redis_client = redis.Redis.from_url(settings.CELERY_BROKER_URL)
    lock = redis_client.lock(f"lock:build_master:{asset_id}", timeout=120, blocking_timeout=30)
    acquired = lock.acquire(blocking=True)
    if not acquired:
        raise RuntimeError(f"Could not acquire build_master lock for asset_id={asset_id}")

    try:
        return asyncio.run(_run_build_master(asset_id))
    except Exception as exc:
        logger.error(
            "Failed to execute build_master task for asset_id=%s: %s", asset_id, exc
        )
        raise
    finally:
        try:
            lock.release()
        except redis.exceptions.LockError:
            pass
        redis_client.close()


async def _run_build_master(asset_id: int) -> str | None:
    if not settings.DB_URL:
        raise ValueError("settings.DB_URL is not configured for worker execution.")

    engine = create_async_engine(settings.DB_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
        expire_on_commit=False,
    )
    try:
        async with session_factory() as session:
            ams = create_usd_ams(session)
            logger.info("Triggering master build via UsdAMS for asset_id=%s", asset_id)
            return await ams.build_master_usd(asset_id)
    finally:
        await engine.dispose()
