from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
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


class Department(Base):
    """Represents a department branch inside a specific Asset (e.g., 'model' branch for 'hero_character')."""

    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Standard names: 'model', 'lookdev', 'rig', 'groom'
    name: Mapped[str] = mapped_column(String(32), nullable=False)

    asset: Mapped["Asset"] = relationship("Asset", back_populates="departments")
    versions: Mapped[list["Version"]] = relationship(
        "Version", back_populates="department", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("asset_id", "name", name="uq_asset_department"),)


class Review(Base):
    """Status and feedback of a specific version."""

    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(32), default="Pending", nullable=False)
    reviewer: Mapped[str] = mapped_column(String(64), nullable=True)
    comment: Mapped[str] = mapped_column(String(256), nullable=True)

    version_id: Mapped[int] = mapped_column(
        ForeignKey("versions.id", ondelete="CASCADE"), nullable=False, unique=True
    )

    version: Mapped["Version"] = relationship("Version", back_populates="review")


class Version(Base):
    """USD immutable version."""

    __tablename__ = "versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    department_id: Mapped[int] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(
        Integer, nullable=False
    )  # v001, v002...

    # S3 Object Storage Key Path (e.g.: assets/hero_character/model/hero_character_model_v001.usdc)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)

    # USD Technical Metadata
    usd_format: Mapped[str] = mapped_column(String(8), nullable=False)  # usda, usdc, usd
    up_axis: Mapped[str] = mapped_column(String(2), default="Y")
    author: Mapped[str] = mapped_column(String(64), nullable=False)
    comment: Mapped[str] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    department: Mapped["Department"] = relationship(
        "Department", back_populates="versions"
    )

    review: Mapped["Review"] = relationship(
        "Review", back_populates="version", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint(
            "department_id", "version_number", name="uq_department_version"
        ),
    )
