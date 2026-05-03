# Volitix — Automated Volleyball Analytics

Volitix is a single-camera volleyball analytics system built as a final-year dissertation project. It processes uploaded match footage through a three-pass ML pipeline and surfaces action statistics, rally breakdowns, and a match timeline — all accessible through a web dashboard.

---

## How It Works

### Three-Pass Video Pipeline

**Pass 1 — Game State Classification (VideoMAE)**
Classifies each video segment as `play`, `no-play`, or `service` using a fine-tuned VideoMAE transformer. Provides temporal context for downstream detection.

**Pass 2 — Action Detection (YOLOv8)**
Detects six action classes per frame: `ball`, `block`, `receive`, `set`, `spike`, `serve`. Applies a four-layer post-processing stack:
1. Context penalties (suppress detections inside no-play)
2. Temporal NMS per class (collapse burst detections to peak)
3. Burst filter / hard dedup cooldown
4. Adaptive threshold regulation (cap per-class detection rate against physical limits)

**Pass 3 — Player Tracking (YOLO11n-pose + Norfair)**
Detects players, extracts pose keypoints, tracks identities across frames. Runs HSV K-means (k=2) jersey color clustering for team attribution. If silhouette score < 0.3 the clustering is discarded and team labels are set to null.

### Post-Processing (automatic after Pass 2 + 3)
- Service cross-validation — compares VideoMAE service segments against YOLO serve detections; flags mismatches
- Rally grouping — service-to-service rally sequences with action chains
- Inference rules — speculative service insertion, spike inference in set→block gaps
- Team attribution — maps jersey color clusters to user-defined team names

---

## Frontend Dashboard

React + TypeScript (Vite). Key views:

| Component | Purpose |
|---|---|
| Video upload + processing status | Upload footage and monitor pipeline progress |
| Action timeline | Game state band, per-event markers, cross-validation warnings |
| Action stats table | Per-team action counts |
| Rally intelligence | Service-to-service sequences |
| Detection analytics | Histogram + adaptive threshold regulation report |
| Coach report PDF | Full analytics export |

Clicking any timeline event seeks the video player to that timestamp.

---

## Tech Stack

- **Backend**: FastAPI, SQLAlchemy ORM, SQLite, Alembic migrations
- **Worker**: Redis + RQ; `run_worker.py` entry point
- **ML**: YOLOv8, YOLO11n-pose, VideoMAE (HuggingFace Transformers), Norfair tracker
- **Frontend**: React 18, TypeScript, Vite, TanStack Query

---

## Setup

### Prerequisites

- Python 3.11+
- Node.js 18+
- Redis (running locally or via Docker)
- CUDA-capable GPU recommended

### Installation

```bash
# 1. Install Python dependencies
pip install -e .
# or with uv
uv sync

# 2. Install frontend dependencies
cd frontend && npm install && cd ..

# 3. Copy environment template and fill in values
cp .env.example .env

# 4. Apply database migrations
python -m alembic upgrade head
```

### Model Weights

Place trained weights under `weights/` following this structure:

```
weights/
├── action/weights/best.pt        # YOLOv8 action detector (6 classes)
├── ball/weights/best.pt          # Ball detection
└── game_state/                   # VideoMAE game state classifier checkpoints
```

Weights are not included in the repository (excluded by `.gitignore`). Contact the project maintainer or train your own using the scripts in `scripts/training/`.

### Running

```bash
# Terminal 1 — FastAPI backend
uvicorn src.vb_backend.app:app --reload

# Terminal 2 — Background video processing worker
python run_worker.py

# Terminal 3 — Frontend dev server
cd frontend && npm run dev
```

Frontend: `http://localhost:5173` | API: `http://localhost:8000` | API docs: `http://localhost:8000/docs`

---

## Project Structure

```
volleyball_analytics/
├── src/
│   ├── ml_manager/          # ML pipeline (YOLO + VideoMAE + tracker)
│   └── vb_backend/          # FastAPI backend, workers, DB models, migrations
├── frontend/                # React + TypeScript dashboard (Vite)
├── weights/                 # Model weights (not in repo — see Setup)
├── scripts/
│   ├── training/            # Model training scripts
│   └── utils/               # Diagnostics, demo, feedback export
├── notebooks/               # Jupyter notebooks (training, pipeline exploration)
├── uploads/                 # Runtime: uploaded videos + snapshot frames (gitignored)
├── alembic.ini              # Alembic migration config
├── run_worker.py            # RQ worker entry point
├── pyproject.toml           # Python project + dependency config
├── .env.example             # Environment variable template
└── CLAUDE.md                # Codebase notes for Claude Code
```

---

## Database Migrations

```bash
# Apply all pending migrations
python -m alembic upgrade head

# Generate a migration after changing SQLAlchemy models
python -m alembic revision --autogenerate -m "description"

# Check current revision
python -m alembic current

# Roll back one migration
python -m alembic downgrade -1
```

---

## API

All analytics endpoints are prefixed `/api/analytics/{id}/`. Full reference in [CLAUDE.md](CLAUDE.md) and auto-generated docs at `http://localhost:8000/docs`.

Key endpoints:

| Endpoint | Method | Description |
|---|---|---|
| `/api/upload/` | POST | Upload video + create processing job |
| `/api/jobs/{id}` | GET | Poll job status |
| `/api/analytics/{id}/stats` | GET | Action count summary |
| `/api/analytics/{id}/timeline` | GET | Deduplicated action events |
| `/api/analytics/{id}/game-segments` | GET/POST | Game state segments |
| `/api/analytics/{id}/rallies` | GET | Rally groupings |
| `/api/analytics/{id}/court-config` | GET/PUT | Team names (PUT re-runs team attribution) |
| `/api/analytics/{id}/cross-validation` | GET | Service cross-validation flags |
| `/api/analytics/{id}/download` | GET | Full JSON export |

---

## Training Data

Action detection model trained on a custom volleyball dataset sourced from:
- [Volleyball Watchdog](https://www.youtube.com/@VolleyballWatchdog/videos) — international match footage
- Roboflow community volleyball datasets

Game state classifier fine-tuned on custom play/no-play/service segments extracted from the same footage.

---

## Acknowledgements

Volitix was built on top of [masouduut94/volleyball_analytics](https://github.com/masouduut94/volleyball_analytics) and its companion repositories:
- [masouduut94/volleyball-ml-models](https://github.com/masouduut94/volleyball-ml-models) — original ML manager submodule (VideoMAE + YOLO inference wrapper)
- [masouduut94/volleyball-backend](https://github.com/masouduut94/volleyball-backend) — original FastAPI backend submodule

These provided the foundational project structure and base ML pipeline. The Volitix three-pass processing pipeline, analytics API, React dashboard, team attribution, rally grouping, cross-validation, and post-processing layers were designed and implemented as part of this project.
