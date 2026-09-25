class AssetNotFoundError(Exception):
    def __init__(self, asset_name: str):
        self.message = f"Asset '{asset_name}' does not exist."


class DepartmentNotFoundError(Exception):
    def __init__(self, asset_name: str, department_name: str):
        self.message = (
            f"No '{department_name}' department found for asset '{asset_name}'."
        )


class VersionsNotFoundError(Exception):
    def __init__(self, asset_name: str, department_name: str):
        self.message = f"'{asset_name}' assets' department '{department_name}' does not have any version."


class UnsupportedFileExtensionError(Exception):
    def __init__(self, extension: str):
        self.message = f"Sent file extension '.{extension}' is not supported."
