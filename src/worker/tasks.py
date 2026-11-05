import asyncio

from celery.utils.log import get_task_logger

from src.database.connection import db_manager
from src.dependencies import create_usd_ams

from .worker import worker_app

logger = get_task_logger(__name__)


@worker_app.task(name="tasks.build_master")
def build_master(asset_id: int) -> str | None:
    try:
        return asyncio.run(_run_build_master(asset_id))
    except Exception as e:
        logger.error(
            f"Failed to execute build_master task for asset_id={asset_id}: {e}"
        )
        raise e


async def _run_build_master(asset_id: int) -> str | None:
    async with db_manager.get_session() as session:
        ams = create_usd_ams(session)

        logger.info(f"Triggering master build via UsdAMS for asset_id={asset_id}")
        master_key = await ams.build_master_usd(asset_id)

        return master_key
