import pytest

from app.domain import Task
from app.infrastructure.mappers import TaskModelMapper
from app.infrastructure.models import TaskModel


@pytest.fixture
def mapper():
    return TaskModelMapper()


def test_to_model_with_valid_data(mapper):
    # Arrange
    domain = Task(id=1, name="Modeling")

    # Act
    result = mapper.to_model(domain)

    # Assert
    assert isinstance(result, TaskModel)
    assert result.id == domain.id
    assert result.name == domain.name


def test_to_domain_with_valid_data(mapper):
    # Arrange
    model = TaskModel(id=42, name="Rigging")

    # Act
    result = mapper.to_domain(model)

    # Assert
    assert isinstance(result, Task)
    assert result.id == model.id
    assert result.name == model.name
