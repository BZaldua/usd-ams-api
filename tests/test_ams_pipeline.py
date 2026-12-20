import shutil
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from server import app
from src.database.models import (
    Asset,
    AssetDependency,
    Department,
    MasterAssembly,
    Review,
    Version,
)
from src.dependencies import get_usd_ams
from src.exceptions import AssetConflictError, ReviewStatusChangeNotAllowedError
from src.manager import UsdAMS

RESOURCES_DIR = Path(__file__).resolve().parent.parent / "resources"


class InMemoryStorageClient:
    """Thread-safe in-memory fake satisfying StorageClientProtocol for tests."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def upload_file(self, local_path: str, storage_key: str) -> None:
        self.objects[storage_key] = Path(local_path).read_bytes()

    def download_file(self, storage_key: str, dest_path: str) -> None:
        if storage_key not in self.objects:
            raise FileNotFoundError(f"Missing key {storage_key}")
        Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
        Path(dest_path).write_bytes(self.objects[storage_key])

    def delete_file(self, storage_key: str) -> None:
        self.objects.pop(storage_key, None)

    def file_exists(self, storage_key: str) -> bool:
        return storage_key in self.objects

    def generate_presigned_url(self, storage_key: str, expires_in: int = 3600) -> str:
        return f"https://storage.local/ams/{storage_key}?expires={expires_in}"


def _make_session_mock():
    session = AsyncMock()
    session.add = MagicMock()
    session.begin_nested = MagicMock()
    nested_cm = AsyncMock()
    nested_cm.__aenter__.return_value = None
    nested_cm.__aexit__.return_value = False
    session.begin_nested.return_value = nested_cm
    return session


@pytest.mark.asyncio
async def test_save_asset_conflict_raises_409_equivalent():
    session = _make_session_mock()
    storage = InMemoryStorageClient()
    ams = UsdAMS(session, storage)
    ams.repo.get_asset_by_name = AsyncMock(
        return_value=Asset(id=1, name="mesa_madera", asset_type="prop")
    )

    with pytest.raises(AssetConflictError):
        await ams.save_asset("mesa_madera", "character")


@pytest.mark.asyncio
async def test_publish_version_compensates_storage_on_db_commit_failure(tmp_path: Path):
    session = _make_session_mock()
    session.commit.side_effect = RuntimeError("DB connection lost")
    storage = InMemoryStorageClient()
    ams = UsdAMS(session, storage)

    asset = Asset(id=1, name="mesa_madera", asset_type="prop")
    dept = Department(id=10, asset_id=1, name="model")
    ams.get_or_create_department = AsyncMock(return_value=dept)
    ams.repo.get_latest_version = AsyncMock(return_value=None)

    usd_copy = tmp_path / "mesa.usda"
    shutil.copy(RESOURCES_DIR / "mesa_madera.usda", usd_copy)

    dep_file = tmp_path / "wood.png"
    dep_file.write_bytes(b"fake-png-bytes")

    with pytest.raises(RuntimeError, match="DB connection lost"):
        await ams.publish_version(
            asset=asset,
            department_name="model",
            local_usd_path=str(usd_copy),
            author="John Doe",
            comment="Initial model",
            dependency_files=[("textures/wood.png", str(dep_file), 14)],
        )

    assert storage.objects == {}
    session.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_review_dailies_history_and_celery_trigger_on_approval(monkeypatch):
    session = _make_session_mock()
    storage = InMemoryStorageClient()
    ams = UsdAMS(session, storage)

    asset = Asset(id=1, name="mesa_madera", asset_type="prop")
    dept = Department(id=10, asset_id=1, name="model")
    version = Version(
        id=100,
        department_id=10,
        version_number=1,
        storage_key="assets/mesa_madera/model/mesa_madera_model_v001.usda",
        usd_format="usda",
        up_axis="Y",
        meters_per_unit=1.0,
        checksum_sha256="abc",
        author="John Doe",
        review_status="Pending",
        reviews=[Review(id=1, status="Pending", version_id=100)],
        dependencies=[],
    )

    ams.repo.get_version_by_asset_and_department = AsyncMock(return_value=version)

    async def fake_get_with_review(version_id: int):
        return version

    ams.repo.get_version_with_review = AsyncMock(side_effect=fake_get_with_review)

    sent_tasks = []
    monkeypatch.setattr(
        "src.manager.worker_app.send_task",
        lambda name, args: sent_tasks.append((name, args)),
    )

    # First transition: Pending -> In progress (should NOT trigger build_master)
    await ams.add_review_to_version(asset, dept, 1, "In progress", "Lead", "Checking")
    assert version.review_status == "In progress"
    assert sent_tasks == []

    # Second transition: In progress -> Approved (MUST trigger build_master)
    await ams.add_review_to_version(asset, dept, 1, "Approved", "Supervisor", "LGTM")
    assert version.review_status == "Approved"
    assert sent_tasks == [("tasks.build_master", [1])]

    # Terminal state cannot transition again
    with pytest.raises(ReviewStatusChangeNotAllowedError):
        await ams.add_review_to_version(asset, dept, 1, "Rejected", "Supervisor", "Oops")


@pytest.mark.asyncio
async def test_build_master_and_resolve_usdz_plus_manifest(tmp_path: Path):
    session = _make_session_mock()
    storage = InMemoryStorageClient()

    class FakePreviewRenderer:
        def render_turntable(self, master_usd_path: str, output_gif_path: str) -> str:
            Path(output_gif_path).write_bytes(b"GIF89a-turntable")
            return output_gif_path

    ams = UsdAMS(session, storage, preview_renderer=FakePreviewRenderer())

    model_key = "assets/mesa_madera/model/mesa_madera_model_v001.usda"
    rig_key = "assets/mesa_madera/rig/mesa_madera_rig_v001.usda"
    dep_key = "assets/mesa_madera/model/dependencies/v001/textures/wood.png"

    storage.objects[model_key] = (RESOURCES_DIR / "mesa_madera.usda").read_bytes()
    storage.objects[rig_key] = (RESOURCES_DIR / "mesa_madera.usda").read_bytes()
    storage.objects[dep_key] = b"pngdata"

    asset = Asset(id=1, name="mesa_madera", asset_type="prop")
    model_ver = Version(
        id=1,
        department_id=1,
        version_number=1,
        storage_key=model_key,
        usd_format="usda",
        up_axis="Y",
        meters_per_unit=1.0,
        checksum_sha256="sha_m",
        author="A",
        review_status="Approved",
    )
    rig_ver = Version(
        id=2,
        department_id=2,
        version_number=1,
        storage_key=rig_key,
        usd_format="usda",
        up_axis="Y",
        meters_per_unit=1.0,
        checksum_sha256="sha_r",
        author="B",
        review_status="Approved",
    )

    dep_record = AssetDependency(
        id=1,
        version_id=1,
        relative_path="textures/wood.png",
        storage_key=dep_key,
        checksum_sha256="sha_tex",
        size_bytes=7,
    )

    ams.repo.exists_asset_with_departments = AsyncMock(return_value=True)
    ams.repo.get_asset_by_id = AsyncMock(return_value=asset)
    ams.repo.get_latest_component_versions_by_asset = AsyncMock(
        return_value={"model": model_ver, "rig": rig_ver}
    )
    ams.repo.get_next_master_version_number = AsyncMock(return_value=1)
    ams.repo.get_dependencies_by_storage_keys = AsyncMock(return_value=[dep_record])

    master_key = await ams.build_master_usd(1)
    preview_key = "assets/mesa_madera/mesa_madera_master_v001_preview.gif"
    assert master_key == "assets/mesa_madera/mesa_madera_master_v001.usda"
    assert master_key in storage.objects
    assert preview_key in storage.objects
    assert storage.objects[preview_key] == b"GIF89a-turntable"

    master_record = MasterAssembly(
        id=1,
        asset_id=1,
        version_number=1,
        storage_key=master_key,
        preview_storage_key=preview_key,
        checksum_sha256="sha_master",
        component_versions={"model": 1, "rig": 1},
    )
    ams.repo.get_latest_master_assembly = AsyncMock(return_value=master_record)
    ams.repo.get_checksums_by_storage_keys = AsyncMock(
        return_value={model_key: "sha_m", rig_key: "sha_r"}
    )

    usdz_path = await ams.resolve_asset(asset, str(tmp_path))
    assert Path(usdz_path).exists()
    assert usdz_path.endswith(".usdz")

    manifest = await ams.resolve_asset_manifest(asset)
    assert manifest["master_version"] == 1
    assert manifest["master_storage_key"] == master_key
    assert manifest["preview_storage_key"] == preview_key
    assert manifest["preview_url"].startswith("https://storage.local/ams/")
    assert len(manifest["components"]) == 2
    assert {c["checksum_sha256"] for c in manifest["components"]} == {"sha_m", "sha_r"}
    assert manifest["dependencies"][0]["relative_path"] == "textures/wood.png"

    downloaded_preview = await ams.resolve_preview(asset, str(tmp_path))
    assert Path(downloaded_preview).read_bytes() == b"GIF89a-turntable"


@pytest.mark.asyncio
async def test_api_endpoints_create_conflict_and_manifest():
    now = datetime.now(timezone.utc)
    fake_manager = MagicMock()
    fake_manager.save_asset = AsyncMock(
        side_effect=[
            SimpleNamespace(id=1, name="char_knight", asset_type="character", created_at=now),
            AssetConflictError("char_knight", "character", "prop"),
        ]
    )
    fake_manager.get_asset = AsyncMock(
        return_value=SimpleNamespace(id=1, name="char_knight", asset_type="character", created_at=now)
    )
    fake_manager.resolve_asset_manifest = AsyncMock(
        return_value={
            "asset_id": 1,
            "asset_name": "char_knight",
            "master_version": 2,
            "master_storage_key": "assets/char_knight/char_knight_master_v002.usda",
            "master_url": "https://storage.local/master",
            "master_checksum_sha256": "deadbeef",
            "components": [],
            "dependencies": [],
        }
    )

    app.dependency_overrides[get_usd_ams] = lambda: fake_manager
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp_ok = await client.post(
                "/api/v1/assets", json={"name": "char_knight", "asset_type": "character"}
            )
            assert resp_ok.status_code == 201
            assert resp_ok.json()["name"] == "char_knight"

            resp_conflict = await client.post(
                "/api/v1/assets", json={"name": "char_knight", "asset_type": "prop"}
            )
            assert resp_conflict.status_code == 409

            resp_manifest = await client.get("/api/v1/assets/1/resolve/manifest")
            assert resp_manifest.status_code == 200
            assert resp_manifest.json()["master_version"] == 2
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_publish_usd_with_relative_texture_dependency_passes_sanity_check(
    tmp_path: Path,
):
    from pxr import Sdf, Usd, UsdGeom, UsdShade

    usd_path = tmp_path / "lookdev.usda"
    stage = Usd.Stage.CreateNew(str(usd_path))
    UsdGeom.SetStageUpAxis(stage, "Y")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    root = stage.DefinePrim("/MesaMadera", "Xform")
    stage.SetDefaultPrim(root)
    shader = UsdShade.Shader.Define(stage, "/MesaMadera/Mat/WoodTex")
    shader.CreateIdAttr("UsdUVTexture")
    shader.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(
        Sdf.AssetPath("./textures/wood.png")
    )
    stage.GetRootLayer().Save()

    session = _make_session_mock()
    storage = InMemoryStorageClient()
    ams = UsdAMS(session, storage)

    asset = Asset(id=1, name="mesa_madera", asset_type="prop")
    dept = Department(id=20, asset_id=1, name="lookdev")
    ams.repo.get_asset_by_id = AsyncMock(return_value=asset)
    ams.get_or_create_department = AsyncMock(return_value=dept)
    ams.repo.get_latest_version = AsyncMock(return_value=None)

    now = datetime.now(timezone.utc)

    async def fake_get_version_with_review(version_id: int):
        return SimpleNamespace(
            id=1,
            version_number=1,
            storage_key="assets/mesa_madera/lookdev/mesa_madera_lookdev_v001.usda",
            usd_format="usda",
            up_axis="Y",
            meters_per_unit=1.0,
            checksum_sha256="abc",
            author="John Doe",
            comment="Lookdev with texture",
            review_status="Pending",
            review=SimpleNamespace(
                status="Pending", reviewer=None, comment=None, created_at=now
            ),
            reviews=[
                SimpleNamespace(
                    status="Pending", reviewer=None, comment=None, created_at=now
                )
            ],
            dependencies=[
                SimpleNamespace(
                    id=1,
                    relative_path="textures/wood.png",
                    storage_key="assets/mesa_madera/lookdev/dependencies/v001/textures/wood.png",
                    checksum_sha256="texsha",
                    size_bytes=8,
                    created_at=now,
                )
            ],
            created_at=now,
        )

    ams.repo.get_version_with_review = AsyncMock(
        side_effect=fake_get_version_with_review
    )

    app.dependency_overrides[get_usd_ams] = lambda: ams
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/assets/1/departments/lookdev/publish",
                data={
                    "author": "John Doe",
                    "comment": "Lookdev with texture",
                    "dependency_paths": "textures/wood.png",
                },
                files=[
                    ("file", ("lookdev.usda", usd_path.read_bytes(), "text/plain")),
                    ("dependencies", ("wood.png", b"pngbytes", "image/png")),
                ],
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["version_number"] == 1
            assert body["dependencies"][0]["relative_path"] == "textures/wood.png"
            assert (
                "assets/mesa_madera/lookdev/dependencies/v001/textures/wood.png"
                in storage.objects
            )
    finally:
        app.dependency_overrides.clear()
