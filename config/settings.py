import json
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _parse_csv_env(env_var: str, default: list[str]) -> list[str]:
    raw_value = os.getenv(env_var)
    if not raw_value:
        return list(default)
    return [item.strip() for item in raw_value.split(",") if item.strip()]


def _parse_json_dict_env(env_var: str, default: dict[str, str]) -> dict[str, str]:
    raw_value = os.getenv(env_var)
    if not raw_value:
        return dict(default)
    parsed = json.loads(raw_value)
    if not isinstance(parsed, dict):
        raise ValueError(f"Environment variable '{env_var}' must be a JSON object.")
    return {str(k).strip().lower(): str(v).strip() for k, v in parsed.items()}


class Settings:
    # Database
    DB_URL: str | None = os.getenv("DB_URL")

    # Object Storage Config
    STORAGE_ENDPOINT: str = os.getenv("OBJECT_STORAGE_ENDPOINT", "localhost:9000")
    STORAGE_ACCESS_KEY: str | None = os.getenv("OBJECT_STORAGE_ACCESS_KEY")
    STORAGE_SECRET_KEY: str | None = os.getenv("OBJECT_STORAGE_SECRET_KEY")
    STORAGE_SECURE: bool = os.getenv("OBJECT_STORAGE_SECURE", "False").lower() in (
        "true",
        "1",
    )
    STORAGE_BUCKET_NAME: str = os.getenv("OBJECT_STORAGE_BUCKET_NAME", "ams")
    PRESIGNED_URL_EXPIRY_SECONDS: int = int(
        os.getenv("PRESIGNED_URL_EXPIRY_SECONDS", "3600")
    )

    # Local Cache Workspace
    WORKSPACE_CACHE: Path = Path(os.getenv("CACHE_DIR", "./.ams-cache"))
    MAX_UPLOAD_BYTES: int = int(os.getenv("MAX_UPLOAD_BYTES", str(500 * 1024 * 1024)))

    # CORS
    CORS_ORIGINS: list[str] = _parse_csv_env("CORS_ORIGINS", ["http://localhost:3000"])

    # Cache & Worker
    REDIS_HOST: str = os.getenv("REDIS_HOST", "localhost:6379")
    WORKER_DB: str = os.getenv("WORKER_DB", "0")
    CELERY_BROKER_URL: str = (
        f"{REDIS_HOST if REDIS_HOST.startswith('redis://') else f'redis://{REDIS_HOST}'}/{WORKER_DB}"
    )
    CELERY_IMPORTS: tuple[str, ...] = ("src.worker.tasks",)

    # Master build dependencies & OpenUSD LIVRPS strength order (strongest first)
    MASTER_DEPENDENCIES: list[str] = _parse_csv_env(
        "MASTER_DEPENDENCIES", ["model", "rig"]
    )
    LAYER_STRENGTH_ORDER: list[str] = _parse_csv_env(
        "LAYER_STRENGTH_ORDER", ["anim", "cfx", "rig", "lookdev", "model"]
    )

    # VariantSets & Proxy mesh generation
    DEPARTMENT_VARIANT_SETS: dict[str, str] = _parse_json_dict_env(
        "DEPARTMENT_VARIANT_SETS", {"model": "geo", "lookdev": "shading"}
    )
    DEFAULT_VARIANT_NAME: str = os.getenv("DEFAULT_VARIANT_NAME", "default")
    PROXY_ENABLED: bool = os.getenv("PROXY_ENABLED", "True").lower() in (
        "true",
        "1",
    )
    PROXY_DECIMATE_RATIO: float = float(os.getenv("PROXY_DECIMATE_RATIO", "0.15"))

    # Studio OpenUSD pipeline standards
    STUDIO_UP_AXIS: str = os.getenv("STUDIO_UP_AXIS", "Y").upper()
    STUDIO_METERS_PER_UNIT: float = float(os.getenv("STUDIO_METERS_PER_UNIT", "1.0"))
    STRICT_STAGE_METRICS: bool = os.getenv("STRICT_STAGE_METRICS", "True").lower() in (
        "true",
        "1",
    )

    # Preview rendering (Blender headless turntable GIF)
    PREVIEW_ENABLED: bool = os.getenv("PREVIEW_ENABLED", "True").lower() in (
        "true",
        "1",
    )
    PREVIEW_STRICT: bool = os.getenv("PREVIEW_STRICT", "False").lower() in (
        "true",
        "1",
    )
    BLENDER_EXECUTABLE: str = os.getenv("BLENDER_EXECUTABLE", "blender")
    BLENDER_RENDER_ENGINE: str = os.getenv(
        "BLENDER_RENDER_ENGINE", "BLENDER_EEVEE_NEXT"
    )
    BLENDER_TIMEOUT_SECONDS: int = int(os.getenv("BLENDER_TIMEOUT_SECONDS", "180"))
    PREVIEW_RESOLUTION_X: int = int(os.getenv("PREVIEW_RESOLUTION_X", "512"))
    PREVIEW_RESOLUTION_Y: int = int(os.getenv("PREVIEW_RESOLUTION_Y", "512"))
    PREVIEW_TURNTABLE_FRAMES: int = int(os.getenv("PREVIEW_TURNTABLE_FRAMES", "24"))
    PREVIEW_TURNTABLE_FPS: int = int(os.getenv("PREVIEW_TURNTABLE_FPS", "12"))
    ALLOWED_DEPENDENCY_EXTENSIONS: set[str] = {
        ".exr",
        ".tx",
        ".png",
        ".jpg",
        ".jpeg",
        ".tif",
        ".tiff",
        ".hdr",
        ".rat",
        ".usd",
        ".usda",
        ".usdc",
    }

    def ensure_workspace_cache(self) -> Path:
        self.WORKSPACE_CACHE.mkdir(parents=True, exist_ok=True)
        return self.WORKSPACE_CACHE


settings = Settings()
