from app.domain import Asset
from app.infrastructure.models import AssetModel


class AssetModelMapper:

    def to_model(self, domain: Asset) -> AssetModel:
        return AssetModel(id=domain.id, name=domain.name, type=domain.type)

    def to_domain(self, model: AssetModel) -> Asset:
        return Asset(id=model.id, name=model.name, type=model.type)

    def lst_to_domain(self, models: list[AssetModel]) -> list[Asset]:
        return [self.to_domain(m) for m in models]
