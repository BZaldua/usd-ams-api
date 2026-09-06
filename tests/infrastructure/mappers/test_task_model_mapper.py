import pytest
from utils import MockTask, MockTaskModel

from app.infrastructure.mappers import TaskModelMapper


@pytest.fixture
def mapper():
    return TaskModelMapper()


def test_to_domain(mapper):
    # Arrange
    model_task = MockTaskModel(id=101, name="Modeling")

    # Act
    result = mapper.to_domain(model_task)

    # Assert
    assert result.id == 101
    assert result.name == "Modeling"


def test_lst_to_domain(mapper):
    # Arrange
    model_list = [
        MockTaskModel(id=201, name="Rigging"),
        MockTaskModel(id=202, name="Texturing"),
    ]

    # Act
    result = mapper.lst_to_domain(model_list)

    # Assert
    assert len(result) == 2

    assert result[0].id == 201
    assert result[0].name == "Rigging"

    assert result[1].id == 202
    assert result[1].name == "Texturing"


def test_lst_to_domain_empty_list(mapper):
    # Arrange
    empty_list = []

    # Act
    result = mapper.lst_to_domain(empty_list)

    # Assert
    assert result == []
