# Volleyball Analytics

## Current Direction (read these before proposing work)
- `docs/design/logic-state.md` — the logic-state design (rules-as-inference layer); sequence C→A→B
- `docs/design/team-attribution.md` — agreed team-attribution strategy (ball-possession spine, serve-anchored HMM); **design only, not implemented** — the jersey/spatial mechanism below is what currently runs
- `docs/research/coaching-insights.md` + `docs/research/spike-serving-side-outcomes.md` — evidence base
- `docs/research/scoreboard-ocr-ground-truth.md` — **item C DELIVERED (2026-07-26)**; next is the possession decoder (`src/vb_backend/logic/possession.py`)
- Dissertation-era docs were archived to `_legacy/` (gitignored) — don't read them for current state

## Ground Truth (evaluation/scoreboard/)
- **314 rallies** of scoreboard-derived GT across videos 96 & 97 (winners, set boundaries, serving side, rotation zones)
- ⚠️ The often-quoted **389 rallies is the *detected* count, not the true one** — the pipeline over-segments rallies by 19% (v96) / 30% (v97). Coverage computed per-detected-rally uses an inflated denominator
- The burned-in overlay carries a **serving-side marker** (underscore under one score); verified = "side that just scored" on 309/309 score-increment transitions
- The board never displays the 25th point (jumps `24-17` → `0-0`), so set-point rallies are recovered from the set counter and tagged `derivation="set_point"`
- Serving-side→winner chain measured at **93.4% accuracy / 81.8% coverage** — see `docs/research/scoreboard-ocr-ground-truth.md`
- ⚠️ `evaluation/video5_gt.csv` is NOT ground truth — system-seeded worksheet, no verdicts. Never evaluate against it

## Architecture
- **Backend**: FastAPI app in `src/vb_backend/` with SQLAlchemy ORM (SQLite)
- **Frontend**: React + TypeScript in `frontend/`, Vite dev server; API client in `frontend/src/services/api.ts`
- **ML Pipeline**: `src/ml_manager/` — YOLO action detection + VideoMAE game state classification
- **Worker**: `src/vb_backend/workers/video_processor.py` — three-pass video processing
- **Jersey Color**: `src/vb_backend/workers/jersey_color.py` — HSV K-means jersey color extraction for team clustering
- **Team Attribution**: `src/vb_backend/workers/team_attribution.py` — maps jersey clusters to team display names

## Key Data Flow
Video upload → FastAPI `/api/upload/` → Redis queue → `video_processor.py` → DB (VideoAnalytics)
Frontend polls `/api/jobs/{id}` for status, then reads `/api/analytics/{id}/stats`, `/timeline`, `/game-segments`
Post-processing (automatic after Pass 2 + 3): cross-validation, rally grouping, inference rules, team attribution

## ML Models
- **Action Detector**: YOLOv8 trained on 6 classes: `ball, block, receive, set, spike, serve`
  - NO "dig" class — model was never trained on it
- **Game State Classifier**: VideoMAE — classifies segments as `play`, `no-play`, `service`
- **Player Detector**: YOLO11n-pose — 17 COCO keypoints + bbox per player (Pass 3)
- **Tracker**: Norfair — multi-object tracking; resets between segments (not across full video)
- Weights stored in `weights/`

## Frontend Layout
- **Results dashboard**: `pages/ReportPage.tsx` — scrollable analytics panel (left), sticky video player (right)
- **Components** (`frontend/src/components/`):
  - `VideoPlayer.tsx` — HTML5 `<video>` with `seekTo(seconds)` via forwardRef
  - `ActionStatsTable.tsx` — action count summary table
  - `ActionTimeline.tsx` — game state band, action markers, event list, cross-validation warnings, segment correction
  - `CourtConfig.tsx` — team name configuration, net line, side switches
  - `DetectionAnalytics.tsx` — detection distribution histogram + adaptive threshold regulation report
  - `VideoUploader.tsx` — file upload with progress + cancellation
  - `ProcessingStatus.tsx` — job progress polling
  - `CoachReportPDF.tsx` — PDF export of full analytics report
- **Pages** (`frontend/src/pages/`):
  - `ReportPage.tsx` — full analytics results page
  - `HistoryPage.tsx` — past videos list
- **State**: TanStack Query (`QueryClientProvider` in `main.tsx`; `staleTime=5min`, `gcTime=15min`)
- Clicking timeline events/segments seeks the video player to that timestamp

