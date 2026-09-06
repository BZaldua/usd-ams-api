from app.domain import Task
from app.domain.exceptions import TaskNotFoundException
from app.infrastructure.mappers import TaskModelMapper
from app.infrastructure.models import TaskModel
from app.infrastructure.repositories import TaskRepository


class TaskService:
    def __init__(self, repository: TaskRepository, mapper: TaskModelMapper):
        self._repository = repository
        self._mapper = mapper

    async def get_types(self) -> list[Task]:
        task_lst: list[TaskModel] = await self._repository.get_all()
        return self._mapper.lst_to_domain(task_lst)

    async def get_by_id(self, id: int) -> Task:
        task_model: TaskModel = await self._repository.get_by_id(id)
        if not task_model:
            raise TaskNotFoundException(id)
        return self._mapper.to_domain(task_model)
