# Volleyball Analytics

## Current Direction (read these before proposing work)
- `docs/design/logic-state.md` — the logic-state design (rules-as-inference layer); sequence C→A→B
- `docs/design/team-attribution.md` — agreed team-attribution strategy (ball-possession spine, serve-anchored HMM); **design only, not implemented**. Today nothing attributes teams: the worker leaves `team = null` on every detection (see Team Attribution below)
- `docs/research/coaching-insights.md` + `docs/research/spike-serving-side-outcomes.md` — evidence base
- `docs/research/scoreboard-ocr-ground-truth.md` — **item C DELIVERED (2026-07-26)**; next is the possession decoder (`src/vb_backend/logic/possession.py`)
- Dissertation-era docs were archived to `_legacy/` (gitignored) — don't read them for current state

## Ground Truth (evaluation/scoreboard/)
- **314 rallies** of scoreboard-derived GT across videos 96 & 97 (winners, set boundaries, serving side, rotation zones)
- ⚠️ The often-quoted **389 rallies is the *detected* count, not the true one** — the pipeline over-segments rallies by 19% (v96) / 30% (v97). Coverage computed per-detected-rally uses an inflated denominator
- The burned-in overlay carries a **serving-side marker** (underscore under one score); verified = "side that just scored" on 309/309 score-increment transitions
- The board never displays the 25th point (jumps `24-17` → `0-0`), so set-point rallies are recovered from the set counter and tagged `derivation="set_point"`
- Serving-side→winner chain measured at **93.4% accuracy / 81.8% coverage** — offline, by `measure_serving_side.py`; not wired into the worker. See `docs/research/scoreboard-ocr-ground-truth.md`
- ⚠️ `evaluation/video5_gt.csv` is NOT ground truth — system-seeded worksheet, no verdicts. Never evaluate against it

## Architecture
- **Backend**: FastAPI app in `src/vb_backend/` with SQLAlchemy ORM (SQLite; a PostgreSQL URL is built when `MODE=development`, untested)
- **Frontend**: React 19 + TypeScript in `frontend/`, Vite dev server; API client in `frontend/src/services/api.ts`
- **ML Pipeline**: `src/ml_manager/` (inherited) — the worker uses VideoMAE game state, YOLO action detection and YOLO ball detection only
- **Worker**: `src/vb_backend/workers/video_processor.py` — two passes (VideoMAE, then YOLO actions + ball) followed by post-processing
- **Team Attribution**: `src/vb_backend/workers/team_attribution.py` — consumer code for jersey clusters that nothing produces any more (see below)
- Reference doc: `ARCHITECTURE.md` (verified against the code 2026-12-07)

## Key Data Flow
Video upload → FastAPI `/api/upload/` → Redis queue → `video_processor.py` → DB (VideoAnalytics)
Frontend polls `/api/jobs/{id}` for status, then reads `/api/analytics/{id}/stats`, `/timeline`, `/game-segments`
Post-processing (automatic after Pass 2): cross-validation, post-processing layers, adaptive thresholds, serve anchoring, rally grouping, inference rules. No team attribution runs.

## ML Models
- **Action Detector**: YOLOv8n (`weights/action/weights/best_v2.pt`) with 6 classes: `ball, block, receive, set, spike, serve`
  - NO "dig" class — model was never trained on it
- **Ball Detector**: YOLOv8n-seg (`weights/ball/weights/best.pt`), 1 class `ball`; feeds the ball-proximity gate
- **Game State Classifier**: VideoMAE — classifies segments as `play`, `no-play`, `service`
- **Not used by the worker**: YOLO11n-pose player model (loaded by `MLManager` at start-up, never called), Norfair tracker, court segmentation (not loaded)
- Weights stored in `weights/` (gitignored). Paths overridable via `ML_*` env vars. The inherited `ML_AUTO_DOWNLOAD` Google Drive file returns 404
- Missing weights do NOT fail a job: model errors are logged and the job still ends `completed` with empty results

