"""Volitix initial schema: video_job, video_analytics, detection_feedback,
plus upload-metadata columns on video.

Revision ID: 0001_volitix_initial
Revises:
Create Date: 2026-05-03 00:00:00

This migration is idempotent: it inspects existing tables/columns before
creating anything so it can be applied to a database that already contains
the legacy masouduut94 schema.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0001_volitix_initial"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(inspector, name: str) -> bool:
    return name in inspector.get_table_names()


def _has_column(inspector, table: str, col: str) -> bool:
    if not _has_table(inspector, table):
        return False
    return any(c["name"] == col for c in inspector.get_columns(table))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # ── Add upload-metadata columns to existing `video` table ────────
    new_video_cols = [
        ("filename", sa.Column("filename", sa.String(length=500), nullable=True)),
        ("width", sa.Column("width", sa.Integer(), nullable=True)),
        ("height", sa.Column("height", sa.Integer(), nullable=True)),
        ("fps", sa.Column("fps", sa.Float(), nullable=True)),
        ("duration", sa.Column("duration", sa.Float(), nullable=True)),
        ("file_size", sa.Column("file_size", sa.Integer(), nullable=True)),
        ("skill_level", sa.Column("skill_level", sa.Integer(), nullable=True, server_default="3")),
    ]
    if _has_table(inspector, "video"):
        with op.batch_alter_table("video") as batch_op:
            for col_name, col in new_video_cols:
                if not _has_column(inspector, "video", col_name):
                    batch_op.add_column(col)

    # ── video_job ────────────────────────────────────────────────────
    if not _has_table(inspector, "video_job"):
        op.create_table(
            "video_job",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("video_id", sa.Integer(), sa.ForeignKey("video.id", ondelete="CASCADE"), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("progress", sa.Float(), nullable=False, server_default="0"),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("started_at", sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column("completed_at", sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.TIMESTAMP(timezone=True), nullable=True),
        )

    # ── video_analytics ──────────────────────────────────────────────
    if not _has_table(inspector, "video_analytics"):
        op.create_table(
            "video_analytics",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("video_id", sa.Integer(), sa.ForeignKey("video.id", ondelete="CASCADE"),
                      nullable=False, unique=True),
            sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.TIMESTAMP(timezone=True), nullable=True),
            sa.Column("total_frames", sa.Integer(), nullable=True),
            sa.Column("processed_frames", sa.Integer(), nullable=True),
            sa.Column("play_frames", sa.Integer(), nullable=True),
            sa.Column("skipped_frames", sa.Integer(), nullable=True),
            sa.Column("spikes_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("blocks_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("sets_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("receives_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("serves_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("detections_json", sa.JSON(), nullable=True),
            sa.Column("raw_detections_json", sa.JSON(), nullable=True),
            sa.Column("summary_json", sa.JSON(), nullable=True),
            sa.Column("game_segments_json", sa.JSON(), nullable=True),
            sa.Column("cross_validation_json", sa.JSON(), nullable=True),
            sa.Column("inference_warnings_json", sa.JSON(), nullable=True),
            sa.Column("preprocessing_json", sa.JSON(), nullable=True),
            sa.Column("court_config_json", sa.JSON(), nullable=True),
            sa.Column("rallies_json", sa.JSON(), nullable=True),
        )

    # ── detection_feedback ───────────────────────────────────────────
    if not _has_table(inspector, "detection_feedback"):
        op.create_table(
            "detection_feedback",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("video_id", sa.Integer(), sa.ForeignKey("video.id", ondelete="CASCADE"), nullable=False),
            sa.Column("frame", sa.Integer(), nullable=False),
            sa.Column("original_action", sa.String(length=50), nullable=False),
            sa.Column("feedback_type", sa.String(length=20), nullable=False),
            sa.Column("corrected_action", sa.String(length=50), nullable=True),
            sa.Column("confidence", sa.Float(), nullable=True),
            sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_table(inspector, "detection_feedback"):
        op.drop_table("detection_feedback")
    if _has_table(inspector, "video_analytics"):
        op.drop_table("video_analytics")
    if _has_table(inspector, "video_job"):
        op.drop_table("video_job")

    # Drop upload-metadata columns from video.
    drop_cols = ["skill_level", "file_size", "duration", "fps", "height", "width", "filename"]
    if _has_table(inspector, "video"):
        with op.batch_alter_table("video") as batch_op:
            for col in drop_cols:
                if _has_column(inspector, "video", col):
                    batch_op.drop_column(col)
