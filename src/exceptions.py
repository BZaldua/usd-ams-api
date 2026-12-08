import re
from typing import Any, Sequence


class AssetNotFoundError(Exception):
    def __init__(self, asset_identifier: int | str):
        self.message = f"Asset '{asset_identifier}' does not exist."
        super().__init__(self.message)


class AssetConflictError(Exception):
    def __init__(self, asset_name: str, existing_type: str, requested_type: str):
        self.message = (
            f"Asset '{asset_name}' already exists with type '{existing_type}', "
            f"cannot recreate as '{requested_type}'."
        )
        super().__init__(self.message)


class DepartmentNotFoundError(Exception):
    def __init__(
        self, department_name: str | None = None, asset_id: int | None = None
    ):
        if department_name and asset_id is not None:
            self.message = (
                f"Department '{department_name}' does not exist for asset '{asset_id}'."
            )
        else:
            self.message = "Requested department does not exist."
        super().__init__(self.message)


class VersionsNotFoundError(Exception):
    def __init__(
        self,
        asset_name: str,
        department_name: str,
        version_number: int | None = None,
    ):
        if version_number is not None:
            self.message = (
                f"Version '{version_number}' for asset '{asset_name}' "
                f"and department '{department_name}' does not exist."
            )
        else:
            self.message = (
                f"'{asset_name}' assets' department '{department_name}' "
                f"does not have any version."
            )
        super().__init__(self.message)


class UnsupportedFileExtensionError(Exception):
    def __init__(self, extension: str):
        if extension:
            self.message = f"Sent file extension '.{extension}' is not supported."
        else:
            self.message = "Sent file does not have a supported USD extension."
        super().__init__(self.message)


class FileTooLargeError(Exception):
    def __init__(self, max_bytes: int):
        max_mb = max_bytes / (1024 * 1024)
        self.message = f"Uploaded file exceeds maximum allowed size of {max_mb:.1f} MB."
        super().__init__(self.message)


class ReviewStatusChangeNotAllowedError(Exception):
    def __init__(self, old_status: str, new_status: str):
        self.message = (
            f"Review status transition from '{old_status}' to '{new_status}' is not allowed."
        )
        super().__init__(self.message)


class UsdValidationError(Exception):
    def __init__(self, errors: Sequence[Any]):
        self.message = "File is not correctly formed."
        super().__init__(self.message)
        self.errors = self._parse_errors(errors)

    def _parse_errors(self, validation_errors: Sequence[Any]) -> list[dict[str, Any]]:
        parsed_list = []
        for error in validation_errors:
            if isinstance(error, dict):
                parsed_list.append(
                    {
                        "severity": error.get("severity", "Error"),
                        "rule": error.get("rule", "PipelineCheck"),
                        "prim_path": error.get("prim_path"),
                        "message": error.get("message", ""),
                    }
                )
                continue

            raw_type = str(error.GetType())
            clean_type = raw_type.split(".")[-1]

            raw_id = (
                error.GetIdentifier().GetString()
                if hasattr(error.GetIdentifier(), "GetString")
                else str(error.GetIdentifier())
            )
            parts = raw_id.split(":")
            rule_name = parts[-1] if parts else raw_id

            raw_msg = error.GetMessage()
            prim_match = re.search(r"<(/[^>]+)>", raw_msg)
            prim_path = prim_match.group(1) if prim_match else None

            parsed_list.append(
                {
                    "severity": clean_type,
                    "rule": rule_name,
                    "prim_path": prim_path,
                    "message": self._clean_message(raw_msg),
                }
            )
        return parsed_list

    def _clean_message(self, message: str) -> str:
        cleaned = re.sub(r"<[^>]+>", "", message)
        return " ".join(cleaned.split()).capitalize()


class MasterFileNotFoundError(Exception):
    def __init__(self, required_dependencies: list[str] | None = None):
        if required_dependencies:
            deps = ", ".join(required_dependencies)
            self.message = (
                f"Requested master file is not yet available. "
                f"Approved versions are required for: {deps}."
            )
        else:
            self.message = "Requested master file is not yet available."
        super().__init__(self.message)


class StorageFileNotFoundError(Exception):
    def __init__(self, filepath: str):
        self.message = f"Asset file {filepath} not found."
        super().__init__(self.message)
