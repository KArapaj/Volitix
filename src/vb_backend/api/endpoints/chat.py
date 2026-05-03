"""
Voli AI coach companion endpoints.
Uses Groq (llama-3.1-8b-instant) — free tier, 14.4K req/day.

Routes:
  POST /api/chat                     — general volleyball chat (landing page)
  GET  /api/analytics/{id}/chat/opening — pre-generate opening message for a match
  POST /api/analytics/{id}/chat      — match-aware chat
"""
import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...core.config import settings
from ...db.engine import get_db
from ...models.models import VideoAnalytics, Video

logger = logging.getLogger(__name__)
router = APIRouter()

# ── Model ─────────────────────────────────────────────────────────────────────
GROQ_MODEL = "llama-3.1-8b-instant"

SKILL_TONE = {
    1: "This is a beginner player. Use simple, encouraging language. Avoid technical jargon. Focus on fun and basic fundamentals.",
    2: "This is a recreational player. Keep language accessible. Introduce basic volleyball concepts gently.",
    3: "This is an intermediate player. Use balanced analysis. Introduce tactical concepts where relevant.",
    4: "This is a competitive player. Use tactical depth. Assume solid volleyball knowledge.",
    5: "This is an advanced/elite player. Provide full tactical analysis. Use precise volleyball terminology.",
}

VOLI_PERSONA = """You are Voli, an AI volleyball coach assistant built into Volleyball Analytics.
You analyze real match videos processed by computer vision.
You are supportive, knowledgeable, and practical.
Keep responses concise — 2 to 3 short paragraphs maximum.
Never fabricate statistics or events not present in the data provided.
Always stay on the topic of volleyball and the match at hand."""

GENERAL_PERSONA = """You are Voli, a friendly AI volleyball coach.
You help players and coaches improve their game with advice on technique, tactics, and training.
You are supportive, knowledgeable, and practical.
Keep responses concise — 2 to 3 short paragraphs maximum.
You do not have specific match data right now, but you can give general volleyball coaching advice."""


# ── Schemas ───────────────────────────────────────────────────────────────────
class ChatMessage(BaseModel):
    role: str   # "user" or "assistant"
    content: str

class ChatRequest(BaseModel):
    message: str
    history: list[ChatMessage] = []

class ChatResponse(BaseModel):
    reply: str


# ── Helpers ───────────────────────────────────────────────────────────────────
def _get_groq_client():
    """Return a Groq client. Raises 503 if key not configured."""
    if not settings.GROQ_API_KEY:
        raise HTTPException(status_code=503, detail="Groq API key not configured. Add GROQ_API_KEY to .env.")
    try:
        from groq import Groq
        return Groq(api_key=settings.GROQ_API_KEY)
    except ImportError:
        raise HTTPException(status_code=503, detail="groq package not installed. Run: pip install groq")


def _load(value, default):
    """Handle SQLAlchemy JSON columns that may already be parsed or still be a string."""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def _as_list(value) -> list:
    """Normalize JSON payloads that may be stored as a list or wrapped in a dict."""
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        if isinstance(value.get("rallies"), list):
            return value["rallies"]
        if isinstance(value.get("warnings"), list):
            return value["warnings"]
    return []


