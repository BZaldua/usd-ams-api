import pytest

from app.domain import Asset
from app.infrastructure.mappers import AssetModelMapper
from app.infrastructure.models import AssetModel


@pytest.fixture
def mapper():
    return AssetModelMapper()


def test_to_model_maps_content(mapper):
    # Arrange
    dto = Asset(id=1, name="Car", type="prop")

    # Act
    result = mapper.to_model(dto=dto)

    assert isinstance(result, AssetModel)
    assert result.id == dto.id
    assert result.name == dto.name
    assert result.type == dto.type


def test_to_domain_maps_content(mapper):
    # Arrange
    model = AssetModel(id=99, name="Temple", type="prop")

    # Act
    result = mapper.to_domain(model=model)

    # Assert
    assert isinstance(result, Asset)
    assert result.id == model.id
    assert result.name == model.name
    assert result.type == model.type
