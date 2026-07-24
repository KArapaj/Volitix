"""
FastAPI entry point.

  uvicorn src.vb_backend.app:app --reload

Schema evolution is managed by Alembic — `Base.metadata.create_all()` is NOT
called here. Run `python -m alembic upgrade head` from the project root to
bring a new database to the latest revision.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .api.endpoints import (
    analytics,
    cameras,
    chat,
    jobs,
    matches,
    nations,
    players,
    rallies,
    series,
    teams,
    upload,
    videos,
)
from .core.config import UPLOADS_DIR, settings


app = FastAPI(title=settings.PROJECT_NAME)


@app.get("/api/check")
def root():
    return {"message": "API is ok."}


# ── Volitix routers (new analytics pipeline) ──────────────────────────────────
app.include_router(upload.router, prefix="/api/upload", tags=["upload"])
app.include_router(jobs.router, prefix="/api/jobs", tags=["jobs"])
app.include_router(analytics.router, prefix="/api/analytics", tags=["analytics"])
# chat router defines /chat AND /analytics/{video_id}/chat itself, so mount at /api
app.include_router(chat.router, prefix="/api", tags=["chat"])

# ── Legacy masouduut94 routers (kept for backward compatibility) ──────────────
app.include_router(cameras.router, prefix="/api/cameras", tags=["cameras"])
app.include_router(matches.router, prefix="/api/matches", tags=["matches"])
app.include_router(nations.router, prefix="/api/nations", tags=["nations"])
app.include_router(players.router, prefix="/api/players", tags=["players"])
app.include_router(rallies.router, prefix="/api/rallies", tags=["rallies"])
app.include_router(series.router, prefix="/api/series", tags=["series"])
app.include_router(teams.router, prefix="/api/teams", tags=["teams"])
app.include_router(videos.router, prefix="/api/videos", tags=["videos"])


# ── Static file mounts ────────────────────────────────────────────────────────
# Created at import time so the mount call below does not blow up on a fresh
# checkout that has never run an upload.
for _d in (UPLOADS_DIR / "videos", UPLOADS_DIR / "snapshots"):
    _d.mkdir(parents=True, exist_ok=True)

app.mount("/videos", StaticFiles(directory=str(UPLOADS_DIR / "videos")), name="videos")
app.mount("/snapshots", StaticFiles(directory=str(UPLOADS_DIR / "snapshots")), name="snapshots")


# ── CORS ──────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
