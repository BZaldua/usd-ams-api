import os
from pathlib import Path

class Settings:
    # Database
    DB_URL: str = os.getenv("DB_URL")

    # Object Storage Config
    STORAGE_ENDPOINT: str = os.getenv("OBJECT_STORAGE_ENDPOINT", "localhost:9000")
    STORAGE_ACCESS_KEY: str = os.getenv("OBJECT_STORAGE_ACCESS_KEY")
    STORAGE_SECRET_KEY: str = os.getenv("OBJECT_STORAGE_SECRET_KEY")
    STORAGE_SECURE: bool = os.getenv("OBJECT_STORAGE_SECURE", "False").lower() in ("true", "1")
    STORAGE_BUCKET_NAME: str = os.getenv("OBJECT_STORAGE_BUCKET_NAME", "ams")

    # Local Cache Workspace
    WORKSPACE_CACHE: Path = Path(os.getenv("CACHE_DIR", "./.ams-cache"))

    # Cache
    REDIS_HOST: str = os.getenv("REDIS_HOST", "localhost:6379")
    WORKER_DB: str = os.getenv("WORKER_DB", "0")
    
    redis_base = REDIS_HOST if REDIS_HOST.startswith("redis://") else f"redis://{REDIS_HOST}"
    
    CELERY_BROKER_URL: str = f"{redis_base}/{WORKER_DB}"
    CELERY_IMPORTS: tuple = ("src.worker.tasks",)

    # Master build dependencies
    MASTER_DEPENDENCIES: list[str] = os.getenv("MASTER_DEPENDENCIES", ["model", "rig"])


settings = Settings()
settings.WORKSPACE_CACHE.mkdir(parents=True, exist_ok=True)
