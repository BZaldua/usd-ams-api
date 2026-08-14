from app.domain import Task
from app.infrastructure.models import TaskModel


class TaskModelMapper:

    def to_model(self, domain: Task) -> TaskModel:
        return TaskModel(id=domain.id, name=domain.name)

    def to_domain(self, model: TaskModel) -> Task:
        return Task(
            id=model.id,
            name=model.name,
        )
