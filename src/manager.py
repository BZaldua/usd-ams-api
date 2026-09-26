from pathlib import Path
from typing import List

from sqlalchemy.future import select
from sqlalchemy.orm import Session, selectinload

from src.database.connection import db_manager
from src.database.models import Asset, Department, Review, Version
from src.exceptions import (
    AssetNotFoundError,
    DepartmentNotFoundError,
    VersionsNotFoundError,
)
from src.storage.storage_client import ObjectStorageClient
from src.usd.core import UsdCore


class UsdAMS:
    """Main Facade to orchestrate DB, Object Storage and USD."""

    def __init__(self):
        self.storage = ObjectStorageClient()

    async def save_asset(self, name: str, asset_type: str) -> Asset:
        """Save new unique Asset."""
        session: Session = db_manager.get_session()
        try:
            stmt = select(Asset).filter_by(name=name)
            result = await session.execute(stmt)
            existing = result.scalars().first()
            if existing:
                return existing

            new_asset = Asset(name=name, asset_type=asset_type)
            session.add(new_asset)
            await session.commit()
            await session.refresh(new_asset)
            return new_asset
        finally:
            await session.close()

    async def get_asset(self, name: str) -> Asset:
        """Get Asset by name."""
        session: Session = db_manager.get_session()
        try:
            stmt = select(Asset).filter_by(name=name)
            result = await session.execute(stmt)
            asset = result.scalars().first()
            if not asset:
                raise AssetNotFoundError(name)
            return asset
        finally:
            await session.close()

    async def get_all_assets(self) -> List[Asset]:
        """Get all available Assets list."""
        session: Session = db_manager.get_session()
        try:
            stmt = select(Asset).options(
                selectinload(Asset.departments)
                .selectinload(Department.versions)
                .selectinload(Version.review)
            )
            result = await session.execute(stmt)
            assets = result.scalars().all()
            return assets
        finally:
            await session.close()

    async def publish_version(
        self,
        asset_name: str,
        department_name: str,
        local_usd_path: str,
        author: str,
        comment: str = "",
    ) -> Version:
        """
        Publish automatitation:
        1. Get or create Department for Asset
        2. Validate USD file.
        3. Calculate next version.
        4. Record USD metadata.
        5. Save USD file to Object Storage.
        6. Save data in Database.
        """
        session: Session = db_manager.get_session()
        try:
            stmt = select(Asset).filter_by(name=asset_name)
            result = await session.execute(stmt)
            asset = result.scalars().first()
            if not asset:
                raise AssetNotFoundError(asset_name)

            # 1. Get or create Department
            stmt_dept = select(Department).filter_by(
                asset_id=asset.id, name=department_name
            )
            result_dept = await session.execute(stmt_dept)
            department = result_dept.scalars().first()
            if not department:
                department = Department(asset_id=asset.id, name=department_name)
                session.add(department)
                await session.flush()

            # 2. Validate USD file
            usd_meta = UsdCore.validate_and_extract_metadata(local_usd_path)

            # 2. Get next version
            stmt_version = (
                select(Version)
                .where(Version.department_id == department.id)
                .order_by(Version.version_number.desc())
            )
            result_version = await session.execute(stmt_version)
            last_version = result_version.scalars().first()
            next_version_num = (last_version.version_number + 1) if last_version else 1
            version_str = f"v{next_version_num:03d}"

            # 3. Record USD metadata
            UsdCore.add_metadata(local_usd_path, version_str, author)

            # 4. Save USD to Object Storage
            ext = usd_meta["usd_format"]
            # [PROJECT]_[ASSET_NAME/SHOT]_[DEPARTMENT/LAYER]_[VERSION].[EXT]
            storage_key = f"assets/{asset.name}/{department.name}/{asset.name}_{department.name}_{version_str}.{ext}"
            self.storage.upload_file(local_usd_path, storage_key)

            # 5. Save data in Database
            review = Review()
            session.add(review)
            await session.flush()

            version_entry = Version(
                department_id=department.id,
                version_number=next_version_num,
                storage_key=storage_key,
                usd_format=ext,
                up_axis=usd_meta["up_axis"],
                author=author,
                comment=comment,
                review_id=review.id,
            )
            session.add(version_entry)
            await session.commit()
            await session.refresh(version_entry)
            return version_entry
        except Exception as e:
            await session.rollback()
            raise e
        finally:
            await session.close()

    async def get_latest_version_path(
        self, asset_name: str, department_name: str, download_dir: str
    ) -> str:
        """Resolve and get latest version path."""
        session = db_manager.get_session()
        try:
            stmt = (
                select(Asset)
                .join(Asset.departments)
                .filter(Asset.name == asset_name, Department.name == department_name)
                .options(
                    selectinload(Asset.departments).selectinload(Department.versions)
                )
            )
            result = await session.execute(stmt)
            asset = result.scalars().first()
            if not asset:
                raise DepartmentNotFoundError(asset_name, department_name)

            target_dept = asset.departments[0]
            if not target_dept.versions:
                raise VersionsNotFoundError(asset_name, department_name)

            latest: Version = max(target_dept.versions, key=lambda v: v.version_number)
            version_str = f"v{latest.version_number:03d}"
            dest_path = (
                Path(download_dir)
                / f"{asset.name}_{department_name}_{version_str}.{latest.usd_format}"
            )

            self.storage.download_file(latest.storage_key, str(dest_path))
            return str(dest_path)
        finally:
            await session.close()
