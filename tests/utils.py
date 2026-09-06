from datetime import datetime
from unittest.mock import MagicMock

from app.infrastructure.models import AssetModel, PublishModel, TaskModel


class MockAsset:
    def __init__(self, id, name, type):
        self.id = id
        self.name = name
        self.type = type


class MockAssetModel(MagicMock):
    def __init__(self, id: int | None, name: str, type: str, **kwargs):
        super().__init__(spec=AssetModel, **kwargs)
        self.id = id
        self.name = name
        self.type = type


class MockTask:
    def __init__(self, id, name):
        self.id = id
        self.name = name


class MockTaskModel(MagicMock):
    def __init__(self, id: int | None, name: str, **kwargs):
        super().__init__(spec=TaskModel, **kwargs)
        self.id = id
        self.name = name


class MockPublish:
    def __init__(self, asset, task, version, author):
        self.asset = asset
        self.task = task
        self.version = version
        self.author = author


class MockPublishModel(MagicMock):
    def __init__(
        self,
        id: int | None,
        asset_id: int,
        task_id: int,
        version: int,
        fs_path: str,
        created_at: datetime | None,
        author=str,
        **kwargs,
    ):
        super().__init__(spec=PublishModel, **kwargs)
        self.id = id
        self.asset_id = asset_id
        self.task_id = task_id
        self.version = version
        self.fs_path = fs_path
        self.created_at = created_at
        self.author = author