## Frontend Layout
- **Routes** (`main.tsx`): `/` → `App.tsx` (landing, upload, processing, results), `/report/:videoId` → `ReportPage.tsx`, `/history` → `HistoryPage.tsx`
- **Results dashboard**: `pages/ReportPage.tsx` — scrollable analytics panel (left), sticky video player (right)
- **Components** (`frontend/src/components/`):
  - `VideoPlayer.tsx` — HTML5 `<video>` with `seekTo(seconds)` via forwardRef
  - `ActionStatsTable.tsx` — action count summary table, PDF export, JSON download
  - `ActionTimeline.tsx` — game state band, action markers, event list, cross-validation warnings, segment correction / add
  - `RallyEventTable.tsx` — per-rally actions + detection feedback (confirm / reject / relabel)
  - `VoliChat.tsx` — AI-coach chat (general + match-aware)
  - `VideoUploader.tsx` — file upload with progress + cancellation
  - `ProcessingStatus.tsx` — job progress polling
  - `CoachReportPDF.tsx` — PDF export of full analytics report
  - No UI exists for court-config or detection-distribution (API routes only)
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
| `/api/jobs/video/{video_id}` | GET | Latest job for a video |
| `/api/analytics/{id}/stats` | GET | Action counts (`ActionStatsSchema`) |
| `/api/analytics/{id}/timeline` | GET | Deduplicated action events (includes `team` field, currently always null) |
| `/api/analytics/{id}/game-segments` | GET/POST | List game state segments; POST appends a manual segment (no recompute) |
| `/api/analytics/{id}/game-segments/{index}` | PUT | Correct segment game state (re-anchors serves, re-runs cross-validation + rally grouping) |
| `/api/analytics/{id}/video-url` | GET | Video file URL for frontend player |
| `/api/analytics/{id}/cross-validation` | GET | Service cross-validation flags + summary |
| `/api/analytics/{id}/cross-validation/{flag}` | PUT | Override a cross-validation flag |
| `/api/analytics/{id}/court-config` | GET/PUT | Court configuration (PUT saves names, then the attributor clears `team` to null) |
| `/api/analytics/{id}/rallies` | GET | Rally grouping data (service-to-service) |
| `/api/analytics/{id}/detection-distribution` | GET | Detection distribution histogram + regulation report |
| `/api/analytics/{id}/inference-warnings` | GET | Post-processing inference rule warnings + inferred events |
| `/api/analytics/{id}/feedback` | GET/POST | List or submit detection feedback |
| `/api/analytics/{id}/feedback/{fid}` | DELETE | Remove feedback entry |
| `/api/analytics/{id}/download` | GET | Full JSON export |
| `/api/analytics/{id}` | DELETE | Delete video row + files (SQLite FKs not enabled → child rows are orphaned) |
| `/api/analytics/{id}/summary` | GET | Human-readable summary JSON |
| `/api/chat` | POST | General AI-coach chat (Groq; needs `GROQ_API_KEY`) |
| `/api/analytics/{id}/chat/opening` | GET | Match-aware opening message |
| `/api/analytics/{id}/chat` | POST | Match-aware chat |

## Static File Serving
- `/snapshots/` → `uploads/snapshots/` — annotated frame images
- `/videos/` → `uploads/videos/` — uploaded video files for frontend player

## Video Processing Constants (video_processor.py)
- `ACTION_DETECTION_STEP = 3` — process every 3rd frame
- `ACTION_COOLDOWN_FRAMES = 15` — ~0.5s dedup window
- `SKIP_CONFIDENCE_THRESHOLD = 0.85` — skip no-play only if very confident
- `BOUNDARY_BUFFER_FRAMES = 60` — ~2s buffer around play/service transitions
- `SKILL_LEVEL_CONF_THRESHOLD = {1: 0.18, 2: 0.20, 3: 0.25, 4: 0.28, 5: 0.32}` — YOLO action confidence by upload skill level
- `CLASS_COOLDOWN_OVERRIDES = {"serve": 120}`, `ACTION_COUNT_MIN_CONFIDENCE = 0.35`
- `SERVICE_CONFIDENCE_BOOST = 0.20` — serve confidence bonus inside VideoMAE service segments

