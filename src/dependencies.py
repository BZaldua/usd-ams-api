from functools import lru_cache

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings
from src.database.connection import db_manager
from src.manager import UsdAMS
from src.preview import (
    BlenderPreviewRenderer,
    BlenderProxyGenerator,
    PreviewRendererProtocol,
    ProxyGeneratorProtocol,
)
from src.storage.client import ObjectStorageClient


async def get_db_session():
    """FastAPI dependency yielding a database session context."""
    async with db_manager.get_session() as session:
        yield session


@lru_cache(maxsize=1)
def get_storage_client() -> ObjectStorageClient:
    """Return a cached singleton ObjectStorageClient to avoid per-request boto3 init."""
    return ObjectStorageClient()


@lru_cache(maxsize=1)
def get_preview_renderer() -> PreviewRendererProtocol | None:
    """Return a cached BlenderPreviewRenderer when preview generation is enabled."""
    if not settings.PREVIEW_ENABLED:
        return None
    return BlenderPreviewRenderer()


@lru_cache(maxsize=1)
def get_proxy_generator() -> ProxyGeneratorProtocol | None:
    """Return a cached BlenderProxyGenerator when proxy generation is enabled."""
    if not settings.PROXY_ENABLED:
        return None
    return BlenderProxyGenerator()


def create_usd_ams(session: AsyncSession) -> UsdAMS:
    return UsdAMS(
        session,
        get_storage_client(),
        preview_renderer=get_preview_renderer(),
        proxy_generator=get_proxy_generator(),
    )


async def get_usd_ams(session: AsyncSession = Depends(get_db_session)) -> UsdAMS:
    """Provides a request-scoped UsdAMS instance sharing cached storage and preview clients."""
    return create_usd_ams(session)
