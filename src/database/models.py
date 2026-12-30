from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Asset(Base):
    """Represents Asset entity (e.g.: 'hero_character')."""

    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    asset_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # prop, character, set
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    departments: Mapped[list["Department"]] = relationship(
        "Department", back_populates="asset", cascade="all, delete-orphan"
    )
    masters: Mapped[list["MasterAssembly"]] = relationship(
        "MasterAssembly", back_populates="asset", cascade="all, delete-orphan"
    )


class Department(Base):
    """Represents a department branch inside a specific Asset (e.g., 'model' branch for 'hero_character')."""

    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Standard names: 'model', 'lookdev', 'rig', 'groom', 'cfx', 'anim'
    name: Mapped[str] = mapped_column(String(32), nullable=False)

    asset: Mapped["Asset"] = relationship("Asset", back_populates="departments")
    versions: Mapped[list["Version"]] = relationship(
        "Version", back_populates="department", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("asset_id", "name", name="uq_asset_department"),)


class Review(Base):
    """Immutable dailies review note / status transition entry for a version."""

    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(32), default="Pending", nullable=False)
    reviewer: Mapped[str] = mapped_column(String(64), nullable=True)
    comment: Mapped[str] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    version_id: Mapped[int] = mapped_column(
        ForeignKey("versions.id", ondelete="CASCADE"), nullable=False, index=True
    )

    version: Mapped["Version"] = relationship("Version", back_populates="reviews")


class AssetDependency(Base):
    """External file dependency (textures, UDIMs, sub-layers) linked to a Version."""

    __tablename__ = "asset_dependencies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version_id: Mapped[int] = mapped_column(
        ForeignKey("versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    relative_path: Mapped[str] = mapped_column(String(512), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    version: Mapped["Version"] = relationship("Version", back_populates="dependencies")

    __table_args__ = (
        UniqueConstraint(
            "version_id", "relative_path", name="uq_version_dependency_path"
        ),
    )


class Version(Base):
    """USD immutable version."""

    __tablename__ = "versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    variant_name: Mapped[str] = mapped_column(
        String(64), default="default", nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(
        Integer, nullable=False
    )  # v001, v002...

    # S3 Object Storage Key Path (e.g.: assets/hero_character/model/variants/default/v001/hero_character_model_default_v001.usdc)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    generate_proxy: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    has_proxy: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # USD Technical Metadata
    usd_format: Mapped[str] = mapped_column(String(8), nullable=False)  # usda, usdc, usd
    up_axis: Mapped[str] = mapped_column(String(2), default="Y", nullable=False)
    meters_per_unit: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    author: Mapped[str] = mapped_column(String(64), nullable=False)
    comment: Mapped[str] = mapped_column(String(256), nullable=True)
    review_status: Mapped[str] = mapped_column(
        String(32), default="Pending", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    department: Mapped["Department"] = relationship(
        "Department", back_populates="versions"
    )

    reviews: Mapped[list["Review"]] = relationship(
        "Review",
        back_populates="version",
        cascade="all, delete-orphan",
        order_by="Review.id",
    )

    dependencies: Mapped[list["AssetDependency"]] = relationship(
        "AssetDependency",
        back_populates="version",
        cascade="all, delete-orphan",
        order_by="AssetDependency.id",
    )

    @property
    def review(self) -> Optional["Review"]:
        """Return the most recent Review entry for backward-compatible serialization."""
        return self.reviews[-1] if self.reviews else None

    __table_args__ = (
        UniqueConstraint(
            "department_id",
            "variant_name",
            "version_number",
            name="uq_department_variant_version",
        ),
    )


class MasterAssembly(Base):
    """Immutable versioned master assembly generated from approved department layers."""

    __tablename__ = "master_assemblies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    preview_storage_key: Mapped[Optional[str]] = mapped_column(
        String(512), nullable=True, unique=True
    )
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    component_versions: Mapped[dict] = mapped_column(JSON, nullable=False)
    variants_manifest: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    asset: Mapped["Asset"] = relationship("Asset", back_populates="masters")

    __table_args__ = (
        UniqueConstraint(
            "asset_id", "version_number", name="uq_asset_master_version"
        ),
    )


class AssetDependencyEdge(Base):
    """Indexed directed edge between USD layers/assets for fast blast-radius queries."""

    __tablename__ = "asset_dependency_edges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_master_version: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, index=True
    )
    source_version_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("versions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    source_storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    target_asset_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), nullable=True, index=True
    )
    target_storage_key: Mapped[Optional[str]] = mapped_column(
        String(512), nullable=True, index=True
    )
    authored_path: Mapped[str] = mapped_column(String(512), nullable=False)
    arc_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # sublayer, reference, payload, asset_attr
    prim_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    __table_args__ = (
        UniqueConstraint(
            "source_storage_key",
            "authored_path",
            "arc_type",
            "prim_path",
            name="uq_source_dependency_edge",
        ),
        Index(
            "ix_asset_dependency_edges_target_source",
            "target_asset_id",
            "source_asset_id",
        ),
    )
