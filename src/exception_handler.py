import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from src.exceptions import (
    AssetConflictError,
    AssetNotFoundError,
    DepartmentNotFoundError,
    FileTooLargeError,
    MasterFileNotFoundError,
    ReviewStatusChangeNotAllowedError,
    StorageFileNotFoundError,
    UnsupportedFileExtensionError,
    UsdValidationError,
    VersionsNotFoundError,
)

logger = logging.getLogger(__name__)


async def asset_not_found_handler(req: Request, exc: AssetNotFoundError):
    return JSONResponse(status_code=404, content={"message": exc.message})


async def asset_conflict_handler(req: Request, exc: AssetConflictError):
    return JSONResponse(status_code=409, content={"message": exc.message})


async def department_not_found_handler(req: Request, exc: DepartmentNotFoundError):
    return JSONResponse(status_code=404, content={"message": exc.message})


async def versions_not_found_handler(req: Request, exc: VersionsNotFoundError):
    return JSONResponse(status_code=404, content={"message": exc.message})


async def unsupported_file_extension_handler(
    req: Request, exc: UnsupportedFileExtensionError
):
    return JSONResponse(status_code=422, content={"message": exc.message})


async def file_too_large_handler(req: Request, exc: FileTooLargeError):
    return JSONResponse(status_code=413, content={"message": exc.message})


async def review_status_change_not_allowed_handler(
    req: Request, exc: ReviewStatusChangeNotAllowedError
):
    return JSONResponse(status_code=400, content={"message": exc.message})


async def usd_validation_handler(req: Request, exc: UsdValidationError):
    return JSONResponse(
        status_code=400, content={"message": exc.message, "details": exc.errors}
    )


async def value_error_handler(req: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"message": str(exc)})


async def integrity_error_handler(req: Request, exc: IntegrityError):
    logger.warning("Database integrity conflict on %s: %s", req.url.path, exc)
    return JSONResponse(
        status_code=409,
        content={"message": "Resource conflict due to concurrent modification or duplicate data."},
    )


async def master_file_not_ready_exception_handler(
    req: Request, exc: MasterFileNotFoundError
):
    return JSONResponse(status_code=404, content={"message": exc.message})


async def storage_file_not_found_exception_handler(
    req: Request, exc: StorageFileNotFoundError
):
    return JSONResponse(status_code=404, content={"message": exc.message})


async def universal_exception_handler(req: Request, exc: Exception):
    logger.exception("Unhandled exception on %s %s", req.method, req.url.path, exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"message": "Some internal error happened, please contact the administrator."},
    )


def register_exception_handlers(app: FastAPI):
    app.add_exception_handler(AssetNotFoundError, asset_not_found_handler)
    app.add_exception_handler(AssetConflictError, asset_conflict_handler)
    app.add_exception_handler(DepartmentNotFoundError, department_not_found_handler)
    app.add_exception_handler(VersionsNotFoundError, versions_not_found_handler)
    app.add_exception_handler(
        UnsupportedFileExtensionError, unsupported_file_extension_handler
    )
    app.add_exception_handler(FileTooLargeError, file_too_large_handler)
    app.add_exception_handler(
        ReviewStatusChangeNotAllowedError, review_status_change_not_allowed_handler
    )
    app.add_exception_handler(UsdValidationError, usd_validation_handler)
    app.add_exception_handler(ValueError, value_error_handler)
    app.add_exception_handler(IntegrityError, integrity_error_handler)
    app.add_exception_handler(
        MasterFileNotFoundError, master_file_not_ready_exception_handler
    )
    app.add_exception_handler(
        StorageFileNotFoundError, storage_file_not_found_exception_handler
    )
    app.add_exception_handler(Exception, universal_exception_handler)
