import os

from pxr import Sdf, Usd, UsdGeom


class UsdCore:

    @staticmethod
    def validate_and_extract_metadata(file_path: str) -> dict:
        """Opens Stage and extracts Layer metadata."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"No USD file found in: {file_path}")

        layer = Sdf.Layer.FindOrOpen(file_path)
        if not layer:
            raise ValueError(f"File {file_path} is not a USD file or it is broken.")

        usd_format = layer.fileExtension

        stage = Usd.Stage.Open(layer)
        up_axis = UsdGeom.GetStageUpAxis(stage)

        return {
            "usd_format": usd_format,
            "up_axis": up_axis,
        }

    @staticmethod
    def add_metadata(file_path: str, version_string: str, author: str):
        """Inject USD Layer Info metadata."""
        layer = Sdf.Layer.FindOrOpen(file_path)
        if layer:
            layer.comment = f"Version: {version_string}"
            layer.customLayerData = {"version": version_string, "author": author}
            layer.Save()
