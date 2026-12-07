# Volitix: architecture reference

A technical reference for the backend, worker pipeline and data model. Every constant and behaviour here was checked against the source; file and function names are given so each one can be checked again. For the overview, setup and results, see [README.md](README.md). For the frontend, see [frontend/README.md](frontend/README.md).

Contents: [1 Components](#1-components) · [2 Upload and job lifecycle](#2-upload-and-job-lifecycle) · [3 Worker pipeline](#3-worker-pipeline) · [4 Editing results after processing](#4-editing-results-after-processing) · [5 Models](#5-models-srcml_manager) · [6 Database](#6-database) · [7 Evaluation harness](#7-evaluation-harness) · [8 Design decisions and limitations](#8-design-decisions-and-limitations)

---

## 1. Components

| Component | Code | Notes |
|---|---|---|
| HTTP API | `src/vb_backend/app.py`, `api/endpoints/` | FastAPI. Routes added in this project: `upload.py`, `jobs.py`, `analytics.py`, `chat.py`. The other routers are inherited CRUD. No authentication. |
| Queue | `src/vb_backend/workers/queue_config.py` | Redis + RQ, queue `video_processing`, job timeout 2 h |
| Worker | `run_worker.py` → `workers/video_processor.py::process_video_task` | RQ `SimpleWorker` on Windows (no `fork`), `Worker` elsewhere |
| Models | `src/ml_manager/` (inherited) | `MLManager` singleton, loaded once per worker process |
| Database | `models/models.py`, `db/engine.py`, `migrations/` | SQLAlchemy 2. SQLite by default (`MODE=test`); a PostgreSQL URL is built when `MODE=development` (untested). |
| Config | `core/config.py` | pydantic-settings, reads `.env`. All paths are anchored to `PROJECT_ROOT`. |
| Static files | `app.py` mounts | `/videos` → `uploads/videos/`, `/snapshots` → `uploads/snapshots/` |

## 2. Upload and job lifecycle

`POST /api/upload/` (`upload.py`):

1. Saves the multipart file to `uploads/videos/{unix_time}_{uuid8}{suffix}` (blocking I/O runs in `asyncio.to_thread`).
2. Reads metadata with OpenCV (width, height, fps, frame count, duration).
3. Inserts `Video`, `VideoAnalytics` and `VideoJob(status="pending")` rows. `skill_level` is clamped to 1–5 (default 3).
4. Enqueues `process_video_task(video_id, job_id, skill_level)`. If enqueueing fails, the job is marked `failed` and the request returns **503**.

There is no server-side file-type or size check; only the frontend's dropzone filters by extension. Each upload creates a new video and job.

Job states: `pending → processing → completed | failed`. The worker writes `progress` during the run: Pass 1 covers 0–30%, Pass 2 covers 30–99%, and completion sets 100. Writes are throttled to at least 2 points or 3 s apart to limit SQLite write contention. Any exception escaping the pipeline sets `failed` and `error_message`, then re-raises. RQ retries are not configured.

## 3. Worker pipeline

`process_video_task` runs these stages in order (all in `video_processor.py`):

### Pass 1: game state (VideoMAE)

`classify_game_segments()` feeds 48-frame windows with a 32-frame stride (`SEGMENT_FRAMES`, `CLASSIFICATION_STEP`) to the VideoMAE classifier. Each window is labelled `play`, `no-play` or `service`, and consecutive windows with the same state are merged into segments.

Segment rules then fix errors that the classifier cannot see from pixels:

| Function | What it does |
|---|---|
| `filter_short_segments()` | Merges non-service segments shorter than `SHORT_SEGMENT_THRESHOLD_S = 1.5` s into a neighbour |
| `validate_segment_sequence()` | Four corrections. A: service → short no-play (≤ 3 s) → play becomes play. B: a play flicker (≤ 0.5 s) between no-plays becomes no-play. C: two services ≤ 2 s apart are merged. D: a trailing service with no play after it is demoted. |
| `insert_speculative_services()` | Inserts a 2 s synthetic service (confidence 0.4) before any play segment longer than 10 s that has no service within the previous 5 s |
| `compute_processable_ranges()` | Skips no-play segments with confidence > `SKIP_CONFIDENCE_THRESHOLD = 0.85` and keeps a 60-frame buffer (`BOUNDARY_BUFFER_FRAMES`) around state changes. If everything would be skipped, it processes the whole video. |

### Pass 2: actions and ball (YOLO)

For every 3rd frame (`ACTION_DETECTION_STEP = 3`) inside the processable ranges:

- **Action detector** (`MLManager.detect_actions`). Classes: `ball, block, receive, set, spike, serve`; there is no `dig` class. The confidence threshold depends on the upload's skill level: `{1: 0.18, 2: 0.20, 3: 0.25, 4: 0.28, 5: 0.32}` (`SKILL_LEVEL_CONF_THRESHOLD`). Inside a service segment, serve detections get +0.20 confidence (`SERVICE_CONFIDENCE_BOOST`).
- **Ball detector** (`MLManager.detect_ball`, a YOLO segmentation model, confidence 0.15). Ball positions feed the ball-proximity gate below.
- **Snapshots:** when an action of at least 0.35 confidence passes its cooldown (15 frames, 120 for serve), an annotated frame is saved to `uploads/snapshots/{video_id}/frame_{n}.jpg` (JPEG quality 85).

### Cross-validation and post-processing

`cross_validate_service()` compares VideoMAE service segments with YOLO serve detections and writes one flag per case:

| Flag | Meaning |
|---|---|
| `service_confirmed` | A service segment contains a YOLO serve |
| `service_no_serve` | A service segment has no YOLO serve |
| `serve_no_service` | A YOLO serve lies outside every service segment |

A copy of the detections is then saved as `raw_detections_json`. `post_process_detections()` applies four layers:

| Layer | Rule |
|---|---|
| 1. Context penalties | Confidence × 0.4 inside no-play; × 0.35 for serves outside any service segment; × 0.45 for spike/block inside a service segment |
| 2. Temporal NMS per class | Keeps only the peak detection within a window of serve 120, spike 30, block 45, receive 30, set 30 frames (`NMS_WINDOW_FRAMES`) |
| 3. Per-frame burst filter | If one frame has more than 3 action classes, keeps the top 3 by confidence |
| 4. Ball-proximity gate | Confidence × 0.5 for spike/block/receive/set when a ball is visible within ±3 sampled frames but more than 500 px away. Skipped when no ball is seen at all. Penalties never push a detection below 0.22. |

`apply_adaptive_thresholds()` then checks per-class **rate caps (actions per minute of play)** and cross-class **ratio checks**. When a class is over-detected, its threshold is raised from 0.50 in 0.05 steps (at most 3 steps, at most 0.75; spike is limited to 1 step) and its count is recomputed. Detections are kept; only the counts change. The report is stored in `summary_json["adaptive_threshold_report"]`.

| Rate caps per play-minute (hard) | Ratio checks (min–max) |
|---|---|
| spike 12, block 8, receive 18, set 12, serve 10 | spike/serve 0.3–3.0, receive/serve 0.5–6.0, set/spike 0.5–3.0 |

### Serves, rallies and inference

1. **Serves:** YOLO serve detections are dropped, and one serve (`source: "videomae_segment"`) is added at the start of each VideoMAE service segment. `serves_count` therefore equals the number of service segments.
2. **Rallies:** `group_rallies()` treats each rally as running from one service segment's start to the next one's. Each rally stores its action sequence (with the same 0.35-confidence and cooldown de-duplication), duration and a `winner` field. The winner is filled only when detections carry a `team`, and the worker never sets one, so it is currently always `null`.
3. **Inference rules:** `apply_inference_rules()` infers likely missed actions in each rally. R1: serve with no receive within 3 s → receive. R2: set → block with no spike in between → spike. R3: set + spike with a low-confidence block nearby → block. R4: spike, play continues, no receive → receive. R5: receive → spike more than 2 s apart with no set → set. Only real detections are used as anchors, and every inferred timestamp is checked against play segments. Inferred events are stored in `inference_warnings_json` together with the segment-correction warnings. They are **not** added to `detections_json` or to the counts.
4. `generate_summary()` builds the summary, and all results are written to the `VideoAnalytics` row.

`promote_or_demote_synthetics()` (Rule 2B) is defined but not called. `compute_court_coordinates()` is defined but not called, and the court model is not loaded.

## 4. Editing results after processing

These endpoints change stored results without re-running any model (`analytics.py`):

| Endpoint | Effect |
|---|---|
| `PUT /game-segments/{segment_index}` | Sets the new state and `manually_corrected: true`, re-anchors serves to service segments, then re-runs `cross_validate_service()` and `group_rallies()` |
| `POST /game-segments` | Appends a manual segment (`source: "manual_add"`). Nothing is recomputed. |
| `PUT /cross-validation/{flag_index}` | Stores `user_override` on the flag |
| `PUT /court-config` | Saves team names and court settings, then calls `attribute_teams_by_jersey_color(detections, None, …)`. With no clustering input that function reports `unavailable` and sets `team = null` (see §8). |
| `POST /feedback`, `DELETE /feedback/{feedback_id}` | Stores or removes a `DetectionFeedback` row (confirm / reject / relabel). `scripts/utils/export_feedback.py` exports these rows as a YOLO dataset. |
| `DELETE /api/analytics/{id}` | Removes the video file and snapshot folder, then deletes the `Video` row. The child tables declare `ON DELETE CASCADE`, but SQLite only enforces it with `PRAGMA foreign_keys=ON`, which the engine does not set, so the job, analytics and feedback rows are left behind (§6). |

`GET /timeline` de-duplicates events with the worker's own constants (`ACTION_COUNT_MIN_CONFIDENCE`, `ACTION_COOLDOWN_FRAMES`, `CLASS_COOLDOWN_OVERRIDES`). `GET /stats` derives the serve count from the service segments.

## 5. Models (`src/ml_manager/`)

`src/ml_manager/` is inherited from [masouduut94/volleyball-ml-models](https://github.com/masouduut94/volleyball-ml-models) (MIT). The worker calls only `classify_game_state`, `detect_actions` and `detect_ball`. At start-up `MLManager` also loads the YOLO11n-pose player model and a tracker, but the worker never uses them. The court model is not loaded. The device is CUDA when available, otherwise CPU.

Default weight paths (`settings/weights_config.py`, relative to the repo root, overridable with `ML_*` env vars):

| Model | Path | Env override |
|---|---|---|
| VideoMAE game state | `weights/game_state/` | `ML_GAME_STATUS` |
| YOLO actions | `weights/action/weights/best_v2.pt` | `ML_ACTION_DETECTION` |
| YOLO ball (segmentation) | `weights/ball/weights/best.pt` | `ML_BALL_DETECTION` |
| YOLO11n-pose (loaded, unused) | `weights/player/yolo11n-pose.pt` | `ML_PLAYER_DETECTION` |

Weights are not committed. `ML_AUTO_DOWNLOAD=1` enables the inherited Google Drive downloader, but its file returned 404 as of 2026-12-07. If a model fails to load, the worker logs the error and carries on, so the job still ends as `completed` with empty results. `transformers` is pinned to `<5` because v5 changes how the VideoMAE checkpoint's attention biases load (`pyproject.toml`).

## 6. Database

Tables used by the pipeline (`models/models.py`). Table names come from `__tablename__`:

| Table | Key columns |
|---|---|
| `video` | `path` (stored relative to the repo root), `filename`, `file_size`, `duration`, `fps`, `width`, `height`, `skill_level` |
| `videojob` | `video_id` → `video.id` ON DELETE CASCADE, `status`, `progress`, `error_message`, `started_at`, `completed_at` |
| `videoanalytics` | `video_id` (unique, cascade), frame counts, `spikes_count` … `serves_count`, and JSON columns `detections_json`, `raw_detections_json`, `summary_json`, `game_segments_json`, `cross_validation_json`, `inference_warnings_json`, `preprocessing_json`, `court_config_json`, `rallies_json` |
| `detectionfeedback` | `video_id` (cascade), `frame`, `original_action`, `feedback_type`, `corrected_action`, `confidence` |

The inherited tables `team`, `nation`, `player`, `series`, `camera`, `match` and `rally` back the CRUD routers; the pipeline does not use them. There are no secondary indexes. Foreign-key enforcement is off on SQLite (`PRAGMA foreign_keys` is 0 because `db/engine.py` does not enable it), so the declared cascades do not run there.

**Migrations.** There is one Alembic revision, `0001_volitix_initial`. It creates the 11 tables the ORM maps, with the same names, columns, types, nullability and foreign keys, so `alembic upgrade head` on an empty database gives the schema the API uses. CI checks this on every push: it migrates an empty SQLite database and runs `alembic check`, which fails if the migrated schema differs from the models. The revision is idempotent. It creates only the tables that are missing, and it adds the upload-metadata columns to a pre-existing upstream `video` table, giving existing rows `skill_level = 3`. `downgrade()` drops every table. In offline mode (`alembic upgrade head --sql`) it emits the full schema as SQL. `migrations/env.py` reads the DB URL from `Settings` and uses `render_as_batch` for SQLite. `app.py` does not call `create_all()`.

> **History.** Until 2026-12-07 this revision created `video_job`, `video_analytics` and `detection_feedback` with `created_at`/`updated_at` columns and no `video` table, a schema the ORM (`videojob`, … with `created`/`updated`) could not use. It was rewritten in place under the same revision id, so a database already stamped at `0001_volitix_initial` is not migrated again. A database that the old revision built from empty has no `video` table and never worked: delete it and run `alembic upgrade head`.

## 7. Evaluation harness

`scripts/evaluation/` builds ground truth from the burned-in scoreboard of two broadcast matches and scores the pipeline against it. The full write-up is in [docs/research/scoreboard-ocr-ground-truth.md](docs/research/scoreboard-ocr-ground-truth.md).

| Script | Role |
|---|---|
| `scoreboard_ocr.py` | `scan` reads the overlay every 0.5 s (OpenCV template matching with 3× upsampling). Reads are confirmed only after 2 consecutive agreeing samples; short runs are dropped, never merged. Each score change becomes one rally. `rederive` rebuilds the rallies from the stored reads; `worksheet` emits a human spot-check sheet. |
| `build_digit_atlas.py` | Rebuilds the 10-digit template atlas and refuses to write it unless the result passes range checks |
| `measure_serving_side.py` | Scores the serving-side → winner method and rally over-segmentation against the ground truth. Reads detected rallies from the local DB. |
| `test_scoreboard_ocr.py` | 22 `unittest` tests. The 3 that need the match videos skip without them. |

Ground truth is kept in files under `evaluation/scoreboard/`, not in a database table, so reprocessing a video cannot overwrite it.

## 8. Design decisions and limitations

- **JSON columns instead of normalised detection tables.** Results are always read and written per video as a whole, so they live as JSON on one `videoanalytics` row. The cost is that you cannot query across videos (for example, all spikes above 0.8 confidence).
- **RQ instead of Celery.** The pipeline is one sequential function, which fits a single RQ job. RQ retries and job chaining are not used.
- **Adaptive thresholds.** Raw detection rates vary widely between videos. Regulating counts against physical rate caps keeps them plausible, but two videos' raw counts are then not directly comparable. `raw_detections_json` keeps the pre-filter detections.
- **Serves come from VideoMAE, not YOLO.** Serve events are anchored to service segments, which is why correcting a segment re-anchors serves.
- **Team attribution is not implemented.** `team_attribution.py` expects jersey-colour clusters that nothing in the current pipeline produces, so `team` is `null` and rally winners are empty. Its module docstring still describes a former "Pass 3". The planned replacement is a ball-possession decoder ([docs/design/team-attribution.md](docs/design/team-attribution.md)); a serving-side → winner method has been measured offline (§7).
- **Rally over-segmentation.** Against the OCR ground truth, the pipeline detects 19% (video 96) and 30% (video 97) more rallies than actually occurred. The defect is measured but not yet fixed.
- **Failure handling.** Missing models do not fail the job (§5); RQ retries are not configured; the worker logs with `print()`.