### Segment rules (after Pass 1, before Pass 2)
- `filter_short_segments()` — merge non-service segments < 1.5 s (`SHORT_SEGMENT_THRESHOLD_S`) into a neighbour
- `validate_segment_sequence()` — four game-logic corrections (service→short no-play→play, play flicker, consecutive services, orphan terminal service)
- `insert_speculative_services()` — insert a 2 s synthetic service before play > 10 s with no service in the previous 5 s

### Post-processing (`post_process_detections()`, after Pass 2 + cross-validation)
1. **Context penalties** — × 0.4 in no-play, × 0.35 orphan serves, × 0.45 spike/block inside service
2. **Temporal NMS per class** — keep the peak per window (`NMS_WINDOW_FRAMES`: serve=120, spike=30, block=45, receive/set=30)
3. **Per-frame burst filter** — > 3 action classes in one frame → keep the top 3
4. **Ball-proximity gate** — × 0.5 when a ball is visible nearby but > 500 px away; penalised detections floored at 0.22

Then `apply_adaptive_thresholds()` raises per-class thresholds (0.50 → max 0.75) when rate caps (per play-minute) or ratio checks are exceeded. It changes counts only.
Then YOLO serves are replaced by one serve per VideoMAE service segment, then `group_rallies()`.

### Inference rules (`apply_inference_rules()`, after rally grouping)
- R1 serve→no receive (3 s), R2 set→block with no spike, R3 low-conf block near set+spike, R4 spike→no receive, R5 receive→spike with no set
- Results stored in `inference_warnings_json` (with the segment-correction warnings); served via `GET /inference-warnings`
- Inferred events are NOT added to `detections_json` or action counts
- `promote_or_demote_synthetics()` and `compute_court_coordinates()` are defined but never called

## Service Cross-Validation (video_processor.py)
- Runs after Pass 2 on the raw detections, compares VideoMAE service segments with YOLO serve detections
- Flags: `service_confirmed` (match), `service_no_serve` (suspicious), `serve_no_service` (orphan)
- Re-runs automatically when game segments are manually corrected
- Results stored in `VideoAnalytics.cross_validation_json`

## Team Attribution (team_attribution.py)
- **Not functional today.** The worker never calls it, and no jersey-colour clustering exists anywhere in the repo (`jersey_color.py` never existed in git history)
- `attribute_teams_by_jersey_color(detections, player_tracking_json, …)` expects clustering results; its only caller (court-config PUT) passes `None`, so it reports `method="unavailable"` and sets every `team` to null
- `attribute_teams()` (spatial, net-line based) is marked DEPRECATED and has no callers
- The module docstring still describes a removed "Pass 3"; trust the code, not the docstring
- Replacement design: `docs/design/team-attribution.md` (not implemented)

## Database (VideoAnalytics JSON columns)
- Table names (ORM): `video`, `videojob`, `videoanalytics`, `detectionfeedback`
- `detections_json` — frame-by-frame detections (`team` field is always null today)
- `summary_json` — human-readable summary (includes `inference_rules` key with counts)
- `game_segments_json` — game state segments (can be manually corrected, `manually_corrected: true`)
- `cross_validation_json` — service cross-validation flags
- `inference_warnings_json` — post-processing inference warnings + inferred events
- `preprocessing_json` — preprocessing report; preprocessing is disabled, so it always records `preprocessed: false`
- `court_config_json` — team names, net position, side switch frame boundaries
- `rallies_json` — service-to-service rally groupings with action sequences
- `raw_detections_json` — raw detections before post-processing (for diagnostics)

## Database Migrations (Alembic)
- Config: `alembic.ini` (project root), migrations in `src/vb_backend/migrations/`
- `env.py` reads DB URL from `Settings` — no hardcoded connection strings
- Uses `render_as_batch=True` for SQLite ALTER TABLE support
- One revision: `0001_volitix_initial` — creates all 11 ORM tables exactly as `models.py` declares them; idempotent (creates only missing tables, adds upload columns to an upstream `video` table); works offline (`--sql`)
- CI (`migrations` job) runs `upgrade head` on an empty SQLite DB, then `alembic check`: **any model change without a matching new revision fails CI**
- `0001` was rewritten in place on 2026-12-07 (it used to create `video_job` / `video_analytics` / `detection_feedback` with `created_at`/`updated_at` and no `video`). Same revision id, so the local dev DB (stamped `0001`) was not re-run
- The local dev DB predates some model changes: `alembic check` against it reports 10 columns nullable that the ORM declares NOT NULL, and `video.filename` VARCHAR(255) vs 500. Harmless to the app, but `revision --autogenerate` against the dev DB will include them — review generated revisions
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
- **Training**: `scripts/training/` — model training and fine-tuning
  - `train_from_scratch.py`, `train_frozen_backbone.py`, `finetune_action_model.py`
