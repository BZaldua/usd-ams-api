from pathlib import Path

from sqlalchemy.orm import Session

from src.database.connection import db_manager
from src.database.models import Asset, Version
from src.storage.storage_client import ObjectStorageClient
from src.usd.core import UsdCore


class UsdAMS:
    """Main Facade to orchestrate DB, Object Storage and USD."""

    def __init__(self):
        self.storage = ObjectStorageClient()

    def save_asset(self, name: str, asset_type: str) -> Asset:
        """Save new unique Asset."""
        session: Session = db_manager.get_session()
        try:
            existing = session.query(Asset).filter_by(name=name).first()
            if existing:
                return existing

            new_asset = Asset(name=name, asset_type=asset_type)
            session.add(new_asset)
            session.commit()
            session.refresh(new_asset)
            return new_asset
        finally:
            session.close()

    def publish_version(
        self, asset_name: str, local_usd_path: str, author: str, comment: str = ""
    ) -> Version:
        """
        Publish automatitation:
        1. Validate USD file.
        2. Calculate next version.
        3. Record USD metadata.
        4. Save USD file to Object Storage.
        5. Save data in Database.
        """
        session: Session = db_manager.get_session()
        try:
            asset = session.query(Asset).filter_by(name=asset_name).first()
            if not asset:
                raise ValueError(f"Asset '{asset_name}' no registrado en el AMS.")

            # 1. Validate USD file
            usd_meta = UsdCore.validate_and_extract_metadata(local_usd_path)

            # 2. Get next version
            last_version = (
                session.query(Version)
                .filter_by(asset_id=asset.id)
                .order_by(Version.version_number.desc())
                .first()
            )
            next_version_num = (last_version.version_number + 1) if last_version else 1
            version_str = f"v{next_version_num:03d}"

            # 3. Record USD metadata
            UsdCore.add_metadata(local_usd_path, version_str, author)

            # 4. Save USD to Object Storage
            ext = usd_meta["usd_format"]
            storage_key = f"assets/{asset.asset_type}/{asset.name}/{version_str}/{asset.name}.{ext}"
            self.storage.upload_file(local_usd_path, storage_key)

            # 5. Save data in Database
            version_entry = Version(
                asset_id=asset.id,
                version_number=next_version_num,
                storage_key=storage_key,
                usd_format=ext,
                up_axis=usd_meta["up_axis"],
                author=author,
                comment=comment,
            )
            session.add(version_entry)
            session.commit()
            session.refresh(version_entry)
            return version_entry
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()

    def get_latest_version_path(self, asset_name: str, download_dir: str) -> str:
        """Resolve and get latest version path."""
        session: Session = db_manager.get_session()
        try:
            asset = session.query(Asset).filter_by(name=asset_name).first()
            if not asset or not asset.versions:
                raise ValueError(f"No existing/available versions for '{asset_name}'.")

            latest: Version = max(asset.versions, key=lambda v: v.version_number)
            dest_path = Path(download_dir) / f"{asset.name}_latest.{latest.usd_format}"

            self.storage.download_file(latest.storage_key, str(dest_path))
            return str(dest_path)
        finally:
            session.close()
