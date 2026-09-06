from app.domain import Publish
from app.infrastructure.models import PublishModel


class PublishModelMapper:

    def to_model(self, domain: Publish) -> PublishModel:
        return PublishModel(
            id=domain.id,
            asset_id=domain.asset.id,
            task_id=domain.task.id,
            version=domain.version,
            fs_path=domain.file_path,
            created_at=domain.created_at,
            author=domain.author,
        )

    def to_domain(self, model: PublishModel) -> Publish:
        return Publish(
            id=model.id,
            asset=model.asset,
            task=model.task,
            version=model.version,
            file_path=model.fs_path,
            author=model.author,
            created_at=model.created_at,
        )

    def lst_to_domain(self, models: list[PublishModel]) -> list[PublishModel]:
        return [self.to_domain(m) for m in models]
