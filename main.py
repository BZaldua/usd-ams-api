import asyncio
import os

from dotenv import load_dotenv

load_dotenv()

from src.manager import UsdAMS


def generate_mock_usd_file(file_path: str):
    """Create basic USD file."""
    from pxr import Usd, UsdGeom

    stage = Usd.Stage.CreateNew(file_path)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
    stage.DefinePrim("/root", "Xform")
    stage.GetRootLayer().Save()


async def main():
    print("--- Starting USD-AMS (USD Asset Management System) ---")
    ams = UsdAMS()

    # 1. Save Asset
    asset_name = "prop_vintage_chair"
    await ams.save_asset(name=asset_name, asset_type="props")
    print(f"[AMS] Asset '{asset_name}' saved.")

    # 2. Create dummy USD file mocking DCC (Blender/Houdini/Maya) output
    mock_local_path = "./temp_chair.usda"
    generate_mock_usd_file(mock_local_path)

    # 3. Mock multiple publish, automatic versioning
    try:
        print("[AMS] Publish Version 1...")
        v1 = await ams.publish_version(
            asset_name=asset_name,
            department_name="model",
            local_usd_path=mock_local_path,
            author="John Doe (Senior Layout)",
            comment="Initial high resolution model.",
        )
        print(f" -> Successfully published. Storage path: {v1.storage_key}")

        print("[AMS] Publish Version 2 (Iteration mock)...")
        v2 = await ams.publish_version(
            asset_name=asset_name,
            department_name="lookdev",
            local_usd_path=mock_local_path,
            author="Jane Smith (Surfacing TD)",
            comment="Fix shading layers and assign materials.",
        )
        print(f" -> Successfully published. Storage path: {v2.storage_key}")

        # 4. Mock Resolver
        local_workspace = "./.ams-cache"
        print(f"[AMS] Resolve latest production version in: {local_workspace}")

        resolved_model_path = await ams.get_latest_version_path(
            asset_name=asset_name, department_name="model", download_dir=local_workspace
        )
        print(f" -> Downloading Model DCC file: {resolved_model_path }")

        resolved_lookdev_path = await ams.get_latest_version_path(
            asset_name=asset_name,
            department_name="lookdev",
            download_dir=local_workspace,
        )
        print(f" -> Downloading Model DCC file: {resolved_lookdev_path }")

    finally:
        # Cleanup
        if os.path.exists(mock_local_path):
            os.remove(mock_local_path)


if __name__ == "__main__":
    asyncio.run(main())
