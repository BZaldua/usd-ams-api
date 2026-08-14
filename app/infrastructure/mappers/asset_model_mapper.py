from app.domain import Asset
from app.infrastructure.models import AssetModel


class AssetModelMapper:

    def to_model(self, dto: Asset) -> AssetModel:
        return AssetModel(id=dto.id, name=dto.name, type=dto.type)

    def to_domain(self, model: AssetModel) -> Asset:
        return Asset(id=model.id, name=model.name, type=model.type)
