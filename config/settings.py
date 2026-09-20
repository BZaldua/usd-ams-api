import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


class Settings:
    # Database
    DB_URL: str = os.getenv("DB_URL")

    # Object Storage Config
    STORAGE_ENDPOINT: str = os.getenv("OBJECT_STORAGE_ENDPOINT", "localhost:9000")
    STORAGE_ACCESS_KEY: str = os.getenv("OBJECT_STORAGE_ACCESS_KEY")
    STORAGE_SECRET_KEY: str = os.getenv("OBJECT_STORAGE_SECRET_KEY")
    STORAGE_SECURE: bool = os.getenv("OBJECT_STORAGE_SECURE", "False").lower() in (
        "true",
        "1",
    )
    STORAGE_BUCKET_NAME: str = os.getenv("OBJECT_STORAGE_BUCKET_NAME", "ams")

    # Local Cache Workspace
    WORKSPACE_CACHE: Path = Path(os.getenv("CACHE_DIR", "./.ams-cache"))


settings = Settings()
settings.WORKSPACE_CACHE.mkdir(parents=True, exist_ok=True)
