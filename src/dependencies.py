from functools import lru_cache

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.connection import db_manager
from src.manager import UsdAMS
from src.storage.client import ObjectStorageClient


async def get_db_session():
    """FastAPI dependency yielding a database session context."""
    async with db_manager.get_session() as session:
        yield session


@lru_cache(maxsize=1)
def get_storage_client() -> ObjectStorageClient:
    """Return a cached singleton ObjectStorageClient to avoid per-request boto3 init."""
    return ObjectStorageClient()


def create_usd_ams(session: AsyncSession) -> UsdAMS:
    return UsdAMS(session, get_storage_client())


async def get_usd_ams(session: AsyncSession = Depends(get_db_session)) -> UsdAMS:
    """Provides a request-scoped UsdAMS instance sharing the cached storage client."""
    return create_usd_ams(session)
