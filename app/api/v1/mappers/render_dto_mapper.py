from app.api.v1.schemas import (
    RenderCreateDTO,
    RenderCreateResponseDTO,
    RenderTaskStatusResponseDTO,
)
from app.domain import Asset, Publish, Render, RenderPriority, Task


class RenderDtoMapper:

    def to_render_create_response_dto(self, domain: Render) -> RenderCreateResponseDTO:
        return RenderCreateResponseDTO(task_id=domain.id)

    def to_render_task_status_response_dto(
        self, domain: Render
    ) -> RenderTaskStatusResponseDTO:
        return RenderTaskStatusResponseDTO(
            author=domain.author,
            created_at=domain.created_at,
            finished_at=domain.finished_at,
            priority=domain.priority.name,
            status=domain.status.name,
            task_id=domain.id,
        )

    def to_render(self, asset_id: int, dto: RenderCreateDTO) -> Render:
        version_mapping = {
            "model_version": 1,
            "texture_version": 2,
            "rig_version": 3,
            "layout_version": 4,
            "animation_version": 5,
            "vfx_version": 6,
            "light_version": 7,
        }

        selected_asset = Asset(id=asset_id)
        versions = dto.assets_version_selector
        assets = [
            self._get_publish(selected_asset, asset_type_id, version)
            for attr, asset_type_id in version_mapping.items()
            if (version := getattr(versions, attr, None))
        ]

        return Render(
            assets=assets, priority=RenderPriority[dto.priority], author=dto.author
        )

    def _get_publish(self, asset: Asset, task_id: int, asset_version: int) -> Publish:
        return Publish(task=Task(id=task_id), asset=asset, version=asset_version)
