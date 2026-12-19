from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def uuid_string() -> str:
    return uuid4().hex


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=uuid_string,
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_extension: Mapped[str] = mapped_column(String(16), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    upload_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True,
    )
    storage_location: Mapped[str] = mapped_column(String(1024), nullable=False)
    validation_status: Mapped[str] = mapped_column(
        String(32),
        default="pending",
        nullable=False,
        index=True,
    )
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)

    conversions: Mapped[list["Conversion"]] = relationship(
        back_populates="document",
        cascade="all",
        passive_deletes=True,
    )


class Conversion(Base):
    __tablename__ = "conversions"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=uuid_string,
    )
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    input_format: Mapped[str] = mapped_column(String(32), nullable=False)
    output_format: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        default="queued",
        nullable=False,
        index=True,
    )
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    start_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True,
    )
    completion_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    processing_duration: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    document: Mapped["Document"] = relationship(back_populates="conversions")
    artifacts: Mapped[list["Artifact"]] = relationship(
        back_populates="conversion",
        cascade="all",
        passive_deletes=True,
    )


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=uuid_string,
    )
    conversion_id: Mapped[str] = mapped_column(
        ForeignKey("conversions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    generated_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    output_format: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_location: Mapped[str] = mapped_column(String(1024), nullable=False)
    creation_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True,
    )

    conversion: Mapped["Conversion"] = relationship(back_populates="artifacts")


class Setting(Base):
    __tablename__ = "settings"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=uuid_string,
    )
    setting_name: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
        index=True,
    )
    setting_value: Mapped[str] = mapped_column(Text, nullable=False)


class BackgroundJob(Base):
    __tablename__ = "background_jobs"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=uuid_string,
    )
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    conversion_id: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        default="queued",
        nullable=False,
        index=True,
    )
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    start_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True,
    )
    completion_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    processing_duration: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )


Index("ix_conversions_status_start", Conversion.status, Conversion.start_timestamp)
Index("ix_documents_extension_upload", Document.file_extension, Document.upload_timestamp)
