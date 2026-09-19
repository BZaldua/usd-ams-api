import os

from pxr import Sdf


class UsdCore:

    @staticmethod
    def validate_and_extract_metadata(file_path: str) -> dict:
        """Opens Stage and extracts Layer metadata."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"No USD file found in: {file_path}")

        layer = Sdf.Layer.FindOrOpen(file_path)
        if not layer:
            raise ValueError(f"File {file_path} is not an USD file or it is broken.")

        metadata = {
            "usd_format": layer.GetFileExtension(),
            "up_axis": layer.GetColorConfiguration().get("upAxis", "Y"),
        }
        return metadata

    @staticmethod
    def add_metadata(file_path: str, version_string: str, author: str):
        """Inject USD Layer Info metadata."""
        layer = Sdf.Layer.FindOrOpen(file_path)
        if layer:
            layer.comment = f"Version: {version_string}"
            layer.customLayerData = {"version": version_string, "author": author}
            layer.Save()
