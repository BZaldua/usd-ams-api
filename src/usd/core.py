import os

from pxr import Sdf, Tf, Usd, UsdGeom, UsdValidation


class UsdCore:

    @staticmethod
    def extract_metadata(file_path: str) -> dict:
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

    @staticmethod
    def sanity_check(file_path: str) -> UsdValidation.ValidationErrorVector:
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"No USD file found in: {file_path}")

        try:
            stage = Usd.Stage.Open(file_path)
        except Tf.ErrorException as _:
            raise ValueError("Critical error, USD file could not be parsed.")

        if not stage:
            raise ValueError(f"File {file_path} is not a USD file or it is broken.")

        registry = UsdValidation.ValidationRegistry()
        validators = registry.GetOrLoadAllValidators()
        ctx = UsdValidation.ValidationContext(validators)
        return ctx.Validate(stage)

    @staticmethod
    def create_master(asset_name: str, components: dict) -> str:
        """Create a master USD file combining N components"""
        master_usd_path = f"/tmp/{asset_name}.usda"

        stage = Usd.Stage.CreateNew(master_usd_path)
        root_layer = stage.GetRootLayer()

        for _, file_path in components.items():
            root_layer.subLayerPaths.insert(0, file_path)

        root_layer.Save()
        return master_usd_path
