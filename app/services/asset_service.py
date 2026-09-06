from app.domain import Asset
from app.domain.exceptions import AssetNotFoundException
from app.infrastructure.mappers import AssetModelMapper
from app.infrastructure.models import AssetModel
from app.infrastructure.repositories import AssetRepository


class AssetService:
    def __init__(self, repository: AssetRepository, mapper: AssetModelMapper):
        self._repository = repository
        self._mapper = mapper

    async def get_all(self) -> list[Asset]:
        asset_models: list[AssetModel] = await self._repository.get_all()
        return self._mapper.lst_to_domai(asset_models)

    async def create(self, asset: Asset) -> Asset:
        new_asset = self._mapper.to_model(asset)
        saved_asset: AssetModel = await self._repository.add(new_asset)
        return self._mapper.to_domain(saved_asset)

    async def get_by_id(self, id: int) -> Asset:
        asset_model: AssetModel = await self._repository.get_by_id(id)
        if not asset_model:
            raise AssetNotFoundException(id)
        return self._mapper.to_domain(asset_model)
