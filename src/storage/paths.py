import posixpath


def sanitize_relative_path(raw_path: str) -> str:
    """Normalize a relative dependency path and block traversal or absolute paths."""
    normalized = raw_path.replace("\\", "/").strip()
    normalized = posixpath.normpath(normalized)
    if (
        not normalized
        or normalized in (".", "..")
        or normalized.startswith("/")
        or normalized.startswith("../")
        or ":" in normalized.split("/")[0]
    ):
        raise ValueError(f"Invalid relative dependency path: '{raw_path}'.")
    return normalized.lstrip("./")


class AssetStoragePaths:
    """Centralizes deterministic, non-destructive S3 object storage key conventions."""

    @staticmethod
    def asset_prefix(asset_name: str) -> str:
        return f"assets/{asset_name}/"

    @staticmethod
    def version_key(
        asset_name: str, department_name: str, version_str: str, ext: str
    ) -> str:
        return (
            f"assets/{asset_name}/{department_name}/"
            f"{asset_name}_{department_name}_{version_str}.{ext}"
        )

    @staticmethod
    def dependency_key(
        asset_name: str, department_name: str, version_str: str, relative_path: str
    ) -> str:
        return (
            f"assets/{asset_name}/{department_name}/dependencies/"
            f"{version_str}/{relative_path}"
        )

    @staticmethod
    def master_key(asset_name: str, master_filename: str) -> str:
        return f"assets/{asset_name}/{master_filename}"

    @staticmethod
    def master_preview_key(asset_name: str, version_str: str) -> str:
        return f"assets/{asset_name}/{asset_name}_master_{version_str}_preview.gif"

    @classmethod
    def from_relative_component(cls, asset_name: str, relative_path: str) -> str:
        return f"{cls.asset_prefix(asset_name)}{relative_path.removeprefix('./')}"

    @classmethod
    def extract_department_folder(cls, asset_name: str, storage_key: str) -> str:
        stripped = storage_key.removeprefix(cls.asset_prefix(asset_name))
        return stripped.split("/", 1)[0] if "/" in stripped else ""
