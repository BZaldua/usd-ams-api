from unittest.mock import AsyncMock, MagicMock

import pytest
from utils import MockTaskModel

from app.domain import Task
from app.domain.exceptions import TaskNotFoundException
from app.services import TaskService


@pytest.fixture
def repository() -> MagicMock:
    repo = MagicMock()
    repo.get_all = AsyncMock()
    repo.get_by_id = AsyncMock()
    return repo


@pytest.fixture
def mapper() -> MagicMock:
    return MagicMock()


@pytest.fixture
def service(repository: MagicMock, mapper: MagicMock) -> TaskService:
    return TaskService(repository, mapper)


@pytest.mark.asyncio
async def test_get_types_returns_successfully(service, repository, mapper):
    # Arrange
    task_models = [MockTaskModel(1, "Rigging"), MockTaskModel(2, "Animation")]
    repository.get_all = AsyncMock(return_value=task_models)

    task_1_domain = Task(1, "Rigging")
    task_2_domain = Task(2, "Animation")
    task_domains = [task_1_domain, task_2_domain]
    mapper.lst_to_domain.return_value = task_domains

    # Act
    result = await service.get_types()

    # Assert
    repository.get_all.assert_called_once()

    assert isinstance(result, list)
    assert all(isinstance(item, Task) for item in result)
    assert len(result) == 2

    assert result[0].id == 1
    assert result[0].name == "Rigging"

    assert result[1].id == 2
    assert result[1].name == "Animation"


@pytest.mark.asyncio
async def test_get_types_empty_list(service, repository, mapper):
    # Arrange
    repository.get_all = AsyncMock(return_value=[])
    mapper.lst_to_domain.return_value = []

    # Act
    result = await service.get_types()

    # Assert
    repository.get_all.assert_called_once()
    assert isinstance(result, list)
    assert len(result) == 0


@pytest.mark.asyncio
async def test_get_by_id_successfully(service, repository, mapper):
    # Arrange
    task_model = MockTaskModel(4, "Lighting")
    repository.get_by_id = AsyncMock(return_value=task_model)

    task_domain = Task(4, "Lighting")
    mapper.to_domain.return_value = task_domain

    # Act
    result = await service.get_by_id(4)

    # Assert
    repository.get_by_id.assert_called_once()

    assert isinstance(result, Task)
    assert result.id == 4
    assert result.name == "Lighting"


@pytest.mark.asyncio
async def test_get_by_id_should_raise_task_not_found_exception_when_task_does_not_exist(
    service, repository
):
    # Arrange
    repository.get_by_id = AsyncMock(return_value=None)
    task_id = 99

    # Act + Assert
    with pytest.raises(TaskNotFoundException) as exc_info:
        await service.get_by_id(task_id)

    repository.get_by_id.assert_called_once_with(task_id)

    assert str(task_id) in str(exc_info.value)
