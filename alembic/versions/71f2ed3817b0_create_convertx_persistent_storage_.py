"""create convertx persistent storage tables

Revision ID: 71f2ed3817b0
Revises: 
Create Date: 2026-12-19 18:35:17.161181
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '71f2ed3817b0'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("file_extension", sa.String(length=16), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("upload_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("storage_location", sa.String(length=1024), nullable=False),
        sa.Column("validation_status", sa.String(length=32), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_documents_upload_timestamp", "documents", ["upload_timestamp"])
    op.create_index("ix_documents_validation_status", "documents", ["validation_status"])
    op.create_index(
        "ix_documents_extension_upload",
        "documents",
        ["file_extension", "upload_timestamp"],
    )

    op.create_table(
        "conversions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("document_id", sa.String(length=32), nullable=False),
        sa.Column("input_format", sa.String(length=32), nullable=False),
        sa.Column("output_format", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("start_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completion_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processing_duration", sa.Float(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_conversions_document_id", "conversions", ["document_id"])
    op.create_index("ix_conversions_output_format", "conversions", ["output_format"])
    op.create_index("ix_conversions_status", "conversions", ["status"])
    op.create_index("ix_conversions_start_timestamp", "conversions", ["start_timestamp"])
    op.create_index(
        "ix_conversions_status_start",
        "conversions",
        ["status", "start_timestamp"],
    )

    op.create_table(
        "artifacts",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("conversion_id", sa.String(length=32), nullable=False),
        sa.Column("generated_filename", sa.String(length=255), nullable=False),
        sa.Column("output_format", sa.String(length=64), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("storage_location", sa.String(length=1024), nullable=False),
        sa.Column("creation_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversion_id"],
            ["conversions.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_artifacts_conversion_id", "artifacts", ["conversion_id"])
    op.create_index(
        "ix_artifacts_creation_timestamp",
        "artifacts",
        ["creation_timestamp"],
    )

    op.create_table(
        "settings",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("setting_name", sa.String(length=128), nullable=False),
        sa.Column("setting_value", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("setting_name"),
    )
    op.create_index("ix_settings_setting_name", "settings", ["setting_name"])


def downgrade() -> None:
    op.drop_table("settings")
    op.drop_table("artifacts")
    op.drop_table("conversions")
    op.drop_table("documents")
