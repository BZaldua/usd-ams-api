import pytest

from app.domain import Asset
from app.infrastructure.mappers import AssetModelMapper
from app.infrastructure.models import AssetModel


@pytest.fixture
def mapper():
    return AssetModelMapper()


def test_to_model_maps_content(mapper):
    # Arrange
    domain = Asset(id=1, name="Car", type="prop")

    # Act
    result = mapper.to_model(domain=domain)

    assert isinstance(result, AssetModel)
    assert result.id == domain.id
    assert result.name == domain.name
    assert result.type == domain.type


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
