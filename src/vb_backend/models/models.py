"""
This is the core ORM objects to interact with DB.
Note that you need to initialize the Postgres/Mysql tables before running this script.

$ sudo -i -u postgres
$ psql
$ CREATE DATABASE volleyball;
or
$ DROP DATABASE volleyball;
$ CREATE DATABASE volleyball;

relationships in SQLALCHEMY ORM
https://vegibit.com/sqlalchemy-orm-relationships-one-to-many-many-to-one-many-to-many/

"""
from datetime import datetime
from typing_extensions import List
from sqlalchemy import (
    Column, Integer, String, Text, JSON, Boolean, ForeignKey, TIMESTAMP,
    ForeignKeyConstraint, Float,
)
from sqlalchemy.sql import func
from sqlalchemy.orm import Mapped, relationship, declared_attr

from ..db.engine import Base, get_db


class Team(Base):
    id: Mapped[int] = Column(Integer, primary_key=True)
    created: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated: Mapped[datetime] = Column(TIMESTAMP(timezone=True), default=None, onupdate=func.now())
    name: Mapped[str] = Column(String(200), nullable=False)
    is_national_team: Mapped[bool] = Column(Boolean, default=True)

    @declared_attr
    def __tablename__(cls):
        return cls.__name__.lower()


class Nation(Base):
    id: Mapped[int] = Column(Integer, primary_key=True)
    created: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated: Mapped[datetime] = Column(TIMESTAMP(timezone=True), default=None, onupdate=func.now())
    name: Mapped[str] = Column(String(200))
    display_name: Mapped[str] = Column(String(200))

    @declared_attr
    def __tablename__(cls):
        return cls.__name__.lower()


class Player(Base):
    id: Mapped[int] = Column(Integer, primary_key=True)
    created: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated: Mapped[datetime] = Column(TIMESTAMP(timezone=True), default=None, onupdate=func.now())
    first_name: Mapped[str] = Column(String(200))
    last_name: Mapped[str] = Column(String(200))
    is_male: Mapped[bool] = Column(Boolean)
    is_right_handed: Mapped[bool] = Column(Boolean)
    role: Mapped[str] = Column(String)
    age: Mapped[int] = Column(Integer)
    height: Mapped[int] = Column(Integer)
    weight: Mapped[int] = Column(Integer)
    nation_id: Mapped[int] = Column(Integer, ForeignKey("nation.id", ondelete="CASCADE"))
    team_id: Mapped[int] = Column(Integer, ForeignKey("team.id", ondelete="CASCADE"))

    ForeignKeyConstraint(("team_id",), ["team.id"], name="fk_element_player_team_id")
    ForeignKeyConstraint(("nation_id",), ["nation.id"], name="fk_element_player_nation_id")

    @declared_attr
    def __tablename__(cls):
        return cls.__name__.lower()

    def get_team(self):
        db = get_db()
        return db.get(Team, self.team_id).one()

    def get_nation(self):
        db = get_db()
        return db.get(Nation, self.nation_id).one()


class Series(Base):
    id: Mapped[int] = Column(Integer, primary_key=True)
    created: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated: Mapped[datetime] = Column(TIMESTAMP(timezone=True), default=None, onupdate=func.now())
    host: Mapped[str] = Column(String(100))
    start_date: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    end_date: Mapped[datetime] = Column(TIMESTAMP(timezone=True), default=None, onupdate=func.now())

    @declared_attr
    def __tablename__(cls):
        return cls.__name__.lower()

    def matches(self):
        db = get_db()
        return db.query(Match).filter(Match.series_id == self.id).all()


class Camera(Base):
    id: Mapped[int] = Column(Integer, primary_key=True)
    created: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated: Mapped[datetime] = Column(TIMESTAMP(timezone=True), default=None, onupdate=func.now())
    angle_name: Mapped[str] = Column(String(100))

    @declared_attr
    def __tablename__(cls):
        return cls.__name__.lower()


