from datetime import datetime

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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    versions: Mapped[list["Version"]] = relationship(
        "Version", back_populates="asset", cascade="all, delete-orphan"
    )


class Version(Base):
    """USD inmutable version."""

    __tablename__ = "versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), nullable=False)
    version_number: Mapped[int] = mapped_column(
        Integer, nullable=False
    )  # v001, v002...

    # S3 Object Storage Key Path (e.g.: assets/chars/hero/v002/hero.usdc)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)

    # USD Technical Metadata
    usd_format: Mapped[str] = mapped_column(String(8), nullable=False)  # usda, usdc
    up_axis: Mapped[str] = mapped_column(String(2), default="Y")
    author: Mapped[str] = mapped_column(String(64), nullable=False)
    comment: Mapped[str] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    asset: Mapped["Asset"] = relationship("Asset", back_populates="versions")

    __table_args__ = (
        UniqueConstraint("asset_id", "version_number", name="uq_asset_version"),
    )
