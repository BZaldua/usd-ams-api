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
PORTFOLIO_ASSET_DIR = RESOURCES_DIR / "asset"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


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
    session.add_all = MagicMock()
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
        return_value=Asset(id=1, name="cube_model", asset_type="prop")
    )

    with pytest.raises(AssetConflictError):
        await ams.save_asset("cube_model", "character")


@pytest.mark.asyncio
async def test_publish_version_compensates_storage_on_db_commit_failure(tmp_path: Path):
    session = _make_session_mock()
    session.commit.side_effect = RuntimeError("DB connection lost")
    storage = InMemoryStorageClient()
    ams = UsdAMS(session, storage)

    asset = Asset(id=1, name="cube_model", asset_type="prop")
    dept = Department(id=10, asset_id=1, name="model")
    ams.get_or_create_department = AsyncMock(return_value=dept)
    ams.repo.get_latest_version = AsyncMock(return_value=None)

    usd_copy = tmp_path / "cube_model.usda"
    shutil.copy(FIXTURES_DIR / "cube_model.usda", usd_copy)

    dep_file = tmp_path / "albedo.png"
    shutil.copy(FIXTURES_DIR / "textures" / "albedo.png", dep_file)

    with pytest.raises(RuntimeError, match="DB connection lost"):
        await ams.publish_version(
            asset=asset,
            department_name="model",
            local_usd_path=str(usd_copy),
            author="John Doe",
            comment="Initial model",
            dependency_files=[("textures/albedo.png", str(dep_file), dep_file.stat().st_size)],
        )

    assert storage.objects == {}
    session.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_review_dailies_history_and_celery_trigger_on_approval(monkeypatch):
    session = _make_session_mock()
    storage = InMemoryStorageClient()
    ams = UsdAMS(session, storage)

    asset = Asset(id=1, name="cube_model", asset_type="prop")
    dept = Department(id=10, asset_id=1, name="model")
    version = Version(
        id=100,
        department_id=10,
        version_number=1,
        storage_key="assets/cube_model/model/cube_model_model_v001.usda",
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

    model_key = "assets/cube/model/cube_model_v001.usda"
    rig_key = "assets/cube/rig/cube_rig_v001.usda"
    lookdev_key = "assets/cube/lookdev/cube_lookdev_v001.usda"
    dep_key = "assets/cube/lookdev/dependencies/v001/textures/albedo.png"

    storage.objects[model_key] = (FIXTURES_DIR / "cube_model.usda").read_bytes()
    storage.objects[rig_key] = (FIXTURES_DIR / "cube_rig.usda").read_bytes()
    storage.objects[lookdev_key] = (FIXTURES_DIR / "cube_lookdev.usda").read_bytes()
    storage.objects[dep_key] = (FIXTURES_DIR / "textures" / "albedo.png").read_bytes()

    asset = Asset(id=1, name="cube", asset_type="prop")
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
    lookdev_ver = Version(
        id=3,
        department_id=3,
        version_number=1,
        storage_key=lookdev_key,
        usd_format="usda",
        up_axis="Y",
        meters_per_unit=1.0,
        checksum_sha256="sha_l",
        author="C",
        review_status="Approved",
    )

    dep_record = AssetDependency(
        id=1,
        version_id=3,
        relative_path="textures/albedo.png",
        storage_key=dep_key,
        checksum_sha256="sha_tex",
        size_bytes=len(storage.objects[dep_key]),
    )

    ams.repo.exists_asset_with_departments = AsyncMock(return_value=True)
    ams.repo.get_asset_by_id = AsyncMock(return_value=asset)
    ams.repo.get_latest_component_variants_by_asset = AsyncMock(
        return_value={
            "model": {"default": model_ver},
            "rig": {"default": rig_ver},
            "lookdev": {"default": lookdev_ver},
        }
    )
    ams.repo.get_next_master_version_number = AsyncMock(return_value=1)
    ams.repo.get_dependencies_by_storage_keys = AsyncMock(return_value=[dep_record])

    master_key = await ams.build_master_usd(1)
    preview_key = "assets/cube/cube_master_v001_preview.gif"
    assert master_key == "assets/cube/cube_master_v001.usda"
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
        component_versions={"model": 1, "rig": 1, "lookdev": 1},
        variants_manifest={"geo": {"default": 1}, "shading": {"default": 1}},
    )
    ams.repo.get_latest_master_assembly = AsyncMock(return_value=master_record)
    ams.repo.get_checksums_by_storage_keys = AsyncMock(
        return_value={model_key: "sha_m", rig_key: "sha_r", lookdev_key: "sha_l"}
    )

    usdz_path = await ams.resolve_asset(asset, str(tmp_path))
    assert Path(usdz_path).exists()
    assert usdz_path.endswith(".usdz")

    manifest = await ams.resolve_asset_manifest(asset)
    assert manifest["master_version"] == 1
    assert manifest["master_storage_key"] == master_key
    assert manifest["preview_storage_key"] == preview_key
    assert manifest["preview_url"].startswith("https://storage.local/ams/")
    assert manifest["variants_manifest"] == {
        "geo": {"default": 1},
        "shading": {"default": 1},
    }
    assert len(manifest["components"]) == 3
    assert {c["checksum_sha256"] for c in manifest["components"]} == {"sha_m", "sha_r", "sha_l"}
    assert manifest["dependencies"][0]["relative_path"] == "textures/albedo.png"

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
async def test_publish_usd_with_relative_texture_dependency_passes_sanity_check():
    lookdev_bytes = (PORTFOLIO_ASSET_DIR / "lookdev.usda").read_bytes()
    albedo_bytes = (PORTFOLIO_ASSET_DIR / "textures" / "albedo.png").read_bytes()

    session = _make_session_mock()
    storage = InMemoryStorageClient()
    ams = UsdAMS(session, storage)

    asset = Asset(id=1, name="hero_bot", asset_type="character")
    dept = Department(id=20, asset_id=1, name="lookdev")
    ams.repo.get_asset_by_id = AsyncMock(return_value=asset)
    ams.get_or_create_department = AsyncMock(return_value=dept)
    ams.repo.get_latest_version = AsyncMock(return_value=None)

    now = datetime.now(timezone.utc)

    async def fake_get_version_with_review(version_id: int):
        return SimpleNamespace(
            id=1,
            version_number=1,
            storage_key="assets/hero_bot/lookdev/hero_bot_lookdev_v001.usda",
            usd_format="usda",
            up_axis="Y",
            meters_per_unit=1.0,
            checksum_sha256="abc",
            author="John Doe",
            comment="Portfolio lookdev with albedo texture",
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
                    relative_path="textures/albedo.png",
                    storage_key="assets/hero_bot/lookdev/dependencies/v001/textures/albedo.png",
                    checksum_sha256="texsha",
                    size_bytes=len(albedo_bytes),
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
                    "comment": "Portfolio lookdev with albedo texture",
                    "dependency_paths": "textures/albedo.png",
                },
                files=[
                    ("file", ("lookdev.usda", lookdev_bytes, "text/plain")),
                    ("dependencies", ("albedo.png", albedo_bytes, "image/png")),
                ],
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["version_number"] == 1
            assert body["dependencies"][0]["relative_path"] == "textures/albedo.png"
            assert (
                "assets/hero_bot/lookdev/variants/default/v001/textures/albedo.png"
                in storage.objects
            )
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_publish_and_assemble_multiple_model_variants_with_proxies(tmp_path: Path):
    session = _make_session_mock()
    storage = InMemoryStorageClient()

    class FakeProxyGenerator:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, float | None]] = []

        def generate_proxy(
            self,
            input_usd_path: str,
            output_proxy_path: str,
            ratio: float | None = None,
        ) -> str:
            self.calls.append((input_usd_path, output_proxy_path, ratio))
            shutil.copy(PORTFOLIO_ASSET_DIR / "model_proxy.usdc", output_proxy_path)
            return output_proxy_path

    fake_proxy_gen = FakeProxyGenerator()
    ams = UsdAMS(session, storage, proxy_generator=fake_proxy_gen)

    asset = Asset(id=1, name="hero_bot", asset_type="character")
    model_dept = Department(id=10, asset_id=1, name="model")
    rig_dept = Department(id=11, asset_id=1, name="rig")
    lookdev_dept = Department(id=12, asset_id=1, name="lookdev")

    ams.get_or_create_department = AsyncMock(
        side_effect=lambda name, aid, commit=False: {
            "model": model_dept,
            "rig": rig_dept,
            "lookdev": lookdev_dept,
        }[name]
    )
    ams.repo.get_latest_version = AsyncMock(return_value=None)

    created_versions: list[Version] = []
    orig_add = session.add

    def capture_add(obj):
        if isinstance(obj, Version):
            obj.id = len(created_versions) + 1
            created_versions.append(obj)
        return orig_add(obj)

    session.add = MagicMock(side_effect=capture_add)
    ams.repo.get_version_with_review = AsyncMock(
        side_effect=lambda vid: created_versions[vid - 1]
    )

    default_model_copy = tmp_path / "model_default.usda"
    damaged_model_copy = tmp_path / "model_damaged.usda"
    shutil.copy(PORTFOLIO_ASSET_DIR / "model.usda", default_model_copy)
    shutil.copy(PORTFOLIO_ASSET_DIR / "model_damaged.usda", damaged_model_copy)

    v_default = await ams.publish_version(
        asset=asset,
        department_name="model",
        local_usd_path=str(default_model_copy),
        author="Artist A",
        variant_name="default",
        generate_proxy=True,
    )
    v_damaged = await ams.publish_version(
        asset=asset,
        department_name="model",
        local_usd_path=str(damaged_model_copy),
        author="Artist B",
        variant_name="damaged",
        generate_proxy=True,
    )

    assert v_default.variant_name == "default"
    assert v_default.version_number == 1
    assert (
        v_default.storage_key
        == "assets/hero_bot/model/variants/default/v001/hero_bot_model_default_v001.usda"
    )
    assert v_damaged.variant_name == "damaged"
    assert v_damaged.version_number == 1
    assert (
        v_damaged.storage_key
        == "assets/hero_bot/model/variants/damaged/v001/hero_bot_model_damaged_v001.usda"
    )

    rig_key = "assets/hero_bot/rig/variants/default/v001/hero_bot_rig_default_v001.usda"
    lookdev_key = "assets/hero_bot/lookdev/variants/default/v001/hero_bot_lookdev_default_v001.usda"
    storage.objects[rig_key] = (PORTFOLIO_ASSET_DIR / "rig.usda").read_bytes()
    storage.objects[lookdev_key] = (PORTFOLIO_ASSET_DIR / "lookdev.usda").read_bytes()

    rig_ver = Version(
        id=10,
        department_id=11,
        variant_name="default",
        version_number=1,
        storage_key=rig_key,
        usd_format="usda",
        up_axis="Y",
        meters_per_unit=1.0,
        checksum_sha256="sha_r",
        author="Rigger",
        review_status="Approved",
    )
    lookdev_ver = Version(
        id=11,
        department_id=12,
        variant_name="default",
        version_number=1,
        storage_key=lookdev_key,
        usd_format="usda",
        up_axis="Y",
        meters_per_unit=1.0,
        checksum_sha256="sha_l",
        author="Shader",
        review_status="Approved",
    )
    v_default.review_status = "Approved"
    v_damaged.review_status = "Approved"

    ams.repo.exists_asset_with_departments = AsyncMock(return_value=True)
    ams.repo.get_asset_by_id = AsyncMock(return_value=asset)
    ams.repo.get_latest_component_variants_by_asset = AsyncMock(
        return_value={
            "model": {"default": v_default, "damaged": v_damaged},
            "rig": {"default": rig_ver},
            "lookdev": {"default": lookdev_ver},
        }
    )
    ams.repo.get_next_master_version_number = AsyncMock(return_value=1)
    ams.repo.get_dependencies_by_storage_keys = AsyncMock(return_value=[])

    captured_masters: list[MasterAssembly] = []

    def capture_master(obj):
        if isinstance(obj, MasterAssembly):
            captured_masters.append(obj)
        return orig_add(obj)

    session.add = MagicMock(side_effect=capture_master)

    master_key = await ams.build_master_usd(1)
    assert master_key == "assets/hero_bot/hero_bot_master_v001.usda"
    assert len(fake_proxy_gen.calls) == 2
    assert v_default.has_proxy is True
    assert v_damaged.has_proxy is True
    assert (
        "assets/hero_bot/model/variants/default/v001/hero_bot_model_default_v001_proxy.usdc"
        in storage.objects
    )
    assert (
        "assets/hero_bot/model/variants/damaged/v001/hero_bot_model_damaged_v001_proxy.usdc"
        in storage.objects
    )
    assert captured_masters[0].variants_manifest == {
        "geo": {"default": 1, "damaged": 1},
        "shading": {"default": 1},
    }
