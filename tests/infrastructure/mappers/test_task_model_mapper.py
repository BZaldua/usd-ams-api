import pytest

from app.domain import Task
from app.infrastructure.mappers import TaskModelMapper
from app.infrastructure.models import TaskModel


@pytest.fixture
def mapper():
    return TaskModelMapper()

def test_to_domain_with_valid_data(mapper):
    # Arrange
    model = TaskModel(id=42, name="Rigging")

    # Act
    result = mapper.to_domain(model)

    # Assert
    assert isinstance(result, Task)
    assert result.id == model.id
    assert result.name == model.name

def test_to_domain_when_list_provided(mapper):
    # Arrange
    model_1 = TaskModel(id=1, name="Task 1")
    model_2 = TaskModel(id=2, name="Task 2")
    model_3 = TaskModel(id=3, name="Task 3")
    model_4 = TaskModel(id=4, name="Task 4")
    models = [model_1, model_2, model_3, model_4]

    # Act
    result = mapper.lst_to_domain(models)

    # Assert
    assert len(result) == 4
    for r in result:
        assert isinstance(r, Task)
