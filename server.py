from contextlib import asynccontextmanager
import os

from dotenv import load_dotenv

load_dotenv()

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config.settings import settings
from src.api.router import router
from src.database.connection import db_manager
from src.exception_handler import register_exception_handlers


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_workspace_cache()
    yield
    await db_manager.dispose()


app = FastAPI(
    title="UsdAMS - USD Asset Management API",
    description="REST server to manage, versionate and check OpenUSD metadata files.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
register_exception_handlers(app)

if __name__ == "__main__":
    uvicorn.run(
        "server:app",
        host="0.0.0.0",
        port=8000,
        reload=os.getenv("APP_RELOAD", "False").lower() in ("true", "1"),
    )
