from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session

from config.settings import settings
from src.database.models import Base


class DatabaseManager:
    def __init__(self):
        self.engine = create_async_engine(
            settings.DB_URL, connect_args=getattr(settings, "DB_CONNECT_ARGS", {})
        )
        self.session = async_sessionmaker(
            autocommit=False, autoflush=False, bind=self.engine, expire_on_commit=False
        )

    async def init_db(self):
        """Start tables."""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    def get_session(self) -> Session:
        return self.session()


db_manager = DatabaseManager()
