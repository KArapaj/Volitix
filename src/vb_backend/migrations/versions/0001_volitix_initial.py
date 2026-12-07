"""Initial schema: every table the ORM in src/vb_backend/models/models.py maps.

Revision ID: 0001_volitix_initial
Revises:
Create Date: 2026-05-03 00:00:00

Rewritten 2026-12-07. The original version of this revision created
`video_job` / `video_analytics` / `detection_feedback` with `created_at` /
`updated_at` columns and never created `video`, while the ORM maps `videojob` /
`videoanalytics` / `detectionfeedback` with `created` / `updated`. On an empty
database it produced a schema the API could not use. This version creates
exactly what the ORM declares; `alembic check` after `upgrade head` on an empty
database reports no differences (CI runs this).

The revision id is unchanged on purpose: databases already stamped at
`0001_volitix_initial` (built with `Base.metadata.create_all()` + `alembic
stamp head`, as the README used to describe) are not re-migrated and their
data is not touched.

The migration is idempotent: every table is created only if it is missing,
so it can also run against a database that already holds some of the tables,
including the upstream masouduut94 schema. For a pre-existing `video` table it
adds the upload-metadata columns that table lacks, as the original revision did.
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0001_volitix_initial"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _timestamps() -> list:
    """`created` / `updated` as every ORM model except the two below declares them."""
    return [
        sa.Column("created", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated", sa.TIMESTAMP(timezone=True), nullable=True),
    ]


def _video_upload_columns(backfill: bool = False) -> list:
    """Upload metadata on `video` (absent from the upstream schema).

    `backfill=True` gives `skill_level` a server default of 3 so that rows
    already in an upstream `video` table get the ORM's default skill level.
    """
    return [
        sa.Column("filename", sa.String(length=500), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("fps", sa.Float(), nullable=True),
        sa.Column("duration", sa.Float(), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=True),
        sa.Column("skill_level", sa.Integer(), nullable=True,
                  server_default="3" if backfill else None),
    ]


# Parent tables first: each entry may reference only tables listed above it.
TABLES = {
    "camera": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        *_timestamps(),
        sa.Column("angle_name", sa.String(length=100), nullable=True),
    ],
    "nation": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        *_timestamps(),
        sa.Column("name", sa.String(length=200), nullable=True),
        sa.Column("display_name", sa.String(length=200), nullable=True),
    ],
    "series": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        *_timestamps(),
        sa.Column("host", sa.String(length=100), nullable=True),
        sa.Column("start_date", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("end_date", sa.TIMESTAMP(timezone=True), nullable=True),
    ],
    "team": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        *_timestamps(),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("is_national_team", sa.Boolean(), nullable=True),
    ],
    "player": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        *_timestamps(),
        sa.Column("first_name", sa.String(length=200), nullable=True),
        sa.Column("last_name", sa.String(length=200), nullable=True),
        sa.Column("is_male", sa.Boolean(), nullable=True),
        sa.Column("is_right_handed", sa.Boolean(), nullable=True),
        sa.Column("role", sa.String(), nullable=True),
        sa.Column("age", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("weight", sa.Integer(), nullable=True),
        sa.Column("nation_id", sa.Integer(), sa.ForeignKey("nation.id", ondelete="CASCADE"), nullable=True),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("team.id", ondelete="CASCADE"), nullable=True),
    ],
    "video": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        *_timestamps(),
        sa.Column("camera_type_id", sa.Integer(), sa.ForeignKey("camera.id"), nullable=True),
        sa.Column("path", sa.String(length=500), nullable=False),
        *_video_upload_columns(),
    ],
    "match": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        *_timestamps(),
        sa.Column("series_id", sa.Integer(), sa.ForeignKey("series.id", ondelete="CASCADE"), nullable=True),
        sa.Column("video_id", sa.Integer(), sa.ForeignKey("video.id", ondelete="CASCADE"), nullable=True),
        sa.Column("team1_id", sa.Integer(), nullable=True),
        sa.Column("team2_id", sa.Integer(), nullable=True),
    ],
    "rally": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        *_timestamps(),
        sa.Column("match_id", sa.Integer(), sa.ForeignKey("match.id", ondelete="CASCADE"), nullable=True),
        sa.Column("clip_path", sa.String(length=200), nullable=True),
        sa.Column("start_frame", sa.Integer(), nullable=True),
        sa.Column("end_frame", sa.Integer(), nullable=True),
        sa.Column("order", sa.Integer(), nullable=True, unique=True),
        sa.Column("sets", sa.JSON(), nullable=True),
        sa.Column("spikes", sa.JSON(), nullable=True),
        sa.Column("blocks", sa.JSON(), nullable=True),
        sa.Column("receives", sa.JSON(), nullable=True),
        sa.Column("service", sa.JSON(), nullable=True),
        sa.Column("ball_positions", sa.JSON(), nullable=True),
        sa.Column("rally_states", sa.Text(), nullable=True),
        sa.Column("team1_positions", sa.JSON(), nullable=True),
        sa.Column("team2_positions", sa.JSON(), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
    ],
    "videojob": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("video_id", sa.Integer(), sa.ForeignKey("video.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("completed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        *_timestamps(),
    ],
    "videoanalytics": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("video_id", sa.Integer(), sa.ForeignKey("video.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        *_timestamps(),
        sa.Column("total_frames", sa.Integer(), nullable=True),
        sa.Column("processed_frames", sa.Integer(), nullable=True),
        sa.Column("play_frames", sa.Integer(), nullable=True),
        sa.Column("skipped_frames", sa.Integer(), nullable=True),
        sa.Column("spikes_count", sa.Integer(), nullable=False),
        sa.Column("blocks_count", sa.Integer(), nullable=False),
        sa.Column("sets_count", sa.Integer(), nullable=False),
        sa.Column("receives_count", sa.Integer(), nullable=False),
        sa.Column("serves_count", sa.Integer(), nullable=False),
        sa.Column("detections_json", sa.JSON(), nullable=True),
        sa.Column("raw_detections_json", sa.JSON(), nullable=True),
        sa.Column("summary_json", sa.JSON(), nullable=True),
        sa.Column("game_segments_json", sa.JSON(), nullable=True),
        sa.Column("cross_validation_json", sa.JSON(), nullable=True),
        sa.Column("inference_warnings_json", sa.JSON(), nullable=True),
        sa.Column("preprocessing_json", sa.JSON(), nullable=True),
        sa.Column("court_config_json", sa.JSON(), nullable=True),
        sa.Column("rallies_json", sa.JSON(), nullable=True),
    ],
    "detectionfeedback": lambda: [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("video_id", sa.Integer(), sa.ForeignKey("video.id", ondelete="CASCADE"), nullable=False),
        sa.Column("frame", sa.Integer(), nullable=False),
        sa.Column("original_action", sa.String(length=50), nullable=False),
        sa.Column("feedback_type", sa.String(length=20), nullable=False),
        sa.Column("corrected_action", sa.String(length=50), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("created", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    ],
}


def _existing_tables() -> set:
    # Offline mode (`alembic upgrade head --sql`) has no database to inspect:
    # emit the full schema, as for an empty database.
    if context.is_offline_mode():
        return set()
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    existing = _existing_tables()

    for name, columns in TABLES.items():
        if name not in existing:
            op.create_table(name, *columns())

    # Upstream `video` tables predate the upload-metadata columns.
    if "video" in existing:
        present = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("video")}
        missing = [c for c in _video_upload_columns(backfill=True) if c.name not in present]
        if missing:
            with op.batch_alter_table("video") as batch_op:
                for col in missing:
                    batch_op.add_column(col)


def downgrade() -> None:
    # Drops every table of the schema, children first. This deletes all data.
    existing = set(TABLES) if context.is_offline_mode() else _existing_tables()
    for name in reversed(list(TABLES)):
        if name in existing:
            op.drop_table(name)
