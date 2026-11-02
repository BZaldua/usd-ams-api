from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from src.exceptions import (
    AssetNotFoundError,
    DepartmentNotFoundError,
    MasterFileNotFoundError,
    ReviewStatusChangeNotAllowedError,
    StorageFileNotFoundError,
    UnsupportedFileExtensionError,
    UsdValidationError,
    VersionsNotFoundError,
)


async def asset_not_found_handler(req: Request, exc: AssetNotFoundError):
    return JSONResponse(status_code=404, content={"message": exc.message})


async def department_not_found_handler(req: Request, exc: DepartmentNotFoundError):
    return JSONResponse(status_code=404, content={"message": exc.message})


async def versions_not_found_handler(req: Request, exc: VersionsNotFoundError):
    return JSONResponse(status_code=404, content={"message": exc.message})


async def unsupported_file_extension_handler(
    req: Request, exc: UnsupportedFileExtensionError
):
    return JSONResponse(status_code=422, content={"message": exc.message})


async def review_status_change_not_allowed_handler(
    req: Request, exc: ReviewStatusChangeNotAllowedError
):
    return JSONResponse(status_code=400, content={"message": exc.message})


async def usd_validation_handler(req: Request, exc: UsdValidationError):
    return JSONResponse(
        status_code=400, content={"message": exc.message, "details": exc.errors}
    )


async def universal_exception_handler(req: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"message": "Some internal error happened, please the administrator."},
    )


async def master_file_not_ready_exception_handler(
    req: Request, exc: MasterFileNotFoundError
):
    return JSONResponse(status_code=404, content={"message": exc.message})


async def storage_file_not_found_exception_handler(
    req: Request, exc: StorageFileNotFoundError
):
    return JSONResponse(status_code=404, content={"message": exc.message})


def register_exception_handlers(app: FastAPI):
    app.add_exception_handler(AssetNotFoundError, asset_not_found_handler)
    app.add_exception_handler(DepartmentNotFoundError, department_not_found_handler)
    app.add_exception_handler(VersionsNotFoundError, versions_not_found_handler)
    app.add_exception_handler(
        UnsupportedFileExtensionError, unsupported_file_extension_handler
    )
    app.add_exception_handler(
        ReviewStatusChangeNotAllowedError, review_status_change_not_allowed_handler
    )
    app.add_exception_handler(UsdValidationError, usd_validation_handler)
    app.add_exception_handler(
        MasterFileNotFoundError, master_file_not_ready_exception_handler
    )
    app.add_exception_handler(
        StorageFileNotFoundError, storage_file_not_found_exception_handler
    )
    app.add_exception_handler(Exception, universal_exception_handler)