- **Utilities**: `scripts/utils/` — diagnostics, demo, feedback export, model comparison
  - `demo.py`, `diagnose_model.py`, `evaluate_model.py`, `benchmark_models.py`, `compare_models.py`, `compare_on_videos.py`, `export_feedback.py`, `players-tracking.py`
- There is no `scripts/data/` folder (dataset-preparation scripts are not in the repo)
- **Optimization**: `scripts/optimize/` — inference speed tests, model export
- **Evaluation**: `scripts/evaluation/` — ground truth + accuracy measurement
  - `scoreboard_ocr.py` — OCR the burned-in overlay → score timeline → rally GT (`scan`, `rederive`, `rallies`, `worksheet`)
  - `build_digit_atlas.py` — rebuild/validate the 10 digit templates (`evaluation/scoreboard/atlas.npz`)
  - `measure_serving_side.py` — score the serving-side→winner chain against GT
  - `test_scoreboard_ocr.py` — 22 stdlib `unittest` tests (no pytest in this project): `cd scripts/evaluation && python -m unittest`. The 3 `TestRealFrames` tests skip without the local DB + videos (as in CI)
- **Inherited tests**: `src/vb_backend/tests/` (34 upstream CRUD tests) — not maintained, not in CI; `tearDown` runs `drop_all` on the configured DB. NEVER run them against the dev DB
- **CI**: `.github/workflows/ci.yml` — ruff (E9,F63,F7,F82), the OCR unit tests, the migration check (`upgrade head` + `alembic check` + downgrade/upgrade round trip on empty SQLite), frontend `npm ci && npm run build` (Node 24)
- **Notebooks**: `notebooks/` — Jupyter notebooks; shared helpers in `notebooks/shared/utils.py`

## Commands
- Backend: `python -m uvicorn src.vb_backend.app:app --reload` from project root
- Python env: the gitignored `.venv/` in the project root (Python 3.13); it is the active interpreter in this workspace's shells (`VIRTUAL_ENV` is set), so `python`, `alembic` and `uvicorn` all resolve to it
- Worker: `python run_worker.py`
- Frontend: `cd frontend && npm run dev`
- Migrations: `python -m alembic upgrade head` (empty or existing DB)
- Demo: `python scripts/utils/demo.py`
- Fresh Python env: `pip install --no-deps -r requirements.lock.txt` — a normal resolve (and `pip install -e .`) fails because `norfair==2.3.0` declares `numpy<2` while the lock pins numpy 2.4.4

## Important Notes
- `digs_count`, `player_tracking_json` and `team_stats_json` are not in the current models
- `VolleyballAction` enum in `src/ml_manager/enums.py` does NOT match the model class names (`reception`/`service`/`setter` vs `receive`/`serve`/`set`) and is unused by the pipeline — the worker uses `det.class_name` strings
- Timeline endpoint applies same temporal deduplication as video_processor (`ACTION_COOLDOWN_FRAMES=15`, serve 120, min confidence 0.35)
- `Base.metadata.create_all()` removed from app.py — Alembic manages schema evolution
- `court-config` PUT saves names, then the attributor sets every `team` to null (no clustering input)
- Segment correction (`PUT game-segments/{index}`) re-anchors serves and re-runs cross-validation + rally grouping
- SQLite foreign keys are not enabled (`PRAGMA foreign_keys=0`), so declared ON DELETE CASCADE does not run
- Licence: root `LICENSE` is GPL-2.0 (inherited from upstream volleyball_analytics); `src/ml_manager/` is MIT