class Match(Base):
    id: Mapped[int] = Column(Integer, primary_key=True)
    created: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated: Mapped[datetime] = Column(TIMESTAMP(timezone=True), default=None, onupdate=func.now())
    series_id: Mapped[int] = Column(Integer, ForeignKey('series.id', ondelete="CASCADE"))
    video_id: Mapped[int] = Column(Integer, ForeignKey("video.id", ondelete="CASCADE"))
    team1_id: Mapped[int] = Column(Integer)
    team2_id: Mapped[int] = Column(Integer)

    rallies: Mapped[List["Rally"]] = relationship('Rally', lazy='joined', primaryjoin="Match.id == Rally.match_id")

    ForeignKeyConstraint(("series_id",), ["series.id"], name="fk_element_series_id")
    ForeignKeyConstraint(("video_id",), ["video.id"], name="fk_element_video_id")

    @declared_attr
    def __tablename__(cls):
        return cls.__name__.lower()

    def team1(self):
        db = get_db()
        return db.get(Team, self.team1_id).one()

    def team2(self):
        db = get_db()
        return db.get(Team, self.team2_id).one()

    def series(self):
        db = get_db()
        return db.get(Series, self.series_id).one()

    def get_rallies(self):
        db = get_db()
        return db.query(Rally).filter(Rally.match_id == self.id).all()

    def video(self):
        db = get_db()
        return db.get(Video, self.video_id).one()


class Video(Base):
    id: Mapped[int] = Column(Integer, primary_key=True)
    created: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated: Mapped[datetime] = Column(TIMESTAMP(timezone=True), default=None, onupdate=func.now())
    camera_type_id: Mapped[int] = Column(Integer, ForeignKey('camera.id'), nullable=True)
    path: Mapped[str] = Column(String(500), nullable=False)

    # ── Volitix upload metadata ───────────────────────────────────────
    # All nullable so existing rows from the legacy schema remain valid.
    filename: Mapped[str] = Column(String(500), nullable=True)
    width: Mapped[int] = Column(Integer, nullable=True)
    height: Mapped[int] = Column(Integer, nullable=True)
    fps: Mapped[float] = Column(Float, nullable=True)
    duration: Mapped[float] = Column(Float, nullable=True)
    file_size: Mapped[int] = Column(Integer, nullable=True)
    # Sportas UK 1-5 skill level supplied at upload time
    skill_level: Mapped[int] = Column(Integer, nullable=True, default=3)

    @declared_attr
    def __tablename__(cls):
        return cls.__name__.lower()


class VideoJob(Base):
    """Background processing job for a single uploaded video."""
    id: Mapped[int] = Column(Integer, primary_key=True)
    video_id: Mapped[int] = Column(
        Integer, ForeignKey('video.id', ondelete="CASCADE"), nullable=False
    )
    # status: pending | processing | completed | failed
    status: Mapped[str] = Column(String(20), nullable=False, default="pending")
    progress: Mapped[float] = Column(Float, nullable=False, default=0.0)
    error_message: Mapped[str] = Column(Text, nullable=True)
    started_at: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at: Mapped[datetime] = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = Column(
        TIMESTAMP(timezone=True), default=None, onupdate=func.now()
    )

    @declared_attr
    def __tablename__(cls):
        return "video_job"


