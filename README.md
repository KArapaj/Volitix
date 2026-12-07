# Volitix: volleyball match analytics from a single video

Volitix turns an uploaded volleyball match video into a structured report, with no manual tagging. A **FastAPI** service stores the upload and queues a job on **Redis/RQ**. A **background worker** then runs a staged pipeline: VideoMAE game-state classification, YOLO action and ball detection, rule-based post-processing and rally grouping. Results are written to **SQLite** through SQLAlchemy and Alembic. A **React + TypeScript** dashboard polls the job, then shows action counts, a timeline that seeks the video on click, rally breakdowns, a PDF report and an LLM chat about the match.

**Credit:** this project extends [masouduut94/volleyball_analytics](https://github.com/masouduut94/volleyball_analytics) and its companion repos. The ML model wrappers in `src/ml_manager/` and the original FastAPI/SQLAlchemy skeleton in `src/vb_backend/` (CRUD routers, base models, tests) are inherited. **Added in this project:** the analytics REST API and upload/job endpoints, the Redis/RQ worker and its processing pipeline, the Alembic migration, the scoreboard-OCR ground-truth and evaluation harness, the CI workflow, and the React frontend.

## Architecture

```
React + Vite (frontend/)
  │  POST /api/upload/ · polls GET /api/jobs/{id} · reads GET /api/analytics/{id}/...
  ▼
FastAPI (src/vb_backend/app.py)
  │  saves the file to uploads/videos/, inserts Video + VideoAnalytics + VideoJob rows,
  │  enqueues process_video_task on the Redis queue "video_processing" (HTTP 503 if Redis is down)
  ▼
RQ worker (run_worker.py → src/vb_backend/workers/video_processor.py)
  1. VideoMAE game-state classifier → play / no-play / service segments (48-frame windows, stride 32)
  2. Segment rules: merge short segments, fix impossible sequences, insert speculative service segments
  3. YOLO action detector (ball, block, receive, set, spike, serve) on every 3rd frame of play/service
     ranges, plus a YOLO ball-segmentation model on the same frames
  4. Service cross-validation: VideoMAE service segments vs YOLO serve detections
  5. Post-processing: context penalties → per-class temporal NMS → per-frame burst filter
     → ball-proximity gate → adaptive per-class thresholds
  6. Serves anchored to VideoMAE service segments; rallies grouped service-to-service;
     inference rules flag likely missed actions (stored separately, not added to counts)
  7. Writes the results as JSON columns on the VideoAnalytics row; job → completed / failed
  ▼
SQLite via SQLAlchemy 2 + Alembic
```

- Job lifecycle: `pending → processing → completed | failed`. The worker writes progress (0–100) as it runs, and the frontend polls it.
- PostgreSQL connection settings exist (`MODE=development` in `.env`), but only SQLite has been tested.
- `src/ml_manager/` also contains inherited player-pose, tracking and court-segmentation wrappers. The worker does not use them. It loads the pose model at start-up but never calls it.

## Results: scoreboard-OCR ground truth

The two full broadcast matches used for evaluation (internal video ids 96 and 97) have a burned-in scoreboard. [`scripts/evaluation/scoreboard_ocr.py`](scripts/evaluation/scoreboard_ocr.py) reads it every 0.5 s with OpenCV template matching and turns each score change into one ground-truth rally (winner, set, serving side). No volleyball rules are used to repair the reads, so the result can be used to check the pipeline.

| Result | Value | Produced by |
|---|---|---|
| Ground-truth rallies | **314** (178 + 136) | `scoreboard_ocr.py` → [`evaluation/scoreboard/video{96,97}_rallies.csv`](evaluation/scoreboard/) |
| OCR consistency | 309 of 309 score changes are exactly +1 for one side (a misread digit would break this) | `scoreboard_ocr.py` → `audit` block in [`video{96,97}_reads.json`](evaluation/scoreboard/) |
| Pipeline rally over-counting | 212 detected vs 178 true (**+19%**), 177 vs 136 (**+30%**) | [`measure_serving_side.py`](scripts/evaluation/measure_serving_side.py) → [`serving_side_accuracy.json`](evaluation/scoreboard/serving_side_accuracy.json) (`over_segmentation`) |
| Rally-winner accuracy, serving-side method | **93.4%** (240/257), on the **81.8%** of true rallies it resolves (257/314) | same file (`aggregate`) |

- The over-counting was invisible until this ground truth existed. Earlier figures had divided by the 389 *detected* rallies instead of the 314 real ones. The defect is now measured but not yet fixed.
- The 93.4% comes from an **offline evaluation** of a serving-side → winner method: serve positions at rally start are clustered into two court sides, and whoever serves next won the previous rally. It is not yet wired into the worker. One side-to-score binding is fitted per set, so the chance level is 50%.
- A 60-row human spot-check worksheet for the OCR exists ([`spotcheck_worksheet.csv`](evaluation/scoreboard/spotcheck_worksheet.csv)) but has not been filled in yet.
- Full write-up: [docs/research/scoreboard-ocr-ground-truth.md](docs/research/scoreboard-ocr-ground-truth.md).

Reproduce:

```bash
cd scripts/evaluation
python scoreboard_ocr.py rederive --videos 96 97   # rebuilds the 314-rally CSVs from the committed OCR reads (no video needed)
python measure_serving_side.py --videos 96 97      # needs the local database from processing both videos (not in the repo)
python scoreboard_ocr.py scan --videos 96 97       # full OCR re-scan; needs the source match videos (not in the repo)
```

## Quick start

These steps were tested from a fresh clone on Windows 11 with Python 3.13, Node 24 and Redis 5.0. You need Python 3.13 (the lockfile was generated on it), Node.js 22 or newer, and a Redis server. A CUDA GPU is recommended; without one the models run on the CPU.

```bash
git clone https://github.com/KArapaj/Volitix-Volleyball-Analytics-Web-Application.git
cd Volitix-Volleyball-Analytics-Web-Application

# 1. Python dependencies, in a virtualenv
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install --no-deps -r requirements.lock.txt

# 2. Configuration (defaults: SQLite file in the repo root, Redis on localhost:6379)
cp .env.example .env

# 3. Database schema (see Known issues: do not use `alembic upgrade head` on an empty DB yet)
python -c "from src.vb_backend.db.engine import Base, engine; import src.vb_backend.models.models; Base.metadata.create_all(engine)"
python -m alembic stamp head

# 4. Redis, if it is not already running
redis-server

# 5. API, in a new terminal → http://localhost:8000/docs
python -m uvicorn src.vb_backend.app:app --reload

# 6. Worker, in a new terminal
python run_worker.py

# 7. Frontend, in a new terminal → http://localhost:5173
cd frontend && npm ci && npm run dev
```

- **Why `--no-deps`:** the lockfile is a complete freeze of the working environment. A normal resolve fails because `norfair` (used by the inherited tracker module) declares `numpy<2`, while the pipeline runs on numpy 2.4. The lock pins CUDA 12.4 builds of torch, which exist for Windows and Linux.
- **Secrets:** the three chat endpoints need `GROQ_API_KEY` in `.env` and return HTTP 502 without it. Everything else runs without secrets.
- **Model weights:** needed only to process a video. They are not in the repo (`weights/` is gitignored), and the fine-tuned checkpoints behind the results above are not published. The inherited `ML_AUTO_DOWNLOAD=1` option points to a Google Drive file that now returns 404. A job needs:
  - `weights/game_state/`: VideoMAE checkpoint (`config.json`, `model.safetensors`, `preprocessor_config.json`)
  - `weights/action/weights/best_v2.pt`: YOLO action detector
  - `weights/ball/weights/best.pt`: YOLO ball-segmentation model

  You can override these paths with `ML_GAME_STATUS`, `ML_ACTION_DETECTION` and `ML_BALL_DETECTION`. The pose model `weights/player/yolo11n-pose.pt` is downloaded automatically by Ultralytics if it is missing. **Without the weights, a job still ends as `completed` but produces no detections**; the worker log shows which models failed to load.

### Known issues

- **Alembic migration:** on an empty database, `alembic upgrade head` creates `video_job`, `video_analytics` and `detection_feedback`. The ORM expects `videojob`, `videoanalytics` and `detectionfeedback`, and the migration does not create the `video` table. The API therefore returns HTTP 500 until the schema is created as in step 3.
- **Python packaging:** `pip install -e .` fails dependency resolution because of the `norfair`/numpy conflict above. Use the lockfile with `--no-deps`.
- **Deletes on SQLite:** the tables declare `ON DELETE CASCADE`, but the engine never enables SQLite foreign keys. Deleting a video therefore leaves its job, analytics and feedback rows behind.

## Testing

```bash
cd scripts/evaluation
python -m unittest -v
```

- **22 tests** for the scoreboard-OCR harness (stdlib `unittest`). All 22 pass locally.
- 19 of them use synthetic inputs and the committed digit atlas. The 3 in `TestRealFrames` read frames from the two source match videos and skip when those videos are not available. In CI, 19 run and 3 skip.
- **Inherited tests:** `src/vb_backend/tests/` holds 34 API tests for the original CRUD routers. They come unchanged from the upstream backend, are not maintained here, and are not run in CI. Their `tearDown` drops every table in the configured database, so never point them at a database you care about.

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs on every push and pull request to `main` with three jobs: ruff (syntax errors and undefined names), these unit tests, and the frontend type-check and production build.

## API

Interactive docs are at `http://localhost:8000/docs`. The table lists the routes added in this project, taken from the app's OpenAPI schema. `{id}` is the video id. There is no authentication.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/upload/` | Multipart upload (`file`, optional `skill_level` 1–5); creates and enqueues the job |
| GET | `/api/jobs/{job_id}` | Job status and progress |
| GET | `/api/jobs/video/{video_id}` | Latest job for a video |
| GET | `/api/analytics/{id}/stats` | Action counts |
| GET | `/api/analytics/{id}/summary` | Processing summary |
| GET | `/api/analytics/{id}/timeline` | De-duplicated action events with snapshot URLs |
| GET, POST | `/api/analytics/{id}/game-segments` | List game-state segments; add a manual segment |
| PUT | `/api/analytics/{id}/game-segments/{segment_index}` | Correct a segment; re-runs cross-validation and rally grouping |
| GET | `/api/analytics/{id}/rallies` | Rallies, action-transition matrix, inferred events |
| GET | `/api/analytics/{id}/cross-validation` | Service cross-validation flags |
| PUT | `/api/analytics/{id}/cross-validation/{flag_index}` | Override a flag |
| GET | `/api/analytics/{id}/inference-warnings` | Segment corrections and inferred events |
| GET | `/api/analytics/{id}/detection-distribution` | Confidence histograms and raw → NMS → regulated counts |
| GET, PUT | `/api/analytics/{id}/court-config` | Team display names and court settings |
| GET, POST | `/api/analytics/{id}/feedback` | Human confirm / reject / relabel feedback on detections |
| DELETE | `/api/analytics/{id}/feedback/{feedback_id}` | Remove a feedback entry |
| GET | `/api/analytics/{id}/video-url` | URL of the stored video |
| GET | `/api/analytics/{id}/download` | Full JSON export |
| DELETE | `/api/analytics/{id}` | Delete the video record and its files (see Known issues) |
| POST | `/api/chat` | General coaching chat (Groq `llama-3.1-8b-instant`) |
| GET | `/api/analytics/{id}/chat/opening` | Match-aware opening message |
| POST | `/api/analytics/{id}/chat` | Match-aware chat |

The app also serves `GET /api/check` (health), the static mounts `/videos` and `/snapshots`, and 44 inherited CRUD routes under `/api/{cameras,matches,nations,players,rallies,series,teams,videos}`.

## Project structure

```
src/vb_backend/             FastAPI backend
  api/endpoints/            upload.py, jobs.py, analytics.py, chat.py (+ inherited CRUD routers)
  workers/                  queue_config.py (RQ queue), video_processor.py (pipeline), team_attribution.py
  models/, schemas/         SQLAlchemy models, Pydantic schemas
  migrations/               Alembic environment + 0001_volitix_initial
src/ml_manager/             inherited model wrappers (VideoMAE, YOLO, tracking, visualisation)
scripts/evaluation/         scoreboard OCR, digit atlas, serving-side measurement, the 22 tests
evaluation/scoreboard/      committed ground truth and measurement output
frontend/                   React + TypeScript dashboard (see frontend/README.md)
docs/                       design docs (not implemented yet) and research write-ups
scripts/training/, scripts/utils/, notebooks/   training, diagnostics, Colab notebooks
run_worker.py               RQ worker entry point
```

## Roadmap (not implemented)

- **Team attribution:** the worker currently leaves `team` empty on every detection, so it does not report rally winners. The planned replacement is a serve-anchored ball-possession decoder ([docs/design/team-attribution.md](docs/design/team-attribution.md)).
- **Live rally winners:** move the serving-side → winner method (93.4% offline) into the worker.
- **Rally segmentation:** fix the 19–30% over-counting found by the OCR ground truth.
- **Rules-as-inference layer** over detections ([docs/design/logic-state.md](docs/design/logic-state.md)).

## Acknowledgements and licence

Built on work by [masouduut94](https://github.com/masouduut94):

- [volleyball_analytics](https://github.com/masouduut94/volleyball_analytics): the original project, from which this repository's history descends
- [volleyball-ml-models](https://github.com/masouduut94/volleyball-ml-models): the model wrappers in `src/ml_manager/`
- [volleyball-backend](https://github.com/masouduut94/volleyball-backend): the original FastAPI backend skeleton in `src/vb_backend/`

This repository is licensed under **GPL-2.0** ([LICENSE](LICENSE)), inherited from the upstream volleyball_analytics project. `src/ml_manager/` keeps its own MIT licence ([src/ml_manager/LICENSE](src/ml_manager/LICENSE)).
