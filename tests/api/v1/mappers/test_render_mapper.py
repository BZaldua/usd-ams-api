from datetime import datetime

import pytest
from utils import MockAsset, MockPublish, MockTask

from app.api.v1.mappers import RenderMapper
from app.api.v1.schemas import RenderCreateResponseDTO, RenderTaskStatusResponseDTO
from app.domain import Render, RenderPriority, RenderStatus


@pytest.fixture
def mapper():
    return RenderMapper()


def test_to_render_create_response_dto(mapper):
    # Arrange
    render_status = 1
    render_priority = 1
    created_at = datetime.now()

    domain = Render(
        id=1234,
        status=RenderStatus(render_status),
        priority=RenderPriority(render_priority),
        author="John Doe",
        assets=_generate_asset_list(),
        created_at=created_at,
        finished_at=None,
    )

    # Act
    result = mapper.to_render_create_response_dto(domain)

    # Assert
    assert isinstance(result, RenderCreateResponseDTO)
    assert result.task_id == domain.id


def test_to_render_task_status_response_dto(mapper):
    # Arrange
    render_status = 1
    render_priority = 1
    created_at = datetime.now()
    finished_at = datetime.now()

    domain = Render(
        id=1234,
        status=RenderStatus(render_status),
        priority=RenderPriority(render_priority),
        author="John Doe",
        assets=_generate_asset_list(),
        created_at=created_at,
        finished_at=finished_at,
    )

    # Act
    result = mapper.to_render_task_status_response_dto(domain)

    # Assert
    assert isinstance(result, RenderTaskStatusResponseDTO)
    assert result.author == domain.author
    assert result.created_at == domain.created_at
    assert result.finished_at == domain.finished_at
    assert result.priority == domain.priority.name
    assert result.status == domain.status.name
    assert result.task_id == domain.id


def _generate_asset_list() -> list:
    return [
        MockPublish(
            asset=MockAsset(id=10, name="Hero", type="Mesh"),
            task=MockTask(id=5, name="Modeling"),
            version=1,
            author="John Doe",
        ),
        MockPublish(
            asset=MockAsset(id=14, name="Hero", type="Mesh"),
            task=MockTask(id=6, name="Rig"),
            version=2,
            author="Amanda Doe",
        ),
    ]
