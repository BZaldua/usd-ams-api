from unittest.mock import AsyncMock, MagicMock

import pytest
from dishka import Provider, Scope, make_async_container, provide
from dishka.integrations.fastapi import setup_dishka
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.v1.endpoints import asset_router, task_router
from app.api.v1.mappers import AssetDtoMapper, TaskDtoMapper
from app.infrastructure.mappers import (
    AssetModelMapper,
    PublishModelMapper,
    TaskModelMapper,
)
from app.services import AssetService, PublishService, TaskService


class APIV1TestProvider(Provider):
    def __init__(
        self,
        task_service_mock: AsyncMock,
        asset_service_mock: AsyncMock,
        publish_service_mock: AsyncMock,
        task_dto_mapper_mock: MagicMock,
        asset_dto_mapper_mock: MagicMock,
        task_model_mapper_mock: MagicMock,
        asset_model_mapper_mock: MagicMock,
        publish_model_mapper_mock: MagicMock,
    ):
        super().__init__()
        self._task_service_mock = task_service_mock
        self._asset_service_mock = asset_service_mock
        self._publish_service_mock = publish_service_mock
        self._task_dto_mapper_mock = task_dto_mapper_mock
        self._asset_dto_mapper_mock = asset_dto_mapper_mock
        self._task_model_mapper_mock = task_model_mapper_mock
        self._asset_model_mapper_mock = asset_model_mapper_mock
        self._publish_model_mapper_mock = publish_model_mapper_mock

    @provide(scope=Scope.REQUEST)
    def get_task_service(self) -> TaskService:
        return self._task_service_mock

    @provide(scope=Scope.REQUEST)
    def get_asset_service(self) -> AssetService:
        return self._asset_service_mock

    @provide(scope=Scope.REQUEST)
    def get_publish_service(self) -> PublishService:
        return self._publish_service_mock

    @provide(scope=Scope.APP)
    def get_task_dto_mapper_mock(self) -> TaskDtoMapper:
        return self._task_dto_mapper_mock

    @provide(scope=Scope.APP)
    def get_asset_dto_mapper_mock(self) -> AssetDtoMapper:
        return self._asset_dto_mapper_mock

    @provide(scope=Scope.APP)
    def get_task_model_mapper_mock(self) -> TaskModelMapper:
        return self._task_model_mapper_mock

    @provide(scope=Scope.APP)
    def get_asset_model_mapper_mock(self) -> AssetModelMapper:
        return self._asset_model_mapper_mock

    @provide(scope=Scope.APP)
    def get_publish_model_mapper_mock(self) -> PublishModelMapper:
        return self._publish_model_mapper_mock


@pytest.fixture
def task_service_mock():
    return AsyncMock(spec=TaskService)


@pytest.fixture
def asset_service_mock():
    return AsyncMock(spec=AssetService)


@pytest.fixture
def publish_service_mock():
    return AsyncMock(spec=PublishService)


@pytest.fixture
def task_dto_mapper_mock():
    return MagicMock(spec=TaskDtoMapper)


@pytest.fixture
def asset_dto_mapper_mock():
    return MagicMock(spec=AssetDtoMapper)


@pytest.fixture
def task_model_mapper_mock():
    return MagicMock(spec=TaskModelMapper)


@pytest.fixture
def asset_model_mapper_mock():
    return MagicMock(spec=AssetModelMapper)


@pytest.fixture
def publish_model_mapper_mock():
    return MagicMock(spec=PublishModelMapper)


@pytest.fixture
async def client(
    task_service_mock,
    asset_service_mock,
    publish_service_mock,
    task_dto_mapper_mock,
    asset_dto_mapper_mock,
    task_model_mapper_mock,
    asset_model_mapper_mock,
    publish_model_mapper_mock,
):
    app = FastAPI()

    app.include_router(task_router)
    app.include_router(asset_router)

    provider = APIV1TestProvider(
        task_service_mock,
        asset_service_mock,
        publish_service_mock,
        task_dto_mapper_mock,
        asset_dto_mapper_mock,
        task_model_mapper_mock,
        asset_model_mapper_mock,
        publish_model_mapper_mock,
    )
    container = make_async_container(provider)
    setup_dishka(container, app)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as cl:
        yield cl

    await container.close()
