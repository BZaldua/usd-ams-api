import boto3
from botocore.exceptions import ClientError

from config.settings import settings
from src.storage.storage import StorageClientProtocol


def _normalize_endpoint(endpoint: str, secure: bool) -> str:
    """Ensure S3 endpoint URL includes an explicit HTTP/HTTPS scheme."""
    if endpoint.startswith(("http://", "https://")):
        return endpoint
    scheme = "https" if secure else "http"
    return f"{scheme}://{endpoint}"


def _get_s3_error_code(exc: ClientError) -> str | None:
    return exc.response.get("Error", {}).get("Code")


class ObjectStorageClient(StorageClientProtocol):
    """Boto3/S3 implementation that satisfies StorageClientProtocol."""

    _NOT_FOUND_CODES = frozenset({"404", "NoSuchBucket", "NoSuchKey"})

    def __init__(self) -> None:
        endpoint = _normalize_endpoint(
            settings.STORAGE_ENDPOINT, settings.STORAGE_SECURE
        )
        self.storage = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=settings.STORAGE_ACCESS_KEY,
            aws_secret_access_key=settings.STORAGE_SECRET_KEY,
            use_ssl=settings.STORAGE_SECURE,
        )
        self.bucket = settings.STORAGE_BUCKET_NAME
        self._ensure_bucket_exists()

    def _ensure_bucket_exists(self) -> None:
        try:
            self.storage.head_bucket(Bucket=self.bucket)
        except ClientError as exc:
            if _get_s3_error_code(exc) in self._NOT_FOUND_CODES:
                self.storage.create_bucket(Bucket=self.bucket)
                return
            raise

    def upload_file(self, local_path: str, storage_key: str) -> None:
        """Upload USD or dependency file to Object Storage."""
        try:
            self.storage.upload_file(local_path, self.bucket, storage_key)
        except ClientError as exc:
            raise IOError(f"Critical error uploading file to Storage: {exc}") from exc

    def download_file(self, storage_key: str, dest_path: str) -> None:
        """Download requested version of a USD or dependency file."""
        try:
            self.storage.download_file(self.bucket, storage_key, dest_path)
        except ClientError as exc:
            if _get_s3_error_code(exc) in self._NOT_FOUND_CODES:
                raise FileNotFoundError(
                    f"Asset with key {storage_key} does not exist: {exc}"
                ) from exc
            raise IOError(
                f"Critical error downloading file '{storage_key}' from Storage: {exc}"
            ) from exc

    def delete_file(self, storage_key: str) -> None:
        """Delete an object from Storage (used to compensate failed DB transactions)."""
        try:
            self.storage.delete_object(Bucket=self.bucket, Key=storage_key)
        except ClientError as exc:
            raise IOError(
                f"Critical error deleting file '{storage_key}' from Storage: {exc}"
            ) from exc

    def file_exists(self, storage_key: str) -> bool:
        """Return True if the given storage_key exists in the bucket."""
        try:
            self.storage.head_object(Bucket=self.bucket, Key=storage_key)
            return True
        except ClientError as exc:
            if _get_s3_error_code(exc) in self._NOT_FOUND_CODES:
                return False
            raise

    def generate_presigned_url(self, storage_key: str, expires_in: int = 3600) -> str:
        """Generate a pre-signed GET URL for direct DCC / ArResolver access."""
        try:
            return self.storage.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": storage_key},
                ExpiresIn=expires_in,
            )
        except ClientError as exc:
            raise IOError(
                f"Critical error generating presigned URL for '{storage_key}': {exc}"
            ) from exc
