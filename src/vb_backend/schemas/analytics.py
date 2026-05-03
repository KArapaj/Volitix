"""
Pydantic schemas for the VideoAnalytics endpoints.

Shapes here mirror the TypeScript interfaces in `frontend/src/services/api.ts` —
keep them in sync.
"""
from typing import Any, Dict, List, Optional, Literal
from pydantic import BaseModel, ConfigDict, Field


# ── Action stats ──────────────────────────────────────────────────────────────
class ActionStatsSchema(BaseModel):
    """Top-level action counts for a video. Matches frontend `ActionStats`."""
    spikes: int = 0
    blocks: int = 0
    sets: int = 0
    receives: int = 0
    serves: int = 0
    total: int = 0


# ── Timeline ──────────────────────────────────────────────────────────────────
class DetectionFeedbackSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    feedback_type: Literal["confirm", "reject", "relabel"]
    corrected_action: Optional[str] = None


class TimelineEventSchema(BaseModel):
    frame: int
    timestamp: float
    action: str
    confidence: float
    snapshot_url: Optional[str] = None
    feedback: Optional[DetectionFeedbackSchema] = None
    team: Optional[str] = None
    court_x: Optional[float] = None
    court_y: Optional[float] = None
    track_id: Optional[str] = None


class TimelineDataSchema(BaseModel):
    video_id: int
    duration_seconds: float
    fps: float
    total_frames: int
    events: List[TimelineEventSchema]


# ── Game segments ─────────────────────────────────────────────────────────────
class GameSegmentSchema(BaseModel):
    start_frame: int
    end_frame: int
    timestamp_start: float
    timestamp_end: float
    game_state: Literal["play", "no-play", "service"]
    confidence: float = 0.0
    manually_corrected: Optional[bool] = None
    source: Optional[str] = None
    synthetic: Optional[bool] = None


class SegmentStatistics(BaseModel):
    count: int
    total_duration_seconds: float


class GameSegmentsDataSchema(BaseModel):
    video_id: int
    duration_seconds: float
    fps: float
    total_frames: int
    play_frames: int
    skipped_frames: int
    segments: List[GameSegmentSchema]
    segment_statistics: Dict[str, SegmentStatistics]


class AddGameSegmentSchema(BaseModel):
    game_state: Literal["play", "no-play", "service"]
    timestamp_start: float
    timestamp_end: float


class UpdateGameSegmentSchema(BaseModel):
    game_state: Optional[Literal["play", "no-play", "service"]] = None


# ── Cross validation ──────────────────────────────────────────────────────────
class CrossValidationFlagSchema(BaseModel):
    type: Literal["service_confirmed", "service_no_serve", "serve_no_service"]
    segment_start_frame: Optional[int] = None
    segment_end_frame: Optional[int] = None
    frame: Optional[int] = None
    timestamp_start: Optional[float] = None
    timestamp_end: Optional[float] = None
    timestamp: Optional[float] = None
    confidence: float = 0.0
    user_override: Optional[Literal["confirmed", "dismissed"]] = None


class CrossValidationSummary(BaseModel):
    service_confirmed: int = 0
    service_no_serve: int = 0
    serve_no_service: int = 0


class CrossValidationDataSchema(BaseModel):
    video_id: int
    flags: List[CrossValidationFlagSchema]
    summary: CrossValidationSummary


class CrossValidationOverrideSchema(BaseModel):
    user_override: Optional[Literal["confirmed", "dismissed"]] = None


# ── Court config ──────────────────────────────────────────────────────────────
class CourtConfigSchema(BaseModel):
    model_config = ConfigDict(extra="allow")
    team_a_name: str = "Team A"
    team_b_name: str = "Team B"
    net_position: Optional[Dict[str, Any]] = None
    team_left: Optional[str] = None
    team_right: Optional[str] = None
    side_switches: Optional[List[Dict[str, Any]]] = None
    frame_width: Optional[int] = None
    frame_height: Optional[int] = None


# ── Video URL ─────────────────────────────────────────────────────────────────
class VideoUrlDataSchema(BaseModel):
    video_id: int
    video_url: str


# ── Rallies ───────────────────────────────────────────────────────────────────
class RallyEventSchema(BaseModel):
    model_config = ConfigDict(extra="allow")
    rally_index: int
    start_frame: int
    end_frame: int
    timestamp_start: float
    timestamp_end: float
    duration_seconds: float
    action_sequence: List[str]
    action_count: int
    winner: Optional[str] = None
    winner_confidence: Optional[Literal["heuristic"]] = None
    inferred_events: Optional[List[Dict[str, Any]]] = None


class RalliesDataSchema(BaseModel):
    video_id: int
    rallies: List[RallyEventSchema]
    transition_matrix: Dict[str, Dict[str, int]] = Field(default_factory=dict)
    total_rallies: int


# ── Detection distribution ────────────────────────────────────────────────────
class RegulationEntrySchema(BaseModel):
    original_count: int
    regulated_count: int
    threshold_applied: float
    trigger: Literal["rate_cap", "ratio_check"]


class ActionCountsByStageSchema(BaseModel):
    raw: int
    nms: int
    regulated: int


class DetectionDistributionSchema(BaseModel):
    buckets: Dict[str, Dict[str, int]]
    raw_data_available: bool
    regulation_report: Optional[Dict[str, RegulationEntrySchema]] = None
    play_seconds: float
    action_counts_by_stage: Dict[str, ActionCountsByStageSchema]


# ── Inference warnings ────────────────────────────────────────────────────────
class InferenceWarningSchema(BaseModel):
    model_config = ConfigDict(extra="allow")
    type: str


class InferenceWarningsDataSchema(BaseModel):
    analytics_id: int
    warnings: List[InferenceWarningSchema]


# ── Feedback ──────────────────────────────────────────────────────────────────
class FeedbackSubmissionSchema(BaseModel):
    frame: int
    original_action: str
    feedback_type: Literal["confirm", "reject", "relabel"]
    corrected_action: Optional[str] = None
    confidence: Optional[float] = None


# ── Lightweight summary view ──────────────────────────────────────────────────
class VideoAnalyticsBaseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    video_id: int
    spikes_count: int = 0
    blocks_count: int = 0
    sets_count: int = 0
    receives_count: int = 0
    serves_count: int = 0
    total_frames: Optional[int] = None
    processed_frames: Optional[int] = None
    play_frames: Optional[int] = None
    skipped_frames: Optional[int] = None


class VideoAnalyticsCreateSchema(BaseModel):
    video_id: int


class VideoAnalyticsSummarySchema(BaseModel):
    """Wraps `summary_json` for the GET /summary endpoint."""
    model_config = ConfigDict(extra="allow")
    video_id: int
    summary: Dict[str, Any]
