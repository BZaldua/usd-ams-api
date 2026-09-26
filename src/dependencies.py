from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.connection import db_manager
from src.manager import UsdAMS
from src.storage.client import ObjectStorageClient

storage_client = ObjectStorageClient()


async def get_db_session():
    """FastAPI dependency yielding a database session context."""
    async with db_manager.get_session() as session:
        yield session


async def get_usd_ams(session: AsyncSession = Depends(get_db_session)) -> UsdAMS:
    """Provides a fresh request-scoped UsdAMS instance without local context wrappers."""
    return UsdAMS(session=session, storage_client=storage_client)
