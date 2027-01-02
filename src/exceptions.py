import re
from typing import Any, Sequence


class AmsError(Exception):
    """Base domain exception that ensures str(exc) exposes the error message."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class AssetNotFoundError(AmsError):
    def __init__(self, asset_identifier: int | str):
        super().__init__(f"Asset '{asset_identifier}' does not exist.")


class AssetConflictError(AmsError):
    def __init__(self, asset_name: str, existing_type: str, requested_type: str):
        super().__init__(
            f"Asset '{asset_name}' already exists with type '{existing_type}', "
            f"cannot recreate as '{requested_type}'."
        )


class DepartmentNotFoundError(AmsError):
    def __init__(
        self, department_name: str | None = None, asset_id: int | None = None
    ):
        if department_name and asset_id is not None:
            msg = f"Department '{department_name}' does not exist for asset '{asset_id}'."
        else:
            msg = "Requested department does not exist."
        super().__init__(msg)


class VersionsNotFoundError(AmsError):
    def __init__(
        self,
        asset_name: str,
        department_name: str,
        version_number: int | None = None,
        variant_name: str | None = None,
    ):
        variant_label = (
            f" (variant '{variant_name}')"
            if variant_name and variant_name != "default"
            else ""
        )
        if version_number is not None:
            msg = (
                f"Version '{version_number}' for asset '{asset_name}' "
                f"and department '{department_name}'{variant_label} does not exist."
            )
        else:
            msg = (
                f"'{asset_name}' assets' department '{department_name}'{variant_label} "
                f"does not have any version."
            )
        super().__init__(msg)


class UnsupportedFileExtensionError(AmsError):
    def __init__(self, extension: str):
        msg = (
            f"Sent file extension '.{extension}' is not supported."
            if extension
            else "Sent file does not have a supported USD extension."
        )
        super().__init__(msg)


class FileTooLargeError(AmsError):
    def __init__(self, max_bytes: int):
        max_mb = max_bytes / (1024 * 1024)
        super().__init__(
            f"Uploaded file exceeds maximum allowed size of {max_mb:.1f} MB."
        )


class ReviewStatusChangeNotAllowedError(AmsError):
    def __init__(self, old_status: str, new_status: str):
        super().__init__(
            f"Review status transition from '{old_status}' to '{new_status}' is not allowed."
        )


class UsdValidationError(AmsError):
    def __init__(self, errors: Sequence[Any]):
        super().__init__("File is not correctly formed.")
        self.errors = self._parse_errors(errors)

    def _parse_errors(self, validation_errors: Sequence[Any]) -> list[dict[str, Any]]:
        return [
            self._normalize_dict_error(error)
            if isinstance(error, dict)
            else self._parse_usd_validation_error(error)
            for error in validation_errors
        ]

    @staticmethod
    def _normalize_dict_error(error: dict[str, Any]) -> dict[str, Any]:
        return {
            "severity": error.get("severity", "Error"),
            "rule": error.get("rule", "PipelineCheck"),
            "prim_path": error.get("prim_path"),
            "message": error.get("message", ""),
        }

    def _parse_usd_validation_error(self, error: Any) -> dict[str, Any]:
        raw_type = str(error.GetType())
        clean_type = raw_type.split(".")[-1]

        identifier = error.GetIdentifier()
        raw_id = (
            identifier.GetString()
            if hasattr(identifier, "GetString")
            else str(identifier)
        )
        parts = raw_id.split(":")
        rule_name = parts[-1] if parts else raw_id

        raw_msg = error.GetMessage()
        prim_match = re.search(r"<(/[^>]+)>", raw_msg)
        prim_path = prim_match.group(1) if prim_match else None

        return {
            "severity": clean_type,
            "rule": rule_name,
            "prim_path": prim_path,
            "message": self._clean_message(raw_msg),
        }

    @staticmethod
    def _clean_message(message: str) -> str:
        cleaned = re.sub(r"<[^>]+>", "", message)
        return " ".join(cleaned.split()).capitalize()


class MasterFileNotFoundError(AmsError):
    def __init__(
        self,
        required_dependencies: list[str] | None = None,
        version_number: int | None = None,
    ):
        if version_number is not None:
            msg = f"Requested master assembly version 'v{version_number:03d}' does not exist."
        elif required_dependencies:
            deps = ", ".join(required_dependencies)
            msg = (
                f"Requested master file is not yet available. "
                f"Approved versions are required for: {deps}."
            )
        else:
            msg = "Requested master file is not yet available."
        super().__init__(msg)


class StorageFileNotFoundError(AmsError):
    def __init__(self, filepath: str):
        super().__init__(f"Asset file {filepath} not found.")


class PreviewNotFoundError(AmsError):
    def __init__(self, asset_identifier: int | str):
        super().__init__(
            f"No rendered turntable preview is available for asset '{asset_identifier}'."
        )


class DiffImageNotFoundError(AmsError):
    def __init__(self, asset_identifier: int | str, v1: int, v2: int):
        super().__init__(
            f"No side-by-side comparison image is available for asset "
            f"'{asset_identifier}' (v{v1:03d} vs v{v2:03d})."
        )
