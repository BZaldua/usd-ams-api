from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from config.settings import settings


class DatabaseManager:
    def __init__(self):
        self.engine = create_engine(
            settings.DB_URL, connect_args=getattr(settings, "DB_CONNECT_ARGS", {})
        )
        self.session = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)

    def get_session(self) -> Session:
        return self.session()


db_manager = DatabaseManager()
