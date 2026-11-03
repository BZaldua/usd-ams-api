from pxr import UsdValidation


class AssetNotFoundError(Exception):
    def __init__(self, asset_name: str):
        self.message = f"Asset '{asset_name}' does not exist."


class DepartmentNotFoundError(Exception):
    def __init__(self):
        self.message = f"Requested department does not exist."


class VersionsNotFoundError(Exception):
    def __init__(self, asset_name: str, department_name: str):
        self.message = f"'{asset_name}' assets' department '{department_name}' does not have any version."


class UnsupportedFileExtensionError(Exception):
    def __init__(self, extension: str):
        self.message = f"Sent file extension '.{extension}' is not supported."


class ReviewStatusChangeNotAllowedError(Exception):
    def __init__(self, old_status: str, new_status: str):
        self.message = (
            f"Review status from '{old_status}' to '{new_status}' not allowed."
        )


class UsdValidationError(Exception):
    def __init__(self, errors: UsdValidation.ValidationErrorVector):
        self.message = "File is not correctly formed."
        self.errors = self._parse_errors(errors)

    def _parse_errors(self, validation_errors) -> list:
        parsed_list = []
        for error in validation_errors:
            raw_type = str(error.GetType())
            clean_type = raw_type.split(".")[-1]

            raw_id = (
                error.GetIdentifier().GetString()
                if hasattr(error.GetIdentifier(), "GetString")
                else str(error.GetIdentifier())
            )
            parts = raw_id.split(":")
            rule_name = parts[-1] if parts else raw_id

            error_data = {
                "severity": clean_type,
                "rule": rule_name,
                "message": self._clean_message(error.GetMessage()),
            }
            parsed_list.append(error_data)
        return parsed_list

    def _clean_message(self, message: str) -> str:
        if "<" in message and ">" in message:
            before_tag = message.split("<")[0]
            after_tag = message.split(">")[1]
            message = before_tag + after_tag

        return " ".join(message.split()).capitalize()


class MasterFileNotFoundError(Exception):
    def __init__(self):
        self.message = (
            f"Requested master file is not yet available. Model or Rig is missing."
        )


class StorageFileNotFoundError(Exception):
    def __init__(self, filepath):
        self.message = f"Asset file {filepath} not found."
