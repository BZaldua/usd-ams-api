import io
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from utils import MockPublishModel

from app.domain import Asset, FileInput, Publish, Task
from app.domain.exceptions import NoFilteredContentFoundException
from app.services.publish_service import _API_BASE_URL, _USDA_TEMPLATE, PublishService


@pytest.fixture
def mock_publish_repo():
    repo = MagicMock()
    repo.get_latest_version = AsyncMock()
    repo.get_filtered = AsyncMock()
    repo.add = AsyncMock()
    return repo


@pytest.fixture
def mock_object_storage_repo():
    repo = MagicMock()
    repo.save = MagicMock()
    repo.get = MagicMock()
    return repo


@pytest.fixture
def mock_asset_service():
    service = MagicMock()
    service.get_by_id = AsyncMock()
    return service


@pytest.fixture
def mock_task_service():
    service = MagicMock()
    service.get_by_id = AsyncMock()
    return service


@pytest.fixture
def mock_mapper() -> MagicMock:
    return MagicMock()


@pytest.fixture
def publish_service(
    mock_publish_repo,
    mock_asset_service,
    mock_task_service,
    mock_object_storage_repo,
    mock_mapper,
):
    return PublishService(
        publish_repo=mock_publish_repo,
        asset_service=mock_asset_service,
        task_service=mock_task_service,
        object_storage_repository=mock_object_storage_repo,
        publish_mapper=mock_mapper,
    )


@pytest.mark.asyncio
async def test_create_publish_success(
    publish_service,
    mock_publish_repo,
    mock_asset_service,
    mock_task_service,
    mock_object_storage_repo,
    mock_mapper,
):
    # Arrange
    task_id, task_name = 10, "Modeling"
    asset_id, asset_name = 1, "Character_Hero"
    author = "John Doe"
    fs_file_path = f"{asset_name}/{task_name}/v3/test_file"
    now = datetime.now()

    request = Publish(
        asset=Asset(id=asset_id),
        task=Task(id=task_id),
        author=author,
        file_input=FileInput(
            filename="test_file",
            content=io.BytesIO(b"Test file content"),
            size=17,
            content_type="text/plain",
        ),
    )

    mock_task_service.get_by_id.return_value = Task(id=task_id, name=task_name)
    mock_asset_service.get_by_id.return_value = Asset(
        id=asset_id, name=asset_name, type="Character"
    )
    mock_publish_repo.get_latest_version.return_value = (
        2  # Versión existente (2 + 1 = v3)
    )
    mock_object_storage_repo.save.return_value = fs_file_path

    mapped_model = MockPublishModel(
        id=None,
        asset_id=asset_id,
        task_id=task_id,
        version=3,
        fs_path=fs_file_path,
        author=author,
        created_at=None,
    )
    mock_mapper.to_model.return_value = mapped_model

    saved_model = MockPublishModel(
        id=1,
        asset_id=asset_id,
        task_id=task_id,
        version=3,
        fs_path=fs_file_path,
        author=author,
        created_at=now,
    )
    mock_publish_repo.add.return_value = saved_model

    expected_domain = Publish(
        id=1,
        asset=Asset(id=asset_id, name=asset_name),
        task=Task(id=task_id, name=task_name),
        file_path=fs_file_path,
        version=3,
        author=author,
        created_at=now,
    )
    mock_mapper.to_domain.return_value = expected_domain

    # Act
    result = await publish_service.create(request)

    # Assert
    mock_task_service.get_by_id.assert_called_once_with(task_id)
    mock_asset_service.get_by_id.assert_called_once_with(asset_id)
    mock_publish_repo.get_latest_version.assert_called_once_with(asset_id, task_id)
    mock_object_storage_repo.save.assert_called_once()
    mock_publish_repo.add.assert_called_once()

    saved_publish = mock_publish_repo.add.call_args[0][0]
    assert saved_publish.version == 3
    assert saved_publish.fs_path == fs_file_path
    assert saved_publish.author == author

    assert isinstance(result, Publish)
    assert result.version == 3
    assert result.asset.name == asset_name
    assert result.task.name == task_name
    assert result == expected_domain


@pytest.mark.asyncio
async def test_create_publish_first_version(
    publish_service,
    mock_publish_repo,
    mock_asset_service,
    mock_task_service,
    mock_object_storage_repo,
    mock_mapper,
):
    # Arrange
    task_id, task_name = 10, "Rigging"
    asset_id, asset_name = 1, "Sword"
    author = "John Doe"
    fs_file_path = f"{asset_name}/{task_name}/v1/test_file"
    now = datetime.now()

    request = Publish(
        asset=Asset(id=asset_id),
        task=Task(id=task_id),
        author=author,
        file_input=FileInput(
            filename="test_file",
            content=io.BytesIO(b"Test file content"),
            size=17,
            content_type="text/plain",
        ),
    )

    mock_task_service.get_by_id.return_value = Task(id=task_id, name=task_name)
    mock_asset_service.get_by_id.return_value = Asset(
        id=asset_id, name=asset_name, type="Prop"
    )
    mock_publish_repo.get_latest_version.return_value = (
        0  # Primera versión (0 + 1 = v1)
    )
    mock_object_storage_repo.save.return_value = fs_file_path

    mapped_model = MockPublishModel(
        id=None,
        asset_id=asset_id,
        task_id=task_id,
        version=1,
        fs_path=fs_file_path,
        author=author,
        created_at=None,
    )
    mock_mapper.to_model.return_value = mapped_model

    saved_model = MockPublishModel(
        id=1,
        asset_id=asset_id,
        task_id=task_id,
        version=1,
        fs_path=fs_file_path,
        author=author,
        created_at=now,
    )
    mock_publish_repo.add.return_value = saved_model

    expected_domain = Publish(
        id=1,
        asset=Asset(id=asset_id, name=asset_name),
        task=Task(id=task_id, name=task_name),
        file_path=fs_file_path,
        version=1,
        author=author,
        created_at=now,
    )
    mock_mapper.to_domain.return_value = expected_domain

    # Act
    result = await publish_service.create(request)

    # Assert
    mock_task_service.get_by_id.assert_called_once_with(task_id)
    mock_asset_service.get_by_id.assert_called_once_with(asset_id)
    mock_publish_repo.get_latest_version.assert_called_once_with(asset_id, task_id)
    mock_object_storage_repo.save.assert_called_once()
    mock_publish_repo.add.assert_called_once()

    saved_publish = mock_publish_repo.add.call_args[0][0]
    assert saved_publish.version == 1
    assert saved_publish.fs_path == fs_file_path

    assert isinstance(result, Publish)
    assert result.version == 1
    assert result == expected_domain


@pytest.mark.asyncio
async def test_get_by_task_and_asset_success(
    publish_service,
    mock_publish_repo,
    mock_asset_service,
    mock_task_service,
    mock_mapper,
):
    # Arrange
    task_id, task_name = 10, "Modeling"
    asset_id, asset_name = 1, "Character_Hero"
    author = "John Doe"
    now = datetime.now()

    expected_task = Task(id=task_id, name=task_name)
    expected_asset = Asset(id=asset_id, name=asset_name, type="Character")

    mock_task_service.get_by_id.return_value = expected_task
    mock_asset_service.get_by_id.return_value = expected_asset

    mock_publish_model = MockPublishModel(
        id=100,
        asset_id=asset_id,
        task_id=task_id,
        version=1,
        fs_path="path/to/file",
        author=author,
        created_at=now,
    )
    mock_publish_repo.get_filtered.return_value = [mock_publish_model]

    expected_publish_domain = Publish(
        id=100,
        asset=expected_asset,
        task=expected_task,
        file_path="path/to/file",
        version=1,
        author=author,
        created_at=now,
    )

    mock_mapper.lst_to_domain.return_value = [expected_publish_domain]

    # Act
    result = await publish_service.get_by_task_and_asset(task_id, asset_id)

    # Assert
    mock_task_service.get_by_id.assert_called_once_with(task_id)
    mock_asset_service.get_by_id.assert_called_once_with(asset_id)
    mock_publish_repo.get_filtered.assert_called_once_with(task_id, asset_id)
    mock_mapper.lst_to_domain.assert_called_once_with([mock_publish_model])

    assert isinstance(result, list)
    assert len(result) == 1
    assert isinstance(result[0], Publish)
    assert result[0].id == 100
    assert result[0].version == 1
    assert result[0].author == author
    assert result[0].task == expected_task
    assert result[0].asset == expected_asset


@pytest.mark.asyncio
async def test_get_by_task_and_asset_not_found_raises_exception(
    publish_service,
    mock_publish_repo,
    mock_asset_service,
    mock_task_service,
):
    # Arrange
    task_id = 10
    asset_id = 1

    mock_task_service.get_by_id.return_value = Task(id=task_id, name="Modeling")
    mock_asset_service.get_by_id.return_value = Asset(
        id=asset_id, name="Character_Hero", type="Character"
    )

    mock_publish_repo.get_filtered.return_value = []

    # Act
    with pytest.raises(NoFilteredContentFoundException):
        await publish_service.get_by_task_and_asset(task_id, asset_id)

    mock_task_service.get_by_id.assert_called_once_with(task_id)
    mock_asset_service.get_by_id.assert_called_once_with(asset_id)
    mock_publish_repo.get_filtered.assert_called_once_with(task_id, asset_id)