def _build_match_context(va: VideoAnalytics, video: Video) -> str:
    """Serialize the analytics data into a compact coach briefing."""
    segments     = _load(va.game_segments_json, [])
    rallies_raw  = _load(va.rallies_json, {})
    inference_raw = _load(va.inference_warnings_json, {})
    skill_level  = getattr(video, "skill_level", 3) or 3

    # Action counts from detections (use summary if available)
    summary      = _load(va.summary_json, {})
    action_counts = summary.get("action_counts", {})
    total_actions = sum(action_counts.values())

    # Rally stats
    rallies = _as_list(rallies_raw)
    total_rallies = rallies_raw.get("total_rallies", len(rallies)) if isinstance(rallies_raw, dict) else len(rallies)
    avg_duration = 0.0
    avg_actions = 0.0
    if rallies:
        avg_duration = sum(r.get("duration_seconds", 0) for r in rallies) / len(rallies)
        avg_actions = sum(r.get("action_count", 0) for r in rallies) / len(rallies)
        longest = max(rallies, key=lambda r: r.get("duration_seconds", 0))
    else:
        longest = None

    # Serve coverage
    serve_count = action_counts.get("serve", 0)
    serve_pct = round((serve_count / total_rallies * 100)) if total_rallies > 0 else 0

    # Inferred events
    inferred = [w for w in _as_list(inference_raw) if w.get("inferred")]
    inferred_summary = {}
    for w in inferred:
        cls = w.get("class_name", "unknown")
        inferred_summary[cls] = inferred_summary.get(cls, 0) + 1

    # Game time breakdown
    play_dur = sum(s.get("duration_seconds", 0) for s in segments if s.get("game_state") == "play")
    service_dur = sum(s.get("duration_seconds", 0) for s in segments if s.get("game_state") == "service")
    noplay_dur = sum(s.get("duration_seconds", 0) for s in segments if s.get("game_state") == "no-play")

    # Top rallies
    top_rallies = sorted(rallies, key=lambda r: r.get("action_count", 0), reverse=True)[:5]
    top_rallies_text = "\n".join(
        f"  Rally #{r.get('rally_index', 0)+1}: {r.get('action_count', 0)} actions, "
        f"{r.get('duration_seconds', 0):.1f}s, sequence: {' → '.join(r.get('action_sequence', []))}"
        for r in top_rallies
    ) if top_rallies else "  No rally data available"

    duration_str = f"{int(video.duration // 60)}m {int(video.duration % 60)}s" if video.duration else "unknown"

    context = f"""=== MATCH DATA ===
Video: {video.filename}
Duration: {duration_str}
Skill level of player/team: {skill_level}/5

Action detections:
  Total: {total_actions}
  Serves: {action_counts.get('serve', 0)}
  Spikes: {action_counts.get('spike', 0)}
  Blocks: {action_counts.get('block', 0)}
  Sets: {action_counts.get('set', 0)}
  Receives: {action_counts.get('receive', 0)}

AI-inferred actions (not directly detected, inferred from sequence logic):
  {', '.join(f'{v} {k}' for k, v in inferred_summary.items()) if inferred_summary else 'None'}

Rally statistics:
  Total rallies: {total_rallies}
  Average duration: {avg_duration:.1f}s
  Average actions per rally: {avg_actions:.1f}
  Serve coverage: {serve_pct}% (serves vs rallies — lower may indicate missed detections)
  {f"Longest rally: #{longest.get('rally_index',0)+1} at {longest.get('duration_seconds',0):.1f}s with {longest.get('action_count',0)} actions" if longest else ""}

Top 5 rallies by action count:
{top_rallies_text}

Game time breakdown:
  Active play: {play_dur:.0f}s
  Service phase: {service_dur:.0f}s
  Dead time / no-play: {noplay_dur:.0f}s

=== COACHING TONE ===
{SKILL_TONE.get(skill_level, SKILL_TONE[3])}"""

    return context


def _call_groq(client, system: str, history: list[ChatMessage], user_message: str) -> str:
    """Send a chat request to Groq and return the text reply."""
    messages = [{"role": "system", "content": system}]
    for msg in history:
        messages.append({"role": msg.role, "content": msg.content})
    messages.append({"role": "user", "content": user_message})

    completion = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=messages,
        max_tokens=512,
        temperature=0.7,
    )
    return completion.choices[0].message.content.strip()


# ── General chat (landing page) ───────────────────────────────────────────────
@router.post("/chat", response_model=ChatResponse)
def general_chat(req: ChatRequest):
    """General volleyball coaching chat — no match data required."""
    client = _get_groq_client()
    try:
        reply = _call_groq(client, GENERAL_PERSONA, req.history, req.message)
        return ChatResponse(reply=reply)
    except Exception as e:
        logger.error("Groq general chat error: %s", e)
        raise HTTPException(status_code=502, detail="Failed to get response from AI coach.")


# ── Match opening message ─────────────────────────────────────────────────────
@router.get("/analytics/{video_id}/chat/opening", response_model=ChatResponse)
def get_opening_message(video_id: int, db: Session = Depends(get_db)):
    """Generate Voli's opening message for a specific match."""
    va = db.query(VideoAnalytics).filter(VideoAnalytics.video_id == video_id).first()
    video = db.query(Video).filter(Video.id == video_id).first()
    if not va or not video:
        raise HTTPException(status_code=404, detail="Analytics not found.")

    client = _get_groq_client()
    context = _build_match_context(va, video)
    system = f"{VOLI_PERSONA}\n\n{context}"

    prompt = (
        "Generate a brief, engaging opening message (3–5 sentences) as Voli the volleyball coach. "
        "You've just finished analysing the match. Highlight 2–3 specific and concrete observations "
        "from the data above. Be direct — reference actual numbers. End with an open invitation to ask questions. "
        "Do not use bullet points — write in a natural coaching voice."
    )

    try:
        reply = _call_groq(client, system, [], prompt)
        return ChatResponse(reply=reply)
    except Exception as e:
        logger.error("Groq opening message error: %s", e)
        raise HTTPException(status_code=502, detail="Failed to generate opening message.")


# ── Match-aware chat ──────────────────────────────────────────────────────────
@router.post("/analytics/{video_id}/chat", response_model=ChatResponse)
def match_chat(video_id: int, req: ChatRequest, db: Session = Depends(get_db)):
    """Match-aware chat with full analytics context."""
    va = db.query(VideoAnalytics).filter(VideoAnalytics.video_id == video_id).first()
    video = db.query(Video).filter(Video.id == video_id).first()
    if not va or not video:
        raise HTTPException(status_code=404, detail="Analytics not found.")

    client = _get_groq_client()
    context = _build_match_context(va, video)
    system = f"{VOLI_PERSONA}\n\n{context}"

    try:
        reply = _call_groq(client, system, req.history, req.message)
        return ChatResponse(reply=reply)
    except Exception as e:
        logger.error("Groq match chat error: %s", e)
        raise HTTPException(status_code=502, detail="Failed to get response from AI coach.")