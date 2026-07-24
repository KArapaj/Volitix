<div align="center">

# Volitix
### Automated Volleyball Analytics — Single Camera, No Operator

*Final-year dissertation project · University of East London · 2025–2026*

</div>

---

Volitix is a full-stack web application that takes a single uploaded volleyball match video and automatically produces a structured analytics report: action counts, an interactive game timeline, rally breakdowns, AI coach commentary, and a downloadable PDF — with no manual tagging required.

The system was designed specifically for **amateur and grassroots volleyball** where multi-camera broadcast infrastructure is not available or affordable.

---

## Features

- **Upload & forget** — drop a match video, processing runs fully in the background
- **Action detection** — identifies six action types: serve, receive, set, spike, block, and ball
- **Game state segmentation** — automatically classifies footage into play, no-play, and service periods
- **Player tracking** — multi-object tracking across play segments using pose estimation
- **Interactive timeline** — clickable event markers that seek the video to that moment
- **Rally breakdown** — service-to-service sequences with action chains
- **Cross-validation** — VideoMAE service segments cross-checked against YOLO serve detections; flags mismatches
- **Inference rules** — speculative service insertion, spike inference in set→block gaps
- **AI Coach (Voli)** — LLM-powered chat companion that answers questions about the match
- **PDF export** — full analytics report ready for coaching sessions
- **Match history** — browse and revisit past processed videos

---

## How It Works — Three-Pass Pipeline

```
Video file
    │
    ▼
Pass 1 ── VideoMAE (fine-tuned transformer)
          Classifies each segment: PLAY / NO-PLAY / SERVICE
    │
    ▼
Pass 2 ── YOLOv8 (custom-trained, 6 action classes)
          Detects actions frame-by-frame inside play/service segments
          ↓ 4-layer post-processing:
            1. Context penalties       (suppress in no-play, orphan serves)
            2. Temporal NMS per class  (collapse bursts to peak confidence)
            3. Burst filter            (hard dedup cooldown per class)
            4. Adaptive threshold      (cap detection rate vs. physical limits)
    │
    ▼
Pass 3 ── YOLO11n-pose + Norfair tracker
          Player detection, 17-keypoint pose, multi-object identity tracking
          HSV K-means jersey color clustering (k=2) for team attribution
    │
    ▼
Post-processing (automatic):
  • Service cross-validation
  • Rally grouping (service-to-service)
  • Inference rules (speculative events)
  • Team attribution (jersey color clusters → user team names)
    │
    ▼
Results API → React dashboard
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend API | FastAPI, SQLAlchemy ORM, SQLite |
| Schema migration | Alembic (`render_as_batch=True` for SQLite) |
| Task queue | Redis + RQ |
| ML — game state | HuggingFace VideoMAE (fine-tuned) |
| ML — action detection | YOLOv8 (6-class custom dataset) |
| ML — player tracking | YOLO11n-pose + Norfair |
| Frontend | React 18, TypeScript, Vite |
| State management | TanStack Query |
| PDF generation | `@react-pdf/renderer` |
| AI coach | Groq API (LLM) |

---

## Project Structure

```
Volitix/
├── src/
│   ├── ml_manager/              # ML pipeline — YOLO, VideoMAE, tracker
│   └── vb_backend/
│       ├── api/endpoints/       # FastAPI routers (analytics, upload, jobs, chat, …)
│       ├── workers/             # Background processing (video_processor.py — main pipeline)
│       ├── models/              # SQLAlchemy models (Video, VideoJob, VideoAnalytics, …)
│       ├── schemas/             # Pydantic request/response schemas
│       ├── migrations/          # Alembic migration versions
│       ├── core/config.py       # Settings (pydantic-settings, reads .env)
│       ├── db/engine.py         # SQLite engine + get_db dependency
│       └── app.py               # FastAPI app entry point
├── frontend/
│   └── src/
│       ├── components/          # ActionTimeline, ActionStatsTable, RallyEventTable, …
│       ├── pages/               # ReportPage, HistoryPage
│       └── services/api.ts      # Typed API client
├── scripts/
│   ├── training/                # Model training scripts
│   └── utils/                   # Demo, diagnostics, feedback export
├── notebooks/                   # Colab training and pipeline notebooks
├── weights/                     # Model weights — not in repo, download separately
├── run_worker.py                # RQ worker entry point
├── alembic.ini                  # Alembic config
└── .env.example                 # Environment variable template
```

---

## Setup

### Prerequisites

- Python 3.11+
- Node.js 18+
- Redis server
- CUDA GPU recommended (CPU inference is slow on long videos)

### 1. Install dependencies

```bash
# Python — create a virtualenv first
python -m venv .venv
.venv\Scripts\activate        # Windows (source .venv/bin/activate on Linux/macOS)