@pytest.mark.asyncio
async def test_download_success(
    publish_service,
    mock_publish_repo,
    mock_object_storage_repo,
):
    # Arrange
    task_id = 10
    asset_id = 1
    version = 2
    fake_fs_path = "character_hero/modeling/v2/file.usd"

    mock_publish_model = MockPublishModel(
        id=1,
        asset_id=asset_id,
        task_id=task_id,
        version=version,
        fs_path=fake_fs_path,
        author="John Doe",
        created_at=None,
    )
    mock_publish_repo.get_filtered.return_value = [mock_publish_model]

    mock_http_response = MagicMock()
    mock_object_storage_repo.get.return_value = mock_http_response

    # Act
    filename, response = await publish_service.download(task_id, asset_id, version)

    # Assert
    mock_publish_repo.get_filtered.assert_called_once_with(task_id, asset_id, version)
    mock_object_storage_repo.get.assert_called_once_with(fake_fs_path)

    assert filename == "file.usd"
    assert response == mock_http_response


@pytest.mark.asyncio
async def test_download_not_found_raises_exception(
    publish_service,
    mock_publish_repo,
    mock_object_storage_repo,
):
    # Arrange
    task_id = 10
    asset_id = 1
    version = 2

    mock_publish_repo.get_filtered.return_value = []

    # Act + Assert
    with pytest.raises(NoFilteredContentFoundException):
        await publish_service.download(task_id, asset_id, version)

    mock_publish_repo.get_filtered.assert_called_once_with(task_id, asset_id, version)
    mock_object_storage_repo.get.assert_not_called()


@pytest.mark.asyncio
async def test_compose_with_explicit_versions_success(
    publish_service,
    mock_asset_service,
    mock_publish_repo,
):
    # Arrange
    asset_id = 1
    asset_name = "Hero_Character"

    mock_asset_service.get_by_id.return_value = Asset(
        id=asset_id, name=asset_name, type="Character"
    )
    mock_publish_repo.get_latest_version.return_value = 0

    # Act
    returned_asset_name, composed_usda = await publish_service.compose(
        asset_id=asset_id,
        model_version=3,
        texture_version=1,
    )

    # Assert
    assert returned_asset_name == asset_name
    mock_asset_service.get_by_id.assert_called_once_with(asset_id)

    assert mock_publish_repo.get_latest_version.call_count == 5

    assert f"/assets/{asset_id}/1/versions/3/download" in composed_usda
    assert f"/assets/{asset_id}/2/versions/1/download" in composed_usda


@pytest.mark.asyncio
async def test_compose_fetches_latest_versions_when_none_provided(
    publish_service,
    mock_asset_service,
    mock_publish_repo,
):
    # Arrange
    asset_id = 42
    asset_name = "Props_Sword"

    mock_asset_service.get_by_id.return_value = Asset(
        id=asset_id, name=asset_name, type="Prop"
    )

    mock_publish_repo.get_latest_version.return_value = 5

    # Act
    returned_asset_name, composed_usda = await publish_service.compose(
        asset_id=asset_id
    )

    # Assert
    assert returned_asset_name == asset_name
    mock_asset_service.get_by_id.assert_called_once_with(asset_id)

    assert mock_publish_repo.get_latest_version.call_count == 7

    expected_calls = [
        call(asset_id, 7),  # light
        call(asset_id, 6),  # vfx
        call(asset_id, 5),  # animation
        call(asset_id, 4),  # layout
        call(asset_id, 3),  # rig
        call(asset_id, 2),  # texture
        call(asset_id, 1),  # model
    ]
    mock_publish_repo.get_latest_version.assert_has_calls(expected_calls)

    for task_type in range(1, 8):
        expected_url_snippet = f"/assets/{asset_id}/{task_type}/versions/5/download"
        assert expected_url_snippet in composed_usda


@pytest.mark.asyncio
async def test_compose_skips_layers_with_version_zero(
    publish_service,
    mock_asset_service,
    mock_publish_repo,
):
    # Arrange
    asset_id = 99
    asset_name = "Environment_Room"

    mock_asset_service.get_by_id.return_value = Asset(
        id=asset_id, name=asset_name, type="Environment"
    )

    mock_publish_repo.get_latest_version.return_value = 0

    # Act
    returned_asset_name, composed_usda = await publish_service.compose(
        asset_id=asset_id, rig_version=0
    )

    # Assert
    assert returned_asset_name == asset_name
    mock_asset_service.get_by_id.assert_called_once_with(asset_id)

    assert "/versions/" not in composed_usda
    assert "/download" not in composed_usda