## API Endpoints (backend ↔ frontend contract)
All analytics endpoints are prefixed `/api/analytics/{id}/`.

| Endpoint | Method | Description |
|---|---|---|
| `/api/videos/` | CRUD | Video records |
| `/api/upload/` | POST | Video upload + job creation |
| `/api/jobs/{id}` | GET | Job status polling (`VideoJobStatusSchema`) |
| `/api/analytics/{id}/stats` | GET | Action counts (`ActionStatsSchema`) |
| `/api/analytics/{id}/timeline` | GET | Deduplicated action events (includes `team` field) |
| `/api/analytics/{id}/game-segments` | GET/POST | List or add game state segments |
| `/api/analytics/{id}/game-segments/{index}` | PUT | Correct segment game state (auto re-runs cross-validation) |
| `/api/analytics/{id}/video-url` | GET | Video file URL for frontend player |
| `/api/analytics/{id}/cross-validation` | GET | Service cross-validation flags + summary |
| `/api/analytics/{id}/cross-validation/{flag}` | PUT | Override a cross-validation flag |
| `/api/analytics/{id}/court-config` | GET/PUT | Court configuration (PUT re-runs team attribution) |
| `/api/analytics/{id}/rallies` | GET | Rally grouping data (service-to-service) |
| `/api/analytics/{id}/detection-distribution` | GET | Detection distribution histogram + regulation report |
| `/api/analytics/{id}/inference-warnings` | GET | Post-processing inference rule warnings + inferred events |
| `/api/analytics/{id}/feedback` | GET/POST | List or submit detection feedback |
| `/api/analytics/{id}/feedback/{fid}` | DELETE | Remove feedback entry |
| `/api/analytics/{id}/download` | GET | Full JSON export |
| `/api/analytics/{id}` | DELETE | Delete video + analytics |
| `/api/analytics/{id}/summary` | GET | Human-readable summary JSON |

## Static File Serving
- `/snapshots/` → `uploads/snapshots/` — annotated frame images
- `/videos/` → `uploads/videos/` — uploaded video files for frontend player

## Video Processing Constants (video_processor.py)
- `ACTION_DETECTION_STEP = 3` — process every 3rd frame
- `ACTION_COOLDOWN_FRAMES = 15` — ~0.5s dedup window
- `SKIP_CONFIDENCE_THRESHOLD = 0.85` — skip no-play only if very confident
- `BOUNDARY_BUFFER_FRAMES = 60` — ~2s buffer around play/service transitions
- `conf_threshold = 0.25` — YOLO detection confidence minimum
- `SERVICE_CONFIDENCE_BOOST = 0.20` — serve confidence bonus inside VideoMAE service segments

### 4-Layer Post-Processing (Pass 2 output)
1. **Context penalties** — downgrade confidence inside no-play, orphan serves, service context, no-ball-nearby
2. **Temporal NMS per class** — collapse burst detections to highest-confidence peak (serve=150 frames, spike/block=45, receive/set=30)
3. **Burst filter (cooldown)** — hard dedup; serve cooldown overridden to 120 frames
4. **Adaptive threshold regulation** — iteratively raises per-class thresholds if detection rate exceeds physical caps

### Post-Processing Inference Rules (after Pass 3)
- `filter_short_segments()` — merge non-service segments < 3s into longer neighbor
- `insert_speculative_services()` — insert synthetic service before long play (>10s) with no preceding service
- `promote_or_demote_synthetics()` — validate synthetics against cross-validation; create post-hoc services from orphan serves
- `apply_inference_rules()` — infer spikes in set→block gaps with no spike within 90 frames
- Results stored in `inference_warnings_json`; served via `GET /inference-warnings`
- Inferred events are NOT added to `detections_json` or action counts

## Service Cross-Validation (video_processor.py)
- Runs after both ML passes, compares VideoMAE service segments with YOLO serve detections
- Flags: `service_confirmed` (match), `service_no_serve` (suspicious), `serve_no_service` (orphan)
- Re-runs automatically when game segments are manually corrected
- Results stored in `VideoAnalytics.cross_validation_json`

## Team Attribution (team_attribution.py)
- **Primary**: Jersey color K-means — `attribute_teams_by_jersey_color()` maps jersey clusters to team display names
  - If silhouette score < 0.3 → all teams set to null ("unavailable")
- **Spatial fallback**: bbox center vs user-configured net line; `AMBIGUITY_MARGIN = 0.05`
- Handles side switches between sets via user-configured frame boundaries
- Does NOT re-run ML models — re-attributes existing detections only
- Court-config PUT triggers re-attribution

## Database (VideoAnalytics JSON columns)
- `detections_json` — frame-by-frame detections (includes `team` field after attribution)
- `summary_json` — human-readable summary (includes `inference_rules` key with counts)
- `game_segments_json` — game state segments (can be manually corrected, `manually_corrected: true`)
- `cross_validation_json` — service cross-validation flags
- `inference_warnings_json` — post-processing inference warnings + inferred events
- `preprocessing_json` — video preprocessing report (FPS normalization, brightness, court crop)
- `court_config_json` — team names, net position, side switch frame boundaries
- `rallies_json` — service-to-service rally groupings with action sequences
- `raw_detections_json` — raw detections before post-processing (for diagnostics)

## Database Migrations (Alembic)
- Config: `alembic.ini` (project root), migrations in `src/vb_backend/migrations/`
- `env.py` reads DB URL from `Settings` — no hardcoded connection strings
- Uses `render_as_batch=True` for SQLite ALTER TABLE support
- Commands:
  - `python -m alembic revision --autogenerate -m "description"` — generate migration
  - `python -m alembic upgrade head` — apply all pending migrations
  - `python -m alembic current` — show current revision
  - `python -m alembic downgrade -1` — rollback one migration

## Configuration
- All settings in `.env` at project root (gitignored), template in `.env.example`
- `src/vb_backend/core/config.py` — pydantic-settings `Settings` class
- Redis, CORS, DB config all centralized in Settings

## Scripts Layout
- **Data pipeline**: `scripts/data/` — dataset preparation, augmentation, label generation, splitting
  - `prepare_volleyvision_dataset.py`, `prepare_roboflow_dataset.py`, `merge_datasets.py`, `pseudo_label.py`
  - `augment.py`, `generate_play_noplay.py`, `generate_triple_labels.py`, `split_train_test.py`, `yolo_split_train_test.py`, `ml_assisted_annotation.py`
- **Training**: `scripts/training/` — model training and fine-tuning
  - `train_from_scratch.py`, `train_frozen_backbone.py`, `finetune_action_model.py`
- **Utilities**: `scripts/utils/` — diagnostics, demo, feedback export, player tracking
  - `demo.py`, `diagnose_model.py`, `export_feedback.py`, `players-tracking.py`
- **Optimization**: `scripts/optimize/` — inference speed tests, model export
- **Evaluation**: `scripts/evaluation/` — ground truth + accuracy measurement
  - `scoreboard_ocr.py` — OCR the burned-in overlay → score timeline → rally GT (`scan`, `rallies`, `worksheet`)
  - `build_digit_atlas.py` — rebuild/validate the 10 digit templates (`evaluation/scoreboard/atlas.npz`)
  - `measure_serving_side.py` — score the serving-side→winner chain against GT
  - `test_scoreboard_ocr.py` — stdlib `unittest` (no pytest in this project): `cd scripts/evaluation && python -m unittest`
- **Notebooks**: `notebooks/` — Jupyter notebooks; shared helpers in `notebooks/shared/utils.py`

## Commands
- Backend: `python -m uvicorn src.vb_backend.app:app --reload` from project root (bare `uvicorn` is not on PATH — no venv, system Python 3.13)
- Worker: `python run_worker.py`
- Frontend: `cd frontend && npm run dev`
- Migrations: `python -m alembic upgrade head`
- Demo: `python scripts/utils/demo.py`

## Important Notes
- `digs_count` and `player_tracking_json` and `team_stats_json` columns removed via Alembic migrations
- `VolleyballAction` enum in `src/ml_manager/enums.py` must match YOLO model class names exactly
- Timeline endpoint applies same temporal deduplication as video_processor (`COOLDOWN_FRAMES=15`)
- `Base.metadata.create_all()` removed from app.py — Alembic manages schema evolution
- `court-config` PUT re-runs full team attribution (not just saves names)
- Segment correction (`PUT game-segments/{index}`) auto re-runs cross-validation
- Jersey color primary team method; spatial attribution is fallback for amateur footage
