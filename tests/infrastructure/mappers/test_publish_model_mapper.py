from datetime import datetime

import pytest
from utils import MockAsset, MockPublish, MockPublishModel, MockTask

from app.infrastructure.mappers import PublishModelMapper


@pytest.fixture
def mapper():
    return PublishModelMapper()


@pytest.fixture
def mapper():
    return PublishModelMapper()


def test_to_model(mapper):
    # Arrange
    mock_asset = MockAsset(id=10, name="Hero", type="Character")
    mock_task = MockTask(id=20, name="Animation")

    domain_publish = MockPublish(
        asset=mock_asset, task=mock_task, version=1, author="John Doe"
    )
    domain_publish.id = 500
    domain_publish.file_path = "/path/to/hero_v001.abc"
    domain_publish.created_at = datetime(2026, 9, 6, 12, 0)

    # Act
    result = mapper.to_model(domain_publish)

    # Assert
    assert result.id == 500
    assert result.asset_id == 10
    assert result.task_id == 20
    assert result.version == 1
    assert result.fs_path == "/path/to/hero_v001.abc"
    assert result.created_at == datetime(2026, 9, 6, 12, 0)
    assert result.author == "John Doe"


def test_to_domain(mapper):
    # Arrange
    now = datetime.now()
    model_publish = MockPublishModel(
        id=600,
        asset_id=15,
        task_id=25,
        version=3,
        fs_path="/path/to/prop_v003.usd",
        created_at=now,
        author="Jane Doe",
    )

    model_publish.asset = MockAsset(id=15, name="Prop", type="Environment")
    model_publish.task = MockTask(id=25, name="Lighting")

    # Act
    result = mapper.to_domain(model_publish)

    # Assert
    assert result.id == 600
    assert result.asset.id == 15
    assert result.task.id == 25
    assert result.version == 3
    assert result.file_path == "/path/to/prop_v003.usd"
    assert result.author == "Jane Doe"
    assert result.created_at == now


def test_lst_to_domain(mapper):
    # Arrange
    now = datetime.now()
    model_1 = MockPublishModel(
        id=1, asset_id=1, task_id=1, version=1, fs_path="p1", created_at=now, author="A"
    )
    model_1.asset = MockAsset(id=1, name="A1", type="T1")
    model_1.task = MockTask(id=1, name="T1")

    model_2 = MockPublishModel(
        id=2, asset_id=2, task_id=2, version=2, fs_path="p2", created_at=now, author="B"
    )
    model_2.asset = MockAsset(id=2, name="A2", type="T2")
    model_2.task = MockTask(id=2, name="T2")

    model_list = [model_1, model_2]

    # Act
    result = mapper.lst_to_domain(model_list)

    # Assert
    assert len(result) == 2
    assert result[0].id == 1
    assert result[1].id == 2


def test_lst_to_domain_empty_list(mapper):
    # Arrange
    empty_list = []

    # Act
    result = mapper.lst_to_domain(empty_list)

    # Assert
    assert result == []
