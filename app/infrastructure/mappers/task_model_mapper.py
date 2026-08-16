from app.domain import Task
from app.infrastructure.models import TaskModel


class TaskModelMapper:

    def to_domain(self, model: TaskModel) -> Task:
        return Task(
            id=model.id,
            name=model.name,
        )
    
    def lst_to_domain(self, model_lst: list[TaskModel]) -> list[Task]:
        return [self.to_domain(t) for t in model_lst]
