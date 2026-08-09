from app.api.v1.schemas import RenderCreateResponseDTO, RenderTaskStatusResponseDTO
from app.domain import Render


class RenderMapper:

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
