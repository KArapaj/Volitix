# Volleyball Analytics — Architecture Reference

> Personal technical reference. Explains *why* decisions were made, not just *what* they are.
> Generated from the actual source code. Constants and values are verified against implementation.

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Video Upload & Job Lifecycle](#2-video-upload--job-lifecycle)
3. [ML Pipeline: Three-Pass Processing](#3-ml-pipeline-three-pass-processing)
4. [ML Manager Submodule](#4-ml-manager-submodule-srcml_manager)
5. [Training & Evaluation](#5-training--evaluation)
6. [Database Schema](#6-database-schema)
7. [API Reference](#7-api-reference)
8. [Frontend Architecture](#8-frontend-architecture)
9. [Design Decisions & Known Limitations](#9-design-decisions--known-limitations)

---

## 1. System Overview

### Component Map

```
Browser (React + Vite)
        │
        │  HTTP / REST + static files
        ▼
FastAPI Backend  ──────────────────────────────────────────┐
  - Upload API                                             │
  - Analytics API                                          │
  - Job status API                                         │
  - Static file mounts (/videos/, /snapshots/)             │
        │                                                   │
        │  Redis/RQ enqueue                                 │
        ▼                                                   │
  RQ Worker (run_worker.py)                                 │
    └─ video_processor.py (3-pass pipeline)                 │ SQLite
         ├─ Pass 1: VideoMAE (game state)                   │  (SQLAlchemy
         ├─ Pass 2: YOLOv8 (action detection)               │   + Alembic)
         ├─ Pass 3: YOLO11n-pose + Norfair + jersey_color   │
         └─ post-processing, cross-validation, rally group  │
                                                            │
  All passes read/write VideoAnalytics DB record ──────────┘
```

### Technology Stack

| Layer | Technology | Why |
|---|---|---|
| Frontend | React 18 + TypeScript + Vite | Fast HMR dev cycle; typed API contract |
| HTTP client | Axios | Typed wrappers; interceptor support |
| Backend | FastAPI | Async-ready; automatic OpenAPI docs; Pydantic validation |
| ORM | SQLAlchemy (declarative) | Python-native; Alembic migration tooling |
| Migrations | Alembic | Reproducible schema evolution; `render_as_batch` for SQLite |
| Database | SQLite | Zero-ops; single-file; sufficient for single-node workload |
| Job queue | Redis + RQ | Simple; persistent; visible queue for long CPU/GPU jobs |
| Game state ML | VideoMAE (HuggingFace Transformers) | Temporal context; fine-tuned on volleyball segments |
| Action ML | YOLOv8 (Ultralytics) | Fast single-frame detection; 6 volleyball action classes |
| Player tracking | YOLO11n-pose + Norfair | Lightweight pose model; Norfair handles occlusion gaps |
| Color clustering | scikit-learn K-means | Simple, interpretable; no GPU needed post-detection |
| Frame processing | OpenCV | Standard; handles all input container formats |

### Startup Commands

```bash
# Backend (from project root)
uvicorn src.vb_backend.app:app --reload

# Worker (separate terminal)
python run_worker.py

# Frontend
cd frontend && npm run dev

# Apply pending DB migrations
python -m alembic upgrade head
```

### Configuration

All runtime config lives in `.env` at the project root. See `.env.example` for the full template.
Key variables: `DATABASE_URL`, `REDIS_URL`, `CORS_ORIGINS`, `UPLOAD_DIR`.
The `Settings` class in `src/vb_backend/core/config.py` (pydantic-settings) centralizes everything — no hardcoded connection strings anywhere.

---

## 2. Video Upload & Job Lifecycle

### Full Lifecycle Trace

```
POST /api/upload/
  │
  ├─ Validate extension (.mp4 .avi .mov .mkv .webm)
  ├─ Stream to uploads/videos/{uuid}_{filename} (1 MB chunks)
  ├─ Extract metadata via OpenCV (fps, width, height, frame_count, duration)
  ├─ Check MAX_STORED_VIDEOS=5 → auto-purge oldest (files + snapshots + DB cascade)
  ├─ INSERT Video record
  ├─ INSERT VideoJob record (status=pending, progress=0)
  ├─ enqueue_video_processing(video_id, job_id) → Redis queue
  └─ Return VideoUploadResponse { video_id, job_id, filename, status }

RQ Worker picks up job:
  └─ process_video_task(video_id, job_id)
       ├─ Set status=processing
       ├─ Pass 1: classify_game_segments() — VideoMAE (progress 0→30%)
       ├─ Pass 2: action detection — YOLOv8 (progress 30→85%)
       ├─ Pass 3: run_team_color_detection() — pose+jersey (progress 85→99%)
       ├─ post_process_detections() — penalties + NMS + thresholds
       ├─ cross_validate_service() — compare VideoMAE vs YOLO serve
       ├─ apply inference rules — short segment filter, speculative services, spike inference
       ├─ group_rallies() — service-to-service rally groupings
       ├─ INSERT/UPDATE VideoAnalytics (all JSON columns)
       └─ Set status=completed, progress=100
```

### Storage & Purge

- **Limit**: `MAX_STORED_VIDEOS = 5` — when a 6th upload arrives, the oldest Video record (by `created`) is deleted first. This cascades to VideoJob, VideoAnalytics, DetectionFeedback, and removes the file from disk plus the entire `uploads/snapshots/{video_id}/` directory.
- **Chunked write**: 1 MB chunks prevents loading the entire video into memory on upload.
- **Allowed extensions**: `.mp4`, `.avi`, `.mov`, `.mkv`, `.webm`

### Job Status Lifecycle

```
pending → processing → completed
                    ↘ failed (error_message set)
```

Frontend polls `GET /api/jobs/{job_id}` every 2 seconds, reading `progress` (0–100) and `status`.
The worker updates `progress` between passes so the user sees a live progress bar.

---

## 3. ML Pipeline: Three-Pass Processing

### Flowchart

```mermaid
flowchart TD
    A[Video File] --> B

    subgraph P1["Pass 1 — Game State (0→30%)"]
        B["classify_game_segments()
        VideoMAE • SEGMENT_FRAMES=48 • STEP=32"]
        B --> C["Segments: play / no-play / service
        + BOUNDARY_BUFFER_FRAMES=60"]
    end

    C --> D

    subgraph P2["Pass 2 — Action Detection (30→85%)"]
        D["compute_processable_ranges()
        Process only play+service frames
        YOLOv8 every ACTION_DETECTION_STEP=3 frames"]
        D --> E["Context penalties (no-play, orphan serve,
        service context, ball proximity)"]
        E --> F["Temporal NMS per class
        (serve=150, spike/block=45, receive/set=30 frames)"]
        F --> G["Burst filter (cooldown: serve=120, others=15 frames)"]
        G --> H["Adaptive threshold regulation
        (rate caps + ratio checks, max 3 iterations)"]
        H --> I["Snapshots saved to uploads/snapshots/{video_id}/"]
    end

    I --> J

    subgraph P3["Pass 3 — Player Tracking (85→99%)"]
        J["run_team_color_detection()
        YOLO11n-pose every PASS3_DETECTION_STEP=15 frames"]
        J --> K["Norfair tracker per segment
        (resets between segments)"]
        K --> L["Torso crop → HSV K-means(k=3)
        → per-track median color"]
        L --> M["K-means(k=2) across all tracks
        → Team A / Team B clusters"]
        M --> N["Silhouette score + libero outlier detection"]
    end

    N --> O

    subgraph POST["Post-Processing"]
        O["cross_validate_service()
        VideoMAE segments vs YOLO serve detections"]
        O --> P["group_rallies()
        Service-to-service boundaries → winner heuristic"]
        P --> Q["assign_jersey_teams_to_detections()
        Map jersey clusters → team names"]
    end

    Q --> R[(VideoAnalytics DB)]
```

---

### Pass 1 — Game State Classification (VideoMAE)

**Why VideoMAE**: Single-frame models can't distinguish a ball in the air (play) from the same
ball at rest in a player's hands (no-play). VideoMAE takes a sequence of frames and encodes
temporal flow, making it far more reliable at boundary detection.

| Constant | Value | Rationale |
|---|---|---|
| `SEGMENT_FRAMES` | 48 | 3× the model's native 16-frame window; provides richer temporal context |
| `CLASSIFICATION_STEP` | 32 | Overlapping windows (48 frames, 32-frame step → 16-frame overlap) smooth boundary detection |
| `SKIP_CONFIDENCE_THRESHOLD` | 0.85 | Only skip processing if the model is *very* confident it's no-play; avoids missing edge-of-play actions |
| `BOUNDARY_BUFFER_FRAMES` | 60 | ~2s at 30fps; extends play regions on both sides of state transitions to avoid cutting active rallies |

**Output**: List of `{start_frame, end_frame, game_state, confidence}` segments. Consecutive
segments with the same state are merged by `merge_consecutive_segments()`.

---

### Pass 2 — Action Detection (YOLOv8)

**Why restrict to play/service frames**: Running YOLOv8 on every frame is expensive and
generates false positives during timeouts, substitutions, and dead ball periods. The VideoMAE
mask from Pass 1 reduces processed frames by ~40–60% on typical match footage.

#### Detection Constants

| Constant | Value | Rationale |
|---|---|---|
| `ACTION_DETECTION_STEP` | 3 | Every 3rd frame ≈ 10 fps effective rate; sufficient for ~0.1s action precision |
| `SERVICE_CONFIDENCE_BOOST` | 0.20 | When VideoMAE says "service", YOLO serve confidence gets a +0.20 bonus; reduces missed serves |
| `conf_threshold` | 0.25 | Low base threshold; post-processing pipeline handles false positive suppression |

#### 4-Layer Post-Processing Pipeline

**Layer 1 — Context Penalties** (applied per detection before NMS):

Rationale: Raw YOLO detections don't know about game state. A "spike" detected during a timeout
is almost certainly a false positive. These penalties downgrade confidence so the detection is
likely to fall below the final threshold.

| Penalty | Value | Applied When |
|---|---|---|
| `NO_PLAY_CONFIDENCE_PENALTY` | 0.4 | Any action detected inside a no-play segment |
| `ORPHAN_SERVE_PENALTY` | 0.35 | Serve detected outside any service segment |
| `SERVICE_CONTEXT_PENALTY` | 0.45 | Spike or block detected during service motion |
| `BALL_PROXIMITY_PENALTY` | 0.5 | Action detected but no ball within `BALL_PROXIMITY_DISTANCE=500`px in ±`BALL_PROXIMITY_FRAMES=3` sampled frames |

**Layer 2 — Temporal NMS** (per-class sliding window, peak confidence wins):

Rationale: YOLO fires on every sampled frame, so a single real spike generates 3–5 nearby
detections. NMS collapses each burst to the single highest-confidence frame.

```python
NMS_WINDOW_FRAMES = {
    "serve":   150,  # ~5s — serves are widely spaced
    "spike":    45,  # ~1.5s
    "block":    45,
    "receive":  30,  # ~1s
    "set":      30,
}
```

**Layer 3 — Burst Filter** (`ACTION_COOLDOWN_FRAMES`):

A second, harder dedup pass. Serves get a much longer cooldown (`CLASS_COOLDOWN_OVERRIDES = {"serve": 120}`) because two serves physically cannot occur within 4 seconds.

**Layer 4 — Ball Proximity Gate**:

Rationale: In volleyball, every scored action (spike, block, serve) involves the ball. If no ball
bbox is detected within 500px of the action detection in nearby frames, the detection is more
likely to be a player gesture than a real action.

#### Adaptive Threshold Regulation

Rationale: Across different videos (court size, camera angle, player skill level), the raw
detection rate varies enormously. Hard-coded thresholds would over-fire on some videos and
miss actions on others. The regulation loop adjusts per-class thresholds iteratively until
detection rates fall within physically reasonable bounds.

| Constant | Value |
|---|---|
| `REGULATION_STEP` | 0.05 |
| `MAX_REGULATED_THRESHOLD` | 0.75 |
| `MAX_REGULATION_ITERATIONS` | 3 |
| `MIN_REGULATION_CONFIDENCE` | 0.50 |

**Rate caps (actions per rally)**:
```python
RATE_CAPS = {
    "spike":   {"soft": 8.0,  "hard": 12.0},
    "block":   {"soft": 5.0,  "hard": 8.0},
    "receive": {"soft": 12.0, "hard": 18.0},
    "set":     {"soft": 8.0,  "hard": 12.0},
    "serve":   {"soft": 6.0,  "hard": 10.0},
}
```

**Ratio checks** (cross-class consistency):
```python
RATIO_CHECKS = [
    ("spike",   "serve",  0.3, 3.0),  # spike/serve ratio must be 0.3–3.0
    ("receive", "serve",  0.5, 6.0),
    ("set",     "spike",  0.5, 3.0),
]
```

#### Snapshots

Annotated JPEG frames are saved to `uploads/snapshots/{video_id}/{frame:06d}_{class}.jpg`
at `SNAPSHOT_JPEG_QUALITY = 85`. Saved at the NMS-selected peak-confidence frame, not at every
detection frame.

---

### Pass 3 — Player Tracking + Jersey Color Team Detection

**Why a separate pass**: Player tracking is expensive (pose model + tracker per frame) and only
makes sense for play/service frames where players are actively engaged. Running it inline with
Pass 2 would complicate the action detection loop.

#### Detection & Tracking Constants

| Constant | Value | Rationale |
|---|---|---|
| `PASS3_DETECTION_STEP` | 15 | Sparser than Pass 2 (15 vs 3) — tracking interpolates between frames |
| `MAX_COLOR_SAMPLES` | 2000 | Cap to bound K-means computation time |
| `MIN_PLAYER_BBOX_AREA` | 1500 px² | Distant players have too few pixels for reliable color extraction |
| `MIN_KEYPOINT_CONFIDENCE` | 0.3 | Below this, keypoints are too noisy for polygon-based torso crop |

**Norfair tracker settings** (per-segment reset):
- `distance_function = "iou"`, `distance_threshold = 0.7` (match if IoU ≥ 0.3)
- `hit_counter_max = 5` — increased from default to handle the 15-frame detection gap
- `initialization_delay = 0` — immediately assign track IDs

#### Torso Extraction

**Priority order**:
1. **Keypoint polygon** (preferred): Connect shoulder + hip keypoints into a quadrilateral with 5px padding. Most accurate — isolates jersey pixels, avoids skin and shorts.
2. **Heuristic crop** (fallback when keypoints low-confidence): Central 60% height × 80% width of the player bbox, skipping top 20% (head) and bottom 20% (legs).

#### Color Extraction

HSV K-means(k=3) on filtered torso pixels. Pre-filtering removes:
- Shadows: `V < BLACK_V_THRESHOLD = 40`
- Highlights/floor: `S < WHITE_S_THRESHOLD = 30` AND `V > WHITE_V_THRESHOLD = 220`
- Minimum: `MIN_PIXELS_FOR_KMEANS = 100` pixels after filtering

k=3 intentionally over-segments (jersey color, skin tone, noise) — the dominant cluster is
selected as the representative jersey color.

#### Team Clustering

K-means(k=2) across all per-track median HSV colors → two team clusters.

**Quality gate**: Silhouette score computed on the two-cluster solution.
- `> 0.5` — strong separation (team colors clearly distinct)
- `0.3–0.5` — moderate (usable)
- `< LOW_SEPARATION_THRESHOLD = 0.3` — too similar; jersey-based attribution disabled, `team = null`

**Libero detection**: Tracks with distance > `OUTLIER_STD_THRESHOLD = 2.0` σ from their
assigned cluster center are flagged as potential liberos.

---

### Service Cross-Validation

Runs after Pass 1 + Pass 2. Compares VideoMAE service segments against YOLO serve detections.

| Flag | Meaning |
|---|---|
| `service_confirmed` | VideoMAE service segment contains a YOLO serve detection — consistent |
| `service_no_serve` | VideoMAE says service, but no YOLO serve found — suspicious segment |
| `serve_no_service` | YOLO serve detected outside any VideoMAE service segment — orphan detection |

Re-runs automatically when a user manually corrects a game segment via `PUT /api/analytics/{id}/game-segments/{index}`.
Users can override individual flags via `PUT /api/analytics/{id}/cross-validation/{index}`.

---

### Rally Grouping

`group_rallies()` partitions the match into service-to-service rallies.

- **Boundaries**: Rally starts at each serve detection, ends at the next serve (or end of match).
- **Winner heuristic**: The last spike (or serve, if no spike) detection in the rally is attributed to the winning team — crude but functional without manual annotation.
- **Output**: `VideoAnalytics.rallies_json` — list of `{start_frame, end_frame, action_sequence, duration_seconds, winner}`.

---

### Post-Processing Inference Rules

After Pass 3 completes, a set of inference rules runs to fill gaps that the ML models miss.
These rules produce `inference_warnings_json` — inferred events are **not** added to `detections_json`
or action counts; they exist solely as warnings for review.

1. **`filter_short_segments()`** — Merge non-service segments shorter than 3 seconds into the longer neighboring segment. Prevents tiny mis-classified fragments from fragmenting the timeline.
2. **`insert_speculative_services()`** — Insert a synthetic service segment before any long play segment (>10s) that has no preceding service. Addresses VideoMAE under-detection of service phases.
3. **`promote_or_demote_synthetics()`** — Validate synthetic services against cross-validation results. Synthetics corroborated by YOLO serve detections are promoted; unsupported ones are demoted. Also creates post-hoc service events from orphan serves.
4. **`apply_inference_rules()`** — Infer missing spike events in set→block gaps (within 90 frames). A set followed by a block with no spike in between almost certainly contained a spike that the model missed.

**Output**: `VideoAnalytics.inference_warnings_json` — list of warnings with rule name, inferred event details, and confidence rationale.

---

## 4. ML Manager Submodule (`src/ml_manager/`)

The `src/ml_manager/` directory is a git submodule with its own `pyproject.toml` and `README`.
It provides a clean, model-agnostic interface so the worker never imports Ultralytics or
HuggingFace directly — only `MLManager`.

### Public API

```python
class MLManager:
    def __init__(self, weights_config=None, device=None)
    # device auto-selection: CUDA if available, else CPU

    def classify_game_state(self, frame_list: list[np.ndarray]) -> GameStateResult
    def detect_players(self, frame: np.ndarray, conf_threshold=0.35) -> list[Player]
    def detect_actions(self, frame: np.ndarray) -> list[Detection]
    def detect_ball(self, frame: np.ndarray) -> Detection | None
    def segment_court(self, frame: np.ndarray) -> CourtSegmentation
    def detect_all(self, frame: np.ndarray) -> AllDetections
```

### Weight Paths

```
weights/
  action/best.pt        — YOLOv8 action detection (6 classes)
  ball/best.pt          — ball-only detector
  court/best.pt         — court segmentation
  game_state/           — VideoMAE fine-tuned checkpoint
```

Weight auto-download from Google Drive via `check_weights_availability()` if files are missing.

### Enums (must match YOLO model class names exactly)

```python
class VolleyballAction(StrEnum):
    SPIKE = "spike"
    BLOCK = "block"
    RECEIVE = "receive"
    SERVE = "serve"
    SET = "set"
    BALL = "ball"

class GameState(StrEnum):
    PLAY = "play"
    NO_PLAY = "no-play"
    SERVICE = "service"
    UNKNOWN = "unknown"
```

> **Critical**: If the YOLO model is retrained with different class names, `VolleyballAction` must
> be updated to match exactly. A mismatch causes silent prediction failures.

### Visualization & Tracking

- `draw_detections()`, `draw_game_state()`, `create_trajectory_plot()` — available for scripts/debugging
- `VolleyballTracker` — Norfair-based tracker with `get_ball_trajectory()`, `get_player_tracks()`

---

## 5. Training & Evaluation

### Data Sources

- **Primary**: YouTube volleyball matches from the Volleyball Watchdog channel
- **Annotation tools**: SuperAnnotate (primary) and CVAT (secondary)
- **Conversion notebooks**: `notebooks/data_conversion/` — converts SuperAnnotate and CVAT exports to YOLO bounding-box format

### Training Scripts (`scripts/training/`)

| Script | Purpose |
|---|---|
| `train_from_scratch.py` | Full YOLOv8 training on action detection dataset |
| `train_frozen_backbone.py` | Frozen-backbone fine-tuning (faster, less data needed) |
| `finetune_action_model.py` | Fine-tune existing weights on new data |
| `notebooks/finetune_colab.ipynb` | Colab-compatible training for GPU access |

### Data Pipeline (`scripts/data/`)

- `prepare_volleyvision_dataset.py`, `prepare_roboflow_dataset.py` — dataset import/normalization
- `merge_datasets.py` — combine multiple annotation sources
- `pseudo_label.py` — ML-assisted annotation for unannotated frames
- `augment.py` — offline augmentation (flip, crop, HSV jitter)
- `generate_play_noplay.py` — generate binary play/no-play labels for VideoMAE fine-tuning
- `split_train_test.py`, `yolo_split_train_test.py` — stratified dataset splitting

### Evaluation

- `scripts/utils/evaluate_model.py`, `diagnose_model.py` — per-class metrics on held-out test set
- **Key finding**: In-domain (same camera angle, same teams) performance exceeds 90% mAP.
  Cross-domain generalization is significantly weaker — spike/block fail on unseen footage with
  different court backgrounds or camera heights. Full evaluation results in `REPORT.md §4`.
- **Feedback export**: `scripts/utils/export_feedback.py` — exports human-in-the-loop corrections
  from `DetectionFeedback` table as a YOLO-compatible dataset for future retraining rounds.

---

## 6. Database Schema

### Engine

- SQLite, managed entirely by Alembic (`render_as_batch=True` enables ALTER TABLE via table-copy).
- `Base.metadata.create_all()` was removed from `app.py` — the app will fail to start against a
  fresh DB unless migrations have been applied first. This is intentional: it prevents silent
  schema drift.

### Models

#### `Video`
```
id            PK
created       datetime
updated       datetime
path          str — absolute path on disk
filename      str
file_size     int (bytes)
duration      float (seconds)
fps           float
width         int
height        int
```

#### `VideoJob`
```
id            PK
created       datetime
updated       datetime
video_id      FK → Video (cascade delete)
status        str: pending | processing | completed | failed
progress      int (0–100)
error_message str (nullable)
started_at    datetime (nullable)
completed_at  datetime (nullable)
```

#### `VideoAnalytics`
```
id               PK
created          datetime
updated          datetime
video_id         FK → Video (unique — one analytics record per video)
total_frames     int
processed_frames int
play_frames      int
skipped_frames   int

-- Action count columns (integer)
spikes_count     int
blocks_count     int
sets_count       int
receives_count   int
serves_count     int

-- JSON columns (all nullable, stored as TEXT)
detections_json        — frame→[{class_name, confidence, bbox, team, jersey_team, track_id, court_x, court_y}]
raw_detections_json    — pre-post-processing detections (for distribution analysis / debugging)
summary_json           — human-readable stats dict (includes inference_rules key)
game_segments_json     — [{start_frame, end_frame, game_state, confidence, manually_corrected}]
cross_validation_json  — service cross-validation flags with user_override support
court_config_json      — {team_a_name, team_b_name, net_position, side_switches, frame_width, frame_height}
inference_warnings_json — post-processing inference warnings + inferred events (not added to action counts)
preprocessing_json     — FPS normalization, brightness, court crop report
rallies_json           — [{start_frame, end_frame, action_sequence, duration_seconds, winner}]
```

#### `DetectionFeedback`
```
id               PK
created          datetime
video_id         FK → Video (cascade delete)
frame            int
original_action  str
feedback_type    str: confirm | reject | relabel
corrected_action str (nullable — only for relabel)
confidence       float
```

#### Legacy Match-Level Models

`Team`, `Nation`, `Player`, `Series`, `Camera`, `Match`, `Rally` — exist in the schema from the
original data modelling phase. Not used by the current analytics pipeline. Retained for potential
future match-level statistics features.

### Migration History (Alembic)

Apply all: `python -m alembic upgrade head`

| # | Revision | Description |
|---|---|---|
| 1 | `bb522c8e50da` | Initial schema |
| 2 | `b82564809c5d` | Add `cross_validation_json`, `court_config_json`, `team_stats_json` |
| 3 | `b2db76bf1765` | Add `DetectionFeedback` table |
| 4 | `ada581055298` | Drop `digs_count` (no "dig" class in YOLO model) |
| 5 | `a1b2c3d4e5f6` | Add `rallies_json` |
| 6 | `5d8db50a296a` | Add `raw_detections_json` |
| 7 | `1d2752c2b22f` | Add `player_tracking_json` |
| 8 | `c3f4d5e6f7a8` | Drop `player_tracking_json` and `team_stats_json` |
| 9 | `de0e3a55e270` | Add `inference_warnings_json`, `preprocessing_json` |

### Alembic Commands

```bash
python -m alembic upgrade head          # apply all pending migrations
python -m alembic revision --autogenerate -m "description"   # generate migration
python -m alembic current               # show applied revision
python -m alembic downgrade -1          # roll back one migration
```

---

## 7. API Reference

Base URL (dev): `http://localhost:8000`

### Upload

| Method | Path | Description | Response |
|---|---|---|---|
| POST | `/api/upload/` | Upload video file (multipart) | `VideoUploadResponse { video_id, job_id, filename, status }` |

### Jobs

| Method | Path | Description |
|---|---|---|
| GET | `/api/jobs/{id}` | Poll job status + progress |
| GET | `/api/jobs/video/{video_id}` | Get job for a video |
| GET | `/api/jobs/status/{status}` | List jobs by status |

### Videos

| Method | Path | Description |
|---|---|---|
| GET | `/api/videos/` | List all videos |
| GET | `/api/videos/{id}` | Get video metadata |
| DELETE | `/api/videos/{id}` | Delete video + cascade |

### Analytics

All under `/api/analytics/{video_id}/`:

| Method | Suffix | Description | Side Effects |
|---|---|---|---|
| GET | `/stats` | Action counts with timeline deduplication + feedback integration | — |
| GET | `/timeline` | Deduplicated action events (snapshot URLs, team, court coords) | — |
| GET | `/game-segments` | Play/no-play/service segments with statistics | — |
| PUT | `/game-segments/{index}` | Manually correct a segment's game state | Re-runs cross-validation |
| GET | `/video-url` | Video file URL for frontend player | — |
| GET | `/summary` | Human-readable summary text | — |
| GET | `/download` | Full JSON export of all analytics data | — |
| GET | `/court-config` | Get team names, net position, side switches | — |
| PUT | `/court-config` | Update team names / net position | Re-runs team attribution (no ML) |
| GET | `/cross-validation` | Service cross-validation flags | — |
| PUT | `/cross-validation/{index}` | User override (confirmed / dismissed) | — |
| PUT | `/cross-validation/{flag}` | Override cross-validation flag by type | — |
| GET | `/rallies` | Rally list + action transition matrix | — |
| PUT | `/cluster-swap` | Swap Team A / Team B cluster assignment | Re-runs team attribution |
| GET | `/detection-distribution` | Confidence histogram + regulation report | — |
| GET | `/inference-warnings` | Post-processing inference warnings + inferred events | — |
| POST | `/game-segments` | Add a new game segment | Re-runs cross-validation |
| DELETE | `/` | Delete analytics record for this video | Cascade removal |
| POST | `/feedback` | Submit detection feedback (confirm/reject/relabel) | — |
| GET | `/feedback` | List all feedback for this video | — |
| DELETE | `/feedback/{fid}` | Delete a feedback entry | — |

### Timeline Endpoint — Deduplication Detail

The `/timeline` endpoint applies its own cooldown logic (distinct from the worker's burst filter)
to present a clean event list. Per-class windows:

```python
TIMELINE_COOLDOWN_FRAMES = {
    "serve": 150,   # ~5s
    "spike":  45,
    "block":  45,
    "receive": 45,
    "set":     45,
}
```

Per-class minimum confidence thresholds applied at the timeline layer:
```python
PER_CLASS_MIN_CONFIDENCE = {
    "spike":   0.55,
    "block":   0.65,
    "receive": 0.50,
    "set":     0.50,
    "serve":   0.50,
}
```

Snapshot lookup uses a `search_window = 45` frame tolerance to match the NMS-shifted detection
frame to the saved snapshot filename.

### Static Files

| Mount | Serves | Source Dir |
|---|---|---|
| `/snapshots/` | Annotated JPEG frames | `uploads/snapshots/` |
| `/videos/` | Uploaded video files | `uploads/videos/` |

---

## 8. Frontend Architecture

### Stack

React 18 + TypeScript, Vite dev server (`cd frontend && npm run dev`), Axios for API calls,
**TanStack Query** (`QueryClientProvider` in `main.tsx`) for server state caching and refetching.
No UI framework — custom CSS. All API calls are typed wrappers in `frontend/src/services/api.ts`.

### Application States

```typescript
type AppState = 'upload' | 'processing' | 'results' | 'error'
type UiMode   = 'simple' | 'advanced'  // controls visibility of debug/distribution panels
```

### Component Tree

```
main.tsx  (QueryClientProvider wraps entire app)
└── App.tsx  (manages AppState, video_id, job_id)
    ├── LandingHero.tsx          — multipart file upload → sets video_id + job_id
    │                              (AppState: upload)
    ├── ProcessingStatus.tsx     — polls GET /api/jobs/{id} every 2s
    │                              (AppState: processing → results on completion)
    ├── pages/ReportPage.tsx     — split layout (main analytics dashboard)
    │   │   (AppState: results)
    │   ├─ [left — scrollable analytics panel]
    │   │   ├── ActionStatsTable.tsx        — action count summary table
    │   │   ├── ActionTimeline.tsx          — game state band, action markers,
    │   │   │                                 event list, cross-validation warnings,
    │   │   │                                 segment correction UI
    │   │   │                                 → clicking any event calls seekTo()
    │   │   ├── CourtConfig.tsx             — team name inputs, cluster swap button,
    │   │   │                                 draggable net line overlay, team stats
    │   │   ├── DetectionAnalytics.tsx      — confidence histogram + regulation report
    │   │   │                                 (visible in 'advanced' mode)
    │   │   └── CoachReportPDF.tsx          — PDF export button
    │   │
    │   └─ [right — sticky video player]
    │       └── VideoPlayer.tsx             — HTML5 <video>
    │                                         exposes seekTo(seconds) via
    │                                         forwardRef + useImperativeHandle
    └── pages/HistoryPage.tsx    — list of previously analyzed videos
```

### Key Interactions

- **Seek on click**: `ActionTimeline` and `CourtConfig` hold a ref to `VideoPlayer` and call
  `seekTo(seconds)` when the user clicks a timeline event or segment.
- **Optimistic UI**: Court config and cross-validation overrides update local state immediately,
  then submit to the API. On error, state rolls back.
- **Polling**: `ProcessingStatus` polls every 2 seconds; on `status === 'completed'` it calls the
  parent's `onComplete(video_id)` callback to transition to results view.

---

## 9. Design Decisions & Known Limitations

### 1. No "dig" Class

The YOLOv8 action detector was trained on 6 classes: `ball`, `block`, `receive`, `set`, `spike`,
`serve`. "Dig" was considered during dataset design but excluded because (a) the visual
appearance of a dig overlaps heavily with "receive" in broadcast footage — the same low-arm
platform pass looks identical from a distance — and (b) labellers showed low inter-annotator
agreement on the dig/receive distinction. Adding a dig class requires freshly annotated data
with clear camera-angle guidelines. The `digs_count` column was removed via Alembic migration
`ada581055298` to eliminate a misleading always-zero field.

### 2. Spatial Team Attribution Deprecated

The original team attribution strategy was spatial: if a player's bbox center was to the left
of the net line, they belonged to Team A; to the right, Team B. This worked for overhead/side
cameras but failed for the dominant footage type: consumer cameras filming from behind one end
of the court. From that angle, both teams are roughly in front of the camera at different depths,
not left/right of net, making spatial attribution meaningless. The system still reads and writes
`court_config_json` (net position, side switches) for backward compatibility, but jersey color
K-means clustering (`jersey_color.py`) is now the primary attribution method.

### 3. Silhouette Score Gating

Jersey color clustering is only applied to team attribution when the silhouette score exceeds
`LOW_SEPARATION_THRESHOLD = 0.3`. Below this, the two team clusters overlap in color space —
usually because both teams wear similarly-colored jerseys, the lighting is very flat, or the
video resolution is low. In these cases `team` is set to `null` on all detections rather than
making unreliable assignments. The frontend renders team badges only when `team != null`, so
null gracefully degrades to teamless analytics rather than wrong analytics.

### 4. Three-Pass Architecture Instead of Single Pass

Early versions ran all models in a single forward pass per frame. This caused three problems:
(a) VideoMAE requires a *sequence* of 48 frames whereas YOLOv8 is per-frame — they can't share
the same frame loop; (b) the player tracker needs to reset between play segments, which only
becomes possible after game segments are known; (c) post-processing decisions (NMS, penalties,
regulation) depend on the full set of raw detections, not individual frames. Separating into
three passes with a DB write between each also enables partial result recovery if the worker
crashes mid-processing.

### 5. SQLite + JSON Columns Instead of Normalized Tables

Frame-level detection data (potentially millions of rows per video) and segment lists are stored
as JSON blobs in `VideoAnalytics` rather than in normalized join tables. The rationale: this data
is always read and written as a complete unit — there is no query that reads a single detection
row in isolation — so the overhead of normalization (joins, indices, row-level locking) buys
nothing. SQLite's JSON functions allow field-level access when needed. The trade-off is that
you cannot efficiently query across videos (e.g., "all spikes above 0.8 confidence across all
videos"), which is acceptable for a single-match analytics tool.

### 6. RQ (Redis Queue) Instead of Celery

RQ was chosen over Celery for simplicity: no broker configuration, no serialization format
decisions, trivial task definition (just a Python function), and good enough for a single-worker
setup. The downside is that RQ lacks Celery's retry policies and chord/chain primitives. If the
system ever needs multi-stage pipeline orchestration with retries and fanout, migrating to Celery
would be the right move. For now, the three-pass pipeline is sequential and fits a single RQ task.

### 7. Adaptive Threshold Regulation Instead of Fixed Thresholds

A fixed confidence threshold of 0.25 (YOLO default) generates wildly different detection rates
across videos — 3 spikes per match on crisp professional footage, 47 on amateur footage where
player movements constantly trigger false positives. The regulation loop (rate caps + ratio
checks, max 3 iterations) auto-calibrates thresholds per-video so that outputs are physically
plausible regardless of source. The cost is that two videos cannot be strictly compared at the
raw detection level — the thresholds differ. The `raw_detections_json` column preserves
pre-regulation detections for distribution analysis when this matters.

### 8. Norfair Tracker Resets Between Segments

Player track IDs are only stable within a single play or service segment. When a no-play segment
intervenes (timeout, substitution), the tracker resets so that the same player can re-enter
the frame with a clean track ID. This means you cannot follow a player across the full match
using track IDs — only within each rally. The alternative (global tracking across no-play gaps)
was attempted but led to frequent ID switches due to camera pans during timeouts. Per-segment
reset sacrifices cross-rally continuity for within-rally ID stability.

### 9. `Base.metadata.create_all()` Removed

The app no longer auto-creates tables on startup. This is intentional: it forces explicit
migration management and prevents production deployments from silently running on a stale schema.
A fresh installation must run `python -m alembic upgrade head` before the first `uvicorn` start.
If the app starts against a DB without the expected tables, SQLAlchemy will raise immediately
rather than silently ignoring missing columns.

### 10. Cross-Domain Generalization Gap

The action detector was trained and validated on footage from a specific YouTube channel
(Volleyball Watchdog) with consistent camera angles, court colors, and player heights. On footage
from different leagues, camera positions, or outdoor courts, spike/block precision drops
significantly — these actions require recognizing specific body postures that look different
from non-standard angles. Serve and ball detection generalize better because the ball's appearance
and trajectory are more camera-angle-invariant. See `REPORT.md §4` for quantitative evaluation.
The feedback loop (`DetectionFeedback` + `export_feedback.py`) provides a path to collect
corrections on new footage for incremental fine-tuning.
