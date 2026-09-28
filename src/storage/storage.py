from typing import Protocol


class StorageClientProtocol(Protocol):
    """Interface ensuring type safety and decoupling for storage implementations."""

    def upload_file(self, local_path: str, storage_key: str) -> None:
        """Upload a local file to the remote storage platform."""
        ...

    def download_file(self, storage_key: str, dest_path: str) -> None:
        """Download a remote file from storage to a local path."""
        ...
