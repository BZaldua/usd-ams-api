import boto3
from botocore.exceptions import ClientError

from config.settings import settings
from src.storage.storage import StorageClientProtocol


class ObjectStorageClient(StorageClientProtocol):
    """Boto3/S3 implementation that satisfies StorageClientProtocol."""

    def __init__(self) -> None:
        self.storage = boto3.client(
            "s3",
            endpoint_url=settings.STORAGE_ENDPOINT,
            aws_access_key_id=settings.STORAGE_ACCESS_KEY,
            aws_secret_access_key=settings.STORAGE_SECRET_KEY,
            use_ssl=settings.STORAGE_SECURE,
        )
        self.bucket = settings.STORAGE_BUCKET_NAME
        self._ensure_bucket_exists()

    def _ensure_bucket_exists(self) -> None:
        try:
            self.storage.head_bucket(Bucket=self.bucket)
        except ClientError:
            self.storage.create_bucket(Bucket=self.bucket)

    def upload_file(self, local_path: str, storage_key: str) -> None:
        """Upload USD file to Object Storage."""
        try:
            self.storage.upload_file(local_path, self.bucket, storage_key)
        except ClientError as e:
            raise IOError(f"Critical error uploading file to Storage: {e}")

    def download_file(self, storage_key: str, dest_path: str) -> None:
        """Download requested version of a USD file."""
        try:
            self.storage.download_file(self.bucket, storage_key, dest_path)
        except ClientError as e:
            raise FileNotFoundError(f"Asset with key {storage_key} does not exist: {e}")
