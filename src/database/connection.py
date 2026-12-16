from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from config.settings import settings


class DatabaseManager:
    def __init__(self):
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    def _init_components(self) -> None:
        if self._engine is None:
            if not settings.DB_URL:
                raise ValueError(
                    "DATABASE_URL (settings.DB_URL) is None or not set. "
                    "Make sure your environment variables or .env file are loaded in this process."
                )

            self._engine = create_async_engine(
                settings.DB_URL,
                pool_pre_ping=True,
                connect_args=getattr(settings, "DB_CONNECT_ARGS", {}),
            )
            self._session_factory = async_sessionmaker(
                autocommit=False,
                autoflush=False,
                bind=self._engine,
                expire_on_commit=False,
            )

    def get_session(self) -> AsyncSession:
        self._init_components()
        return self._session_factory()

    async def dispose(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None


db_manager = DatabaseManager()
