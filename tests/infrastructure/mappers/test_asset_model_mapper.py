import pytest
from utils import MockAsset, MockAssetModel

from app.infrastructure.mappers import AssetModelMapper


@pytest.fixture
def mapper():
    return AssetModelMapper()


def test_to_model(mapper):
    # Arrange
    domain_asset = MockAsset(id=1, name="Character_Hero", type="3D Model")

    # Act
    result = mapper.to_model(domain_asset)

    # Assert
    assert result.id == 1
    assert result.name == "Character_Hero"
    assert result.type == "3D Model"


def test_to_domain(mapper):
    # Arrange
    model_asset = MockAssetModel(id=42, name="Environment_Tree", type="Prop")

    # Act
    result = mapper.to_domain(model_asset)

    # Assert
    assert result.id == 42
    assert result.name == "Environment_Tree"
    assert result.type == "Prop"


def test_lst_to_domain(mapper):
    # Arrange
    model_list = [
        MockAssetModel(id=10, name="Asset_A", type="Texture"),
        MockAssetModel(id=20, name="Asset_B", type="Audio"),
    ]

    # Act
    result = mapper.lst_to_domain(model_list)

    # Assert
    assert len(result) == 2

    assert result[0].id == 10
    assert result[0].name == "Asset_A"
    assert result[0].type == "Texture"

    assert result[1].id == 20
    assert result[1].name == "Asset_B"
    assert result[1].type == "Audio"


def test_lst_to_domain_empty_list(mapper):
    # Arrange
    empty_list = []

    # Act
    result = mapper.lst_to_domain(empty_list)

    # Assert
    assert result == []
