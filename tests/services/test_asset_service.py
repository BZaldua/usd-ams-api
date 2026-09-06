from unittest.mock import AsyncMock, MagicMock

import pytest
from utils import MockAssetModel

from app.domain import Asset
from app.domain.exceptions import AssetNotFoundException
from app.infrastructure.models import AssetModel
from app.services import AssetService


@pytest.fixture
def repository() -> MagicMock:
    repo = MagicMock()
    repo.add = AsyncMock()
    repo.get_by_id = AsyncMock()
    repo.get_all = AsyncMock()
    return repo


@pytest.fixture
def mapper() -> MagicMock:
    return MagicMock()


@pytest.fixture
def service(repository: MagicMock, mapper: MagicMock) -> AssetService:
    return AssetService(repository, mapper)


@pytest.mark.asyncio
async def test_create_returns_successfully(service, repository, mapper):
    # Arrange
    asset_id, name, asset_type = 1, "Hero", "Character"
    request = Asset(name=name, type=asset_type)

    saved_model = MockAssetModel(asset_id, name, asset_type)
    expected_domain = Asset(asset_id, name, asset_type)

    mapper.to_model.return_value = MockAssetModel(None, name, asset_type)
    repository.add.return_value = saved_model
    mapper.to_domain.return_value = expected_domain

    # Act
    result = await service.create(request)

    # Assert
    repository.add.assert_called_once()
    assert result == expected_domain


@pytest.mark.asyncio
async def test_get_by_id_successfully(service, repository, mapper):
    # Arrange
    asset_id, name, asset_type = 2, "Box", "Prop"
    retrieved_model = MockAssetModel(asset_id, name, asset_type)
    expected_domain = Asset(asset_id, name, asset_type)

    repository.get_by_id.return_value = retrieved_model
    mapper.to_domain.return_value = expected_domain

    # Act
    result = await service.get_by_id(asset_id)

    # Assert
    repository.get_by_id.assert_called_once_with(asset_id)
    assert result == expected_domain


@pytest.mark.asyncio
async def test_get_by_id_raises_exception_when_asset_not_found(service, repository):
    # Arrange
    asset_id = 99
    repository.get_by_id.return_value = None

    # Act & Assert
    with pytest.raises(AssetNotFoundException) as exc_info:
        await service.get_by_id(asset_id)

    repository.get_by_id.assert_called_once_with(asset_id)
    assert str(asset_id) in str(exc_info.value)


@pytest.mark.asyncio
async def test_get_all_returns_list_successfully(service, repository, mapper):
    # Arrange
    mock_models = [
        MockAssetModel(1, "Hero", "Character"),
        MockAssetModel(2, "Box", "Prop"),
    ]
    expected_domain_list = [Asset(1, "Hero", "Character"), Asset(2, "Box", "Prop")]

    repository.get_all.return_value = mock_models
    # Mantenemos el nombre 'lst_to_domai' tal como está en tu código
    mapper.lst_to_domai.return_value = expected_domain_list

    # Act
    result = await service.get_all()

    # Assert
    repository.get_all.assert_called_once()
    mapper.lst_to_domai.assert_called_once_with(mock_models)

    assert isinstance(result, list)
    assert len(result) == 2
    assert result == expected_domain_list


@pytest.mark.asyncio
async def test_get_all_returns_empty_list_when_no_assets_exist(
    service, repository, mapper
):
    # Arrange
    repository.get_all.return_value = []
    mapper.lst_to_domai.return_value = []

    # Act
    result = await service.get_all()

    # Assert
    repository.get_all.assert_called_once()
    mapper.lst_to_domai.assert_called_once_with([])
    assert result == []
