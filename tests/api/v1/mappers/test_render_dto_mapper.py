from datetime import datetime

import pytest
from utils import MockAsset, MockPublish, MockTask

from app.api.v1.mappers import RenderDtoMapper
from app.api.v1.schemas import (
    RenderAssetVersionSelectorDTO,
    RenderCreateDTO,
    RenderCreateResponseDTO,
    RenderTaskStatusResponseDTO,
)
from app.domain import Render, RenderPriority, RenderStatus


@pytest.fixture
def mapper():
    return RenderDtoMapper()


@pytest.fixture
def base_dto():
    selector = RenderAssetVersionSelectorDTO(
        model_version=None,
        texture_version=None,
        rig_version=None,
        layout_version=None,
        animation_version=None,
        vfx_version=None,
        light_version=None,
    )
    return RenderCreateDTO(
        asset_id=99,
        priority="HIGH",
        author="John Doe",
        assets_version_selector=selector,
    )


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


def test_to_render_with_some_versions_set(mapper, base_dto, mocker):
    # Arrange
    asset_id = 42
    base_dto.assets_version_selector.model_version = 10
    base_dto.assets_version_selector.animation_version = 5

    mock_asset_instance = MockAsset(id=asset_id)
    mocker.patch(
        "app.api.v1.mappers.render_dto_mapper.Asset", return_value=mock_asset_instance
    )

    # Act
    result = mapper.to_render(asset_id=asset_id, dto=base_dto)

    # Assert
    assert isinstance(result, Render)
    assert result.author == base_dto.author
    assert result.priority == RenderPriority[base_dto.priority]
    assert len(result.assets) == 2

    publish_model = result.assets[0]
    assert publish_model.asset == mock_asset_instance
    assert publish_model.task.id == 1
    assert publish_model.version == 10

    publish_anim = result.assets[1]
    assert publish_anim.asset == mock_asset_instance
    assert publish_anim.task.id == 5
    assert publish_anim.version == 5


def test_to_render_with_no_versions_selected(mapper, base_dto, mocker):
    # Arrange
    asset_id = 100
    mocker.patch(
        "app.api.v1.mappers.render_dto_mapper.Asset",
        return_value=MockAsset(id=asset_id),
    )

    # Act
    result = mapper.to_render(asset_id=asset_id, dto=base_dto)

    # Assert
    assert isinstance(result, Render)
    assert result.assets == []


def test_to_render_with_all_versions_mapped(mapper, base_dto, mocker):
    # Arrange
    asset_id = 77
    mocker.patch(
        "app.api.v1.mappers.render_dto_mapper.Asset",
        return_value=MockAsset(id=asset_id),
    )

    base_dto.assets_version_selector.model_version = 11
    base_dto.assets_version_selector.texture_version = 22
    base_dto.assets_version_selector.rig_version = 33
    base_dto.assets_version_selector.layout_version = 44
    base_dto.assets_version_selector.animation_version = 55
    base_dto.assets_version_selector.vfx_version = 66
    base_dto.assets_version_selector.light_version = 77

    # Act
    result = mapper.to_render(asset_id=asset_id, dto=base_dto)

    # Assert
    assert len(result.assets) == 7
    for index, expected_task_id in enumerate(range(1, 8)):
        publish_item = result.assets[index]
        assert publish_item.task.id == expected_task_id
        assert publish_item.version == expected_task_id * 11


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
