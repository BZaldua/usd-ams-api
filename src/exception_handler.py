import logging
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from src.exceptions import (
    AmsError,
    AssetConflictError,
    AssetNotFoundError,
    DepartmentNotFoundError,
    DiffImageNotFoundError,
    FileTooLargeError,
    MasterFileNotFoundError,
    PreviewNotFoundError,
    ReviewStatusChangeNotAllowedError,
    StorageFileNotFoundError,
    UnsupportedFileExtensionError,
    UsdValidationError,
    VersionsNotFoundError,
)

logger = logging.getLogger(__name__)

_STATUS_MAP: list[tuple[type[AmsError], int]] = [
    (AssetNotFoundError, 404),
    (DepartmentNotFoundError, 404),
    (VersionsNotFoundError, 404),
    (MasterFileNotFoundError, 404),
    (PreviewNotFoundError, 404),
    (DiffImageNotFoundError, 404),
    (StorageFileNotFoundError, 404),
    (AssetConflictError, 409),
    (UnsupportedFileExtensionError, 422),
    (FileTooLargeError, 413),
    (ReviewStatusChangeNotAllowedError, 400),
]


def _make_message_handler(status_code: int) -> Callable:
    """Create a uniform JSON exception handler for standard AmsError subclasses."""

    async def _handler(req: Request, exc: AmsError) -> JSONResponse:
        return JSONResponse(status_code=status_code, content={"message": exc.message})

    return _handler


async def usd_validation_handler(req: Request, exc: UsdValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=400, content={"message": exc.message, "details": exc.errors}
    )


async def value_error_handler(req: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"message": str(exc)})


async def integrity_error_handler(req: Request, exc: IntegrityError) -> JSONResponse:
    logger.warning("Database integrity conflict on %s: %s", req.url.path, exc)
    return JSONResponse(
        status_code=409,
        content={
            "message": "Resource conflict due to concurrent modification or duplicate data."
        },
    )


async def universal_exception_handler(req: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "Unhandled exception on %s %s", req.method, req.url.path, exc_info=exc
    )
    return JSONResponse(
        status_code=500,
        content={
            "message": "Some internal error happened, please contact the administrator."
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register domain, validation, and fallback exception handlers on the FastAPI app."""
    for exc_cls, status_code in _STATUS_MAP:
        app.add_exception_handler(exc_cls, _make_message_handler(status_code))

    app.add_exception_handler(UsdValidationError, usd_validation_handler)
    app.add_exception_handler(ValueError, value_error_handler)
    app.add_exception_handler(IntegrityError, integrity_error_handler)
    app.add_exception_handler(Exception, universal_exception_handler)
