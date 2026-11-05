from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.connection import db_manager
from src.manager import UsdAMS
from src.storage.client import ObjectStorageClient


async def get_db_session():
    """FastAPI dependency yielding a database session context."""
    async with db_manager.get_session() as session:
        yield session


def create_usd_ams(session: AsyncSession) -> UsdAMS:
    storage_client = ObjectStorageClient()
    return UsdAMS(session, storage_client)


async def get_usd_ams(session: AsyncSession = Depends(get_db_session)) -> UsdAMS:
    """Provides a fresh request-scoped UsdAMS instance without local context wrappers."""
    return create_usd_ams(session)