class VideoAnalytics(Base):
    """Persisted output of the three-pass video processor."""
    id: Mapped[int] = Column(Integer, primary_key=True)
    video_id: Mapped[int] = Column(
        Integer, ForeignKey('video.id', ondelete="CASCADE"), nullable=False, unique=True
    )
    created_at: Mapped[datetime] = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = Column(
        TIMESTAMP(timezone=True), default=None, onupdate=func.now()
    )

    # ── Coarse counts (mirrored from action_counts inside summary_json) ──
    total_frames: Mapped[int] = Column(Integer, nullable=True)
    processed_frames: Mapped[int] = Column(Integer, nullable=True)
    play_frames: Mapped[int] = Column(Integer, nullable=True)
    skipped_frames: Mapped[int] = Column(Integer, nullable=True)
    spikes_count: Mapped[int] = Column(Integer, nullable=False, default=0)
    blocks_count: Mapped[int] = Column(Integer, nullable=False, default=0)
    sets_count: Mapped[int] = Column(Integer, nullable=False, default=0)
    receives_count: Mapped[int] = Column(Integer, nullable=False, default=0)
    serves_count: Mapped[int] = Column(Integer, nullable=False, default=0)

    # ── JSON payloads (see CLAUDE.md for shape contracts) ────────────
    detections_json: Mapped[dict] = Column(JSON, nullable=True)
    raw_detections_json: Mapped[dict] = Column(JSON, nullable=True)
    summary_json: Mapped[dict] = Column(JSON, nullable=True)
    game_segments_json: Mapped[list] = Column(JSON, nullable=True)
    cross_validation_json: Mapped[list] = Column(JSON, nullable=True)
    inference_warnings_json: Mapped[list] = Column(JSON, nullable=True)
    preprocessing_json: Mapped[dict] = Column(JSON, nullable=True)
    court_config_json: Mapped[dict] = Column(JSON, nullable=True)
    rallies_json: Mapped[list] = Column(JSON, nullable=True)

    @declared_attr
    def __tablename__(cls):
        return "video_analytics"


class DetectionFeedback(Base):
    """Human-in-the-loop feedback on a single detection event."""
    id: Mapped[int] = Column(Integer, primary_key=True)
    video_id: Mapped[int] = Column(
        Integer, ForeignKey('video.id', ondelete="CASCADE"), nullable=False
    )
    frame: Mapped[int] = Column(Integer, nullable=False)
    original_action: Mapped[str] = Column(String(50), nullable=False)
    # confirm | reject | relabel
    feedback_type: Mapped[str] = Column(String(20), nullable=False)
    corrected_action: Mapped[str] = Column(String(50), nullable=True)
    confidence: Mapped[float] = Column(Float, nullable=True)
    created_at: Mapped[datetime] = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )

    @declared_attr
    def __tablename__(cls):
        return "detection_feedback"


class Rally(Base):
    """
    Args:
        match_id: the db id of the match that the rally belongs to
        clip_path: The clipped video of the whole rally.
        start_frame: denotes where exactly in the match video, the rally clip gets started from.
        end_frame: denotes where exactly in the match video, the rally clip finishes.
        rally_order: this shows the ordinal number of the rally in the video.
        sets: the detected sets and their attributes.
        spikes: the detected spikes and their attributes.
        blocks: the detected blocks and their attributes.
        receives: the detected receives and their attributes.
        service: the detected services and their attributes.
        ball_positions: the detected balls and their positioning.
        rally_states: Denotes the output of the game state classification.
        team1_positions: Team1 players positioning.
        team2_positions: Team2 players positioning.
        result: The results of the rally. scores, the referee gesture results, the reason the rally ended.
    """
    id: Mapped[int] = Column(Integer, primary_key=True)
    created: Mapped[datetime] = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated: Mapped[datetime] = Column(TIMESTAMP(timezone=True), default=None, onupdate=func.now())
    match_id: Mapped[int] = Column(Integer, ForeignKey('match.id', ondelete="CASCADE"))
    clip_path: Mapped[str] = Column(String(200))
    start_frame: Mapped[int] = Column(Integer)
    end_frame: Mapped[int] = Column(Integer)
    order: Mapped[int] = Column(Integer, unique=True)
    sets: Mapped[dict] = Column(JSON)
    spikes: Mapped[dict] = Column(JSON)
    blocks: Mapped[dict] = Column(JSON)
    receives: Mapped[dict] = Column(JSON)
    service: Mapped[dict] = Column(JSON)
    ball_positions: Mapped[dict] = Column(JSON)
    rally_states: Mapped[str] = Column(Text)
    team1_positions: Mapped[dict] = Column(JSON)
    team2_positions: Mapped[dict] = Column(JSON)
    result: Mapped[dict] = Column(JSON)

    ForeignKeyConstraint(("match_id",), ["match.id"], name="fk_element_match_id")

    def get_match(self):
        db = get_db()
        return db.get(Match, self.match_id).one()

    @declared_attr
    def __tablename__(cls):
        return cls.__name__.lower()
