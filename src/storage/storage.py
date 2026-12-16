from typing import Protocol


class StorageClientProtocol(Protocol):
    """Interface ensuring type safety and decoupling for storage implementations."""

    def upload_file(self, local_path: str, storage_key: str) -> None:
        """Upload a local file to the remote storage platform."""
        ...

    def download_file(self, storage_key: str, dest_path: str) -> None:
        """Download a remote file from storage to a local path."""
        ...

    def delete_file(self, storage_key: str) -> None:
        """Delete a file from remote storage (used for rollback compensation)."""
        ...

    def file_exists(self, storage_key: str) -> bool:
        """Check whether an object exists in remote storage."""
        ...

    def generate_presigned_url(self, storage_key: str, expires_in: int = 3600) -> str:
        """Generate a temporary pre-signed GET URL for DCC / ArResolver consumption."""
        ...
