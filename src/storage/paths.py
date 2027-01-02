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
        asset_name: str,
        department_name: str,
        version_str: str,
        ext: str,
        variant_name: str = "default",
    ) -> str:
        return (
            f"assets/{asset_name}/{department_name}/variants/{variant_name}/"
            f"{version_str}/{asset_name}_{department_name}_{variant_name}_{version_str}.{ext}"
        )

    @staticmethod
    def proxy_key(
        asset_name: str,
        variant_name: str,
        version_str: str,
        department_name: str = "model",
    ) -> str:
        return (
            f"assets/{asset_name}/{department_name}/variants/{variant_name}/"
            f"{version_str}/{asset_name}_{department_name}_{variant_name}_{version_str}_proxy.usdc"
        )

    @staticmethod
    def dependency_key(
        asset_name: str,
        department_name: str,
        version_str: str,
        relative_path: str,
        variant_name: str = "default",
    ) -> str:
        return (
            f"assets/{asset_name}/{department_name}/variants/{variant_name}/"
            f"{version_str}/{relative_path}"
        )

    @staticmethod
    def master_key(asset_name: str, master_filename: str) -> str:
        return f"assets/{asset_name}/{master_filename}"

    @staticmethod
    def master_preview_key(asset_name: str, version_str: str) -> str:
        return f"assets/{asset_name}/{asset_name}_master_{version_str}_preview.gif"

    @staticmethod
    def master_diff_image_key(
        asset_name: str,
        v1_str: str,
        v2_str: str,
        variants_slug: str | None = None,
    ) -> str:
        suffix = f"_{variants_slug}" if variants_slug else ""
        return (
            f"assets/{asset_name}/diffs/"
            f"{asset_name}_master_{v1_str}_vs_{v2_str}{suffix}.png"
        )

    @staticmethod
    def version_diff_image_key(
        asset_name: str,
        department_name: str,
        v1_str: str,
        v2_str: str,
        variants_slug: str | None = None,
    ) -> str:
        suffix = f"_{variants_slug}" if variants_slug else ""
        return (
            f"assets/{asset_name}/{department_name}/diffs/"
            f"{asset_name}_{department_name}_{v1_str}_vs_{v2_str}{suffix}.png"
        )

    @classmethod
    def extract_layer_dir(cls, asset_name: str, storage_key: str) -> str:
        """Return the POSIX directory relative to asset root containing a USD layer."""
        stripped = storage_key.removeprefix(cls.asset_prefix(asset_name))
        directory = posixpath.dirname(stripped.replace("\\", "/"))
        return "" if directory in (".", "") else directory

    @classmethod
    def staging_dependency_path(
        cls, asset_name: str, dep_storage_key: str, relative_path: str
    ) -> str:
        """Resolve the local POSIX staging path relative to staging_dir for a dependency."""
        clean_rel = relative_path.replace("\\", "/").removeprefix("./")
        stripped = dep_storage_key.removeprefix(cls.asset_prefix(asset_name)).replace(
            "\\", "/"
        )
        # Legacy layout: {dept}/dependencies/v001/{relative_path} -> {dept}/{relative_path}
        if "/dependencies/" in stripped:
            dept_folder = stripped.split("/", 1)[0]
            return f"{dept_folder}/{clean_rel}" if dept_folder else clean_rel
        # Variant layout: {dept}/variants/{variant}/v001/{relative_path}
        return stripped

    @classmethod
    def from_relative_component(cls, asset_name: str, relative_path: str) -> str:
        return f"{cls.asset_prefix(asset_name)}{relative_path.removeprefix('./')}"

    @classmethod
    def extract_department_folder(cls, asset_name: str, storage_key: str) -> str:
        stripped = storage_key.removeprefix(cls.asset_prefix(asset_name))
        return stripped.split("/", 1)[0] if "/" in stripped else ""

    @classmethod
    def parse_referenced_asset_name(
        cls,
        authored_path: str,
        current_asset_name: str,
        source_storage_key: str | None = None,
    ) -> str | None:
        """Extract a target asset name from cross-asset relative, storage, or ams:// URIs."""
        normalized = authored_path.replace("\\", "/").strip()
        if not normalized:
            return None

        candidate: str | None = None
        if normalized.startswith("ams://assets/"):
            rest = normalized.removeprefix("ams://assets/")
            candidate = rest.split("/", 1)[0] if rest else None
        elif normalized.startswith("assets/"):
            rest = normalized.removeprefix("assets/")
            candidate = rest.split("/", 1)[0] if rest else None
        elif normalized.startswith("../"):
            base_dir = (
                posixpath.dirname(source_storage_key.replace("\\", "/"))
                if source_storage_key
                else cls.asset_prefix(current_asset_name)
            )
            resolved = posixpath.normpath(posixpath.join(base_dir, normalized))
            if resolved.startswith("assets/"):
                rest = resolved.removeprefix("assets/")
                candidate = rest.split("/", 1)[0] if rest else None

        if not candidate or candidate in (".", ".."):
            return None
        return candidate