# CUDA build of PyTorch first (skip for CPU-only):
pip install torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124

pip install -e . --prefer-binary
# or with uv
uv sync

# Frontend
cd frontend && npm install && cd ..
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env — set DATABASE_URL, REDIS_URL, CORS_ORIGINS, GROQ_API_KEY
```

### 3. Apply database migrations

```bash
python -m alembic upgrade head
```

### 4. Place model weights

Download or train the models and place them under `weights/`:

```
weights/
├── action/weights/best_v2.pt     # YOLOv8 — 6-class action detector
├── ball/weights/best.pt          # Ball detection
├── player/yolo11n-pose.pt        # YOLO11n-pose — player keypoints (auto-downloaded if absent)
└── game_state/                   # VideoMAE fine-tuned checkpoints (config.json + model.safetensors)
```

Weights are not included in this repository (excluded by `.gitignore`).

### 5. Run the application

```bash
# Terminal 1 — FastAPI backend
python -m uvicorn src.vb_backend.app:app --reload

# Terminal 2 — Background video processing worker
python run_worker.py

# Terminal 3 — Frontend
cd frontend && npm run dev
```

| Service | URL |
|---|---|
| Frontend | http://localhost:5173 |
| API | http://localhost:8000 |
| API docs (Swagger) | http://localhost:8000/docs |

---

## API Reference

All analytics endpoints are prefixed `/api/analytics/{video_id}/`.

| Endpoint | Method | Description |
|---|---|---|
| `/api/upload/` | POST | Upload video + start processing job |
| `/api/jobs/{id}` | GET | Poll job progress |
| `/api/analytics/{id}/stats` | GET | Action count summary |
| `/api/analytics/{id}/timeline` | GET | Deduplicated event timeline |
| `/api/analytics/{id}/game-segments` | GET/POST | Game state segments |
| `/api/analytics/{id}/game-segments/{index}` | PUT | Manually correct a segment |
| `/api/analytics/{id}/cross-validation` | GET | Service cross-validation flags |
| `/api/analytics/{id}/cross-validation/{flag}` | PUT | Override a flag |
| `/api/analytics/{id}/rallies` | GET | Service-to-service rally groupings |
| `/api/analytics/{id}/court-config` | GET/PUT | Team names configuration |
| `/api/analytics/{id}/detection-distribution` | GET | Histogram + regulation report |
| `/api/analytics/{id}/inference-warnings` | GET | Inference rule warnings |
| `/api/analytics/{id}/feedback` | GET/POST | Detection feedback |
| `/api/analytics/{id}/download` | GET | Full JSON export |
| `/api/analytics/{id}` | DELETE | Delete video + analytics |
| `/api/analytics/{id}/summary` | GET | Human-readable summary |
| `/api/analytics/{id}/chat` | POST | AI coach (Voli) message |

---

## Database Migrations

```bash
# Apply all pending migrations
python -m alembic upgrade head

# Generate a migration after changing SQLAlchemy models
python -m alembic revision --autogenerate -m "description"

# Check current revision
python -m alembic current

# Roll back one step
python -m alembic downgrade -1
```

---

## Training Data

Action detection model trained on a custom volleyball dataset:
- [Volleyball Watchdog](https://www.youtube.com/@VolleyballWatchdog/videos) — international match footage
- Roboflow community volleyball datasets

Game state classifier fine-tuned on custom play/no-play/service segments.

Training scripts are in `scripts/training/`. Colab notebooks in `notebooks/`.

---

## Acknowledgements

Volitix was built on top of the following open-source foundation by [masouduut94](https://github.com/masouduut94):

- [volleyball_analytics](https://github.com/masouduut94/volleyball_analytics) — original project structure and base ML pipeline
- [volleyball-ml-models](https://github.com/masouduut94/volleyball-ml-models) — original VideoMAE + YOLO inference wrapper
- [volleyball-backend](https://github.com/masouduut94/volleyball-backend) — original FastAPI backend skeleton

The Volitix three-pass processing pipeline, full analytics REST API, React dashboard, rally grouping, service cross-validation, adaptive threshold regulation, inference rules, and AI coach feature were designed and built as part of this dissertation project.

---

## License

MIT
