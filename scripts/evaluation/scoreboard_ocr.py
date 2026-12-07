"""Scoreboard OCR — free ground truth from the burned-in broadcast overlay.

Videos 96 and 97 carry an identical burned-in overlay (logic-state.md §8):

    {TEAM_L} Z{rot} ({sets_L}) {score_L}-{score_R} ({sets_R}) Z{rot} {TEAM_R}
    e.g.  CHN | Z5 (1) 06-06 (0) Z2 | IDN

Reading it per sampled frame yields a score timeline, and the score timeline
yields rally winners and set boundaries for 309 rallies — the measuring stick
the serving-side and team-attribution work is judged against.

Method: OpenCV template matching (decided in logic-state.md §7 — EasyOCR and
Tesseract were explicitly rejected: no new dependency, no runtime model
downloads). Digit templates live in ``evaluation/scoreboard/atlas.npz``; see
``build_digit_atlas.py`` for how they were derived and validated.

**Ground-truth discipline.** This module deliberately applies NO volleyball
rules. It denoises only in the time domain (a value must persist for
``MIN_RUN_SAMPLES`` samples). Score-must-increment-by-one and friends are
volleyball rules; "correcting" the timeline with them would contaminate the GT
used to validate rule-based inference. Rule violations are *reported* as an OCR
quality metric (see ``audit_timeline``) and never repaired.

Usage
-----
    python scripts/evaluation/scoreboard_ocr.py scan      --videos 96 97
    python scripts/evaluation/scoreboard_ocr.py rallies   --videos 96 97
    python scripts/evaluation/scoreboard_ocr.py worksheet --videos 96 97 --n 40
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = PROJECT_ROOT / "volleyball_analytics.db"
OUT_DIR = PROJECT_ROOT / "evaluation" / "scoreboard"
ATLAS_PATH = OUT_DIR / "atlas.npz"

# ── Overlay geometry ────────────────────────────────────────────────────────
# Measured 2026-07-26 on videos 96 (1280x720) and 97 (1920x1080). The overlay is
# rendered at a FIXED pixel size and horizontally centred, NOT scaled with
# resolution: the ink column-runs are byte-identical in both videos and only the
# x origin differs. Every x below is in a 1280-wide reference frame — add
# `x_offset(width)` to get real frame coordinates.
REF_WIDTH = 1280

INK_THRESHOLD = 170  # overlay is white-on-black; strokes sit near 255

DIGIT_ROWS = (6, 38)  # digit bodies occupy rows 8..36; +2 rows of antialiasing
CELL_HALF_W = 11  # 22px cells (digit pitch is 21.5px, hence the sub-pixel phase)

# field name -> cell centre x. Fractional true centres (622.5, 677.5) are the
# reason matching upsamples before correlating; see UPSAMPLE below.
DIGIT_CELLS: dict[str, int] = {
    "rot_l": 509,
    "sets_l": 555,
    "score_l_tens": 601,
    "score_l_units": 622,
    "score_r_tens": 656,
    "score_r_units": 677,
    "sets_r": 723,
    "rot_r": 794,
}

# Static glyphs — left 'Z', '(', ')', '(', ')', right 'Z'. All six carrying ink
# is the overlay-present test. Observed min ink across 400 sampled frames: 119.
ANCHOR_SPANS = ((476, 496), (533, 543), (567, 577), (702, 712), (736, 746), (761, 781))
ANCHOR_ROWS = (4, 48)
ANCHOR_MIN_INK = 40

# The serve marker: an 18px underscore beneath one score's units digit. Measured
# present under EXACTLY ONE of the two scores in 500/500 sampled frames across
# both videos — never both, never neither.
MARKER_ROWS = (44, 49)
MARKER_SPANS = {"L": (591, 634), "R": (646, 689)}
MARKER_MIN_INK = 10  # observed: 18 on the marked side, 0 on the other

# ── Matching parameters ─────────────────────────────────────────────────────
# Cells are padded and upsampled before correlation so that the half-pixel phase
# of the units-digit cells is representable. Without this, a blurred '3' scores
# 0.820 for template '8' vs 0.814 for '3' — a 0.006 margin decided by noise,
# which silently misread every '3' in a score as an '8'. At UPSAMPLE=3 the
# minimum margin over 2,400 measured cells is 0.157.
UPSAMPLE = 3
CELL_PAD = 2
MIN_MATCH = 0.55  # observed median 0.99
MIN_MARGIN = 0.08  # observed minimum 0.157 — this is a ~2x safety floor

# ── Timeline parameters ─────────────────────────────────────────────────────
DEFAULT_STEP_S = 0.5
MIN_RUN_SAMPLES = 2  # a state must persist this many samples to be confirmed


def x_offset(width: int) -> int:
    """Left edge of the 1280-wide reference frame within a `width`-wide frame."""
    if width < REF_WIDTH:
        raise ValueError(f"frame width {width} is narrower than the {REF_WIDTH}px overlay")
    return (width - REF_WIDTH) // 2


# ── Data model ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ScoreboardRead:
    """One sampled frame's reading. `None` fields mean 'refused to guess'."""

    frame: int
    time_s: float
    present: bool
    score_l: int | None = None
    score_r: int | None = None
    sets_l: int | None = None
    sets_r: int | None = None
    rot_l: int | None = None
    rot_r: int | None = None
    serve_marker: str | None = None  # "L" | "R" | None
    min_match: float = 0.0
    min_margin: float = 0.0

    @property
    def score(self) -> tuple[int, int] | None:
        if self.score_l is None or self.score_r is None:
            return None
        return (self.score_l, self.score_r)

    @property
    def state(self) -> tuple | None:
        """The tuple used for temporal denoising."""
        if not self.present or self.score is None or self.sets_l is None or self.sets_r is None:
            return None
        return (self.score_l, self.score_r, self.sets_l, self.sets_r, self.serve_marker)


@dataclass
class TimelineEntry:
    """A confirmed, temporally-stable scoreboard state and the span it held for."""

    start_frame: int
    end_frame: int
    start_time_s: float
    end_time_s: float
    samples: int
    score_l: int
    score_r: int
    sets_l: int
    sets_r: int
    serve_marker: str | None


@dataclass
class RallyGT:
    """One rally of ground truth, derived from a single score increment."""

    index: int
    set_index: int
    end_frame: int
    end_time_s: float
    winner_side: str  # "L" | "R"
    score_l: int
    score_r: int
    serve_marker_before: str | None
    serve_marker_after: str | None
    delta: int  # points added by this transition; 1 == clean
    clean: bool
    derivation: str = "score_increment"  # or "set_point" (never displayed by the board)


# ── Atlas ───────────────────────────────────────────────────────────────────


class DigitAtlas:
    """Ten upsampled digit templates, matched by normalised cross-correlation."""

    def __init__(self, templates: dict[int, np.ndarray]):
        if set(templates) != set(range(10)):
            raise ValueError(f"atlas must hold digits 0-9, got {sorted(templates)}")
        self.raw = templates
        self.upsampled = {
            d: cv2.resize(t, None, fx=UPSAMPLE, fy=UPSAMPLE, interpolation=cv2.INTER_CUBIC)
            for d, t in templates.items()
        }

    @classmethod
    def load(cls, path: Path = ATLAS_PATH) -> DigitAtlas:
        if not path.exists():
            raise FileNotFoundError(
                f"digit atlas not found at {path}. Build it with:\n"
                f"  python scripts/evaluation/build_digit_atlas.py"
            )
        z = np.load(path)
        return cls({d: z[f"d{d}"] for d in range(10)})

    def save(self, path: Path = ATLAS_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, **{f"d{d}": t for d, t in self.raw.items()})

    def classify(self, cell: np.ndarray) -> tuple[int, float, float]:
        """Return (digit, best_score, margin_over_runner_up)."""
        padded = cv2.copyMakeBorder(
            cell, CELL_PAD, CELL_PAD, CELL_PAD, CELL_PAD, cv2.BORDER_REPLICATE
        )
        big = cv2.resize(padded, None, fx=UPSAMPLE, fy=UPSAMPLE, interpolation=cv2.INTER_CUBIC)
        scores = {
            d: float(cv2.matchTemplate(big, t, cv2.TM_CCOEFF_NORMED).max())
            for d, t in self.upsampled.items()
        }
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        return ranked[0][0], ranked[0][1], ranked[0][1] - ranked[1][1]


# ── Frame reading ───────────────────────────────────────────────────────────


def _cell(gray: np.ndarray, xoff: int, centre_x: int) -> np.ndarray:
    r0, r1 = DIGIT_ROWS
    x = xoff + centre_x
    return gray[r0:r1, x - CELL_HALF_W : x + CELL_HALF_W]


def _ink(gray: np.ndarray, xoff: int, rows: tuple[int, int], span: tuple[int, int]) -> int:
    r0, r1 = rows
    return int((gray[r0:r1, xoff + span[0] : xoff + span[1]] > INK_THRESHOLD).sum())


def overlay_present(gray: np.ndarray, xoff: int) -> bool:
    """True when all six static glyphs carry ink (no replay/graphic covering it)."""
    return all(_ink(gray, xoff, ANCHOR_ROWS, s) >= ANCHOR_MIN_INK for s in ANCHOR_SPANS)


def read_serve_marker(gray: np.ndarray, xoff: int) -> str | None:
    """Which score carries the sub-digit underscore. None if not exactly one."""
    marked = [
        side
        for side, span in MARKER_SPANS.items()
        if _ink(gray, xoff, MARKER_ROWS, span) >= MARKER_MIN_INK
    ]
    return marked[0] if len(marked) == 1 else None


def read_frame(gray: np.ndarray, atlas: DigitAtlas, frame: int, time_s: float) -> ScoreboardRead:
    """OCR one already-greyscale full frame. Refuses to guess on weak matches."""
    xoff = x_offset(gray.shape[1])
    if not overlay_present(gray, xoff):
        return ScoreboardRead(frame=frame, time_s=time_s, present=False)

    digits: dict[str, int | None] = {}
    min_match, min_margin = 1.0, 1.0
    for name, cx in DIGIT_CELLS.items():
        digit, score, margin = atlas.classify(_cell(gray, xoff, cx))
        min_match = min(min_match, score)
        min_margin = min(min_margin, margin)
        digits[name] = None if (score < MIN_MATCH or margin < MIN_MARGIN) else digit

    def compose(tens: str, units: str) -> int | None:
        t, u = digits[tens], digits[units]
        return None if t is None or u is None else t * 10 + u

    return ScoreboardRead(
        frame=frame,
        time_s=time_s,
        present=True,
        score_l=compose("score_l_tens", "score_l_units"),
        score_r=compose("score_r_tens", "score_r_units"),
        sets_l=digits["sets_l"],
        sets_r=digits["sets_r"],
        rot_l=digits["rot_l"],
        rot_r=digits["rot_r"],
        serve_marker=read_serve_marker(gray, xoff),
        min_match=round(min_match, 4),
        min_margin=round(min_margin, 4),
    )


def scan_video(
    path: Path, atlas: DigitAtlas, step_s: float = DEFAULT_STEP_S, progress: bool = True
) -> Iterator[ScoreboardRead]:
    """Sample the video every `step_s` seconds and OCR each sampled frame.

    Decodes sequentially with grab()/retrieve() rather than seeking — seeking per
    sample is an order of magnitude slower on long files.
    """
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise FileNotFoundError(f"cannot open video: {path}")
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        step = max(1, round(fps * step_s))
        i = 0
        while True:
            if not cap.grab():
                break
            if i % step == 0:
                ok, frame = cap.retrieve()
                if ok:
                    gray = cv2.cvtColor(frame[: ANCHOR_ROWS[1] + MARKER_ROWS[1]], cv2.COLOR_BGR2GRAY)
                    yield read_frame(gray, atlas, i, i / fps)
                if progress and i % (step * 200) == 0:
                    pct = 100.0 * i / max(total, 1)
                    print(f"    {pct:5.1f}%  frame {i}/{total}", flush=True)
            i += 1
    finally:
        cap.release()


# ── Timeline ────────────────────────────────────────────────────────────────


def build_timeline(reads: Sequence[ScoreboardRead], min_run: int = MIN_RUN_SAMPLES) -> list[TimelineEntry]:
    """Collapse per-sample reads into confirmed state runs.

    Time-domain denoising only: a state must be read identically on `min_run`
    consecutive samples to be confirmed. Runs shorter than that are dropped as
    OCR glitches, not merged into a neighbour (merging would invent data).
    """
    runs: list[list[ScoreboardRead]] = []
    for r in reads:
        if r.state is None:
            continue
        if runs and runs[-1][0].state == r.state:
            runs[-1].append(r)
        else:
            runs.append([r])

    timeline: list[TimelineEntry] = []
    for run in runs:
        if len(run) < min_run:
            continue
        head = run[0]
        timeline.append(
            TimelineEntry(
                start_frame=head.frame,
                end_frame=run[-1].frame,
                start_time_s=round(head.time_s, 3),
                end_time_s=round(run[-1].time_s, 3),
                samples=len(run),
                score_l=head.score_l,
                score_r=head.score_r,
                sets_l=head.sets_l,
                sets_r=head.sets_r,
                serve_marker=head.serve_marker,
            )
        )
    return timeline


def derive_rally_gt(timeline: Sequence[TimelineEntry]) -> list[RallyGT]:
    """Every score increment is one rally, won by the side whose score rose.

    A transition is `clean` when exactly one side gained exactly one point and the
    other was unchanged. Unclean transitions are kept and flagged, never repaired
    — they are the honest record of where OCR or the scoreboard skipped.

    **Set points.** The board never displays the 25th point: it jumps straight from
    e.g. `24-17` to `0-0` with the set counter incremented (verified in the raw
    reads of both videos — not even a single 0.5s sample shows `25-17`). Without
    special handling the set-winning rally of every completed set would be silently
    absent, which would bias the GT against exactly the highest-leverage rallies.
    The winner is unambiguous from which set counter rose, so it is recovered and
    tagged `derivation="set_point"`; the final score is the last displayed score
    plus one to the winner.
    """
    rallies: list[RallyGT] = []
    for prev, cur in itertools.pairwise(timeline):
        set_changed = (cur.sets_l, cur.sets_r) != (prev.sets_l, prev.sets_r)
        reset = cur.score_l < prev.score_l and cur.score_r < prev.score_r

        if set_changed:
            won_l = cur.sets_l > prev.sets_l
            won_r = cur.sets_r > prev.sets_r
            if won_l == won_r:  # both or neither rose — not a decidable set point
                continue
            winner = "L" if won_l else "R"
            rallies.append(
                RallyGT(
                    index=len(rallies),
                    set_index=prev.sets_l + prev.sets_r,
                    end_frame=cur.start_frame,
                    end_time_s=cur.start_time_s,
                    winner_side=winner,
                    score_l=prev.score_l + (1 if won_l else 0),
                    score_r=prev.score_r + (1 if won_r else 0),
                    serve_marker_before=prev.serve_marker,
                    serve_marker_after=cur.serve_marker,
                    delta=1,
                    clean=True,
                    derivation="set_point",
                )
            )
            continue
        if reset:
            continue  # score reset without a set change — not a rally

        dl, dr = cur.score_l - prev.score_l, cur.score_r - prev.score_r
        if dl == 0 and dr == 0:
            continue
        if dl > 0 and dr > 0:
            winner, delta = "?", dl + dr
        elif dl > 0:
            winner, delta = "L", dl
        else:
            winner, delta = "R", dr

        rallies.append(
            RallyGT(
                index=len(rallies),
                set_index=prev.sets_l + prev.sets_r,
                end_frame=cur.start_frame,
                end_time_s=cur.start_time_s,
                winner_side=winner,
                score_l=cur.score_l,
                score_r=cur.score_r,
                serve_marker_before=prev.serve_marker,
                serve_marker_after=cur.serve_marker,
                delta=delta,
                clean=(winner != "?" and delta == 1),
            )
        )
    return rallies


def find_set_boundaries(timeline: Sequence[TimelineEntry]) -> list[dict]:
    """Transitions where the set tally changed (i.e. a set was won)."""
    out = []
    for prev, cur in itertools.pairwise(timeline):
        if (cur.sets_l, cur.sets_r) != (prev.sets_l, prev.sets_r):
            out.append(
                {
                    "frame": cur.start_frame,
                    "time_s": cur.start_time_s,
                    "sets_before": [prev.sets_l, prev.sets_r],
                    "sets_after": [cur.sets_l, cur.sets_r],
                    "final_score": [prev.score_l, prev.score_r],
                }
            )
    return out


def audit_timeline(reads: Sequence[ScoreboardRead], timeline: Sequence[TimelineEntry],
                   rallies: Sequence[RallyGT]) -> dict:
    """OCR quality metrics. Volleyball rules are used here to *measure*, never to fix.

    A perfect OCR pass over a real match produces only +1 score steps within a
    set, so the unclean-transition rate is an unsupervised accuracy proxy.
    """
    n = len(reads)
    absent = sum(1 for r in reads if not r.present)
    incomplete = sum(1 for r in reads if r.present and r.state is None)
    marker_missing = sum(1 for r in reads if r.present and r.serve_marker is None)
    clean = sum(1 for r in rallies if r.clean)

    # Does the marker mean "the side that just scored serves next"? Testable.
    # Set points are excluded: ends swap between sets, so the marker after a set
    # boundary describes the new set's first server, not the same comparison.
    decided = [
        r for r in rallies
        if r.clean and r.derivation == "score_increment" and r.serve_marker_after in ("L", "R")
    ]
    marker_eq_winner = sum(1 for r in decided if r.serve_marker_after == r.winner_side)

    margins = [r.min_margin for r in reads if r.present and r.state is not None]
    matches = [r.min_match for r in reads if r.present and r.state is not None]
    return {
        "samples": n,
        "overlay_absent": absent,
        "overlay_absent_pct": round(100 * absent / max(n, 1), 3),
        "present_but_incomplete": incomplete,
        "present_but_incomplete_pct": round(100 * incomplete / max(n, 1), 3),
        "serve_marker_unreadable": marker_missing,
        "timeline_entries": len(timeline),
        "rallies": len(rallies),
        "rallies_from_score_increment": sum(1 for r in rallies if r.derivation == "score_increment"),
        "rallies_from_set_point": sum(1 for r in rallies if r.derivation == "set_point"),
        "rallies_clean": clean,
        "rallies_clean_pct": round(100 * clean / max(len(rallies), 1), 2),
        "unclean_transitions": [
            {"index": r.index, "time_s": r.end_time_s, "score": [r.score_l, r.score_r],
             "winner": r.winner_side, "delta": r.delta}
            for r in rallies if not r.clean
        ],
        "marker_equals_winner": marker_eq_winner,
        "marker_equals_winner_of": len(decided),
        "marker_equals_winner_pct": round(100 * marker_eq_winner / max(len(decided), 1), 2),
        "min_match_p1": round(float(np.percentile(matches, 1)), 4) if matches else None,
        "min_match_min": round(float(np.min(matches)), 4) if matches else None,
        "min_margin_p1": round(float(np.percentile(margins, 1)), 4) if margins else None,
        "min_margin_min": round(float(np.min(margins)), 4) if margins else None,
    }


# ── Persistence ─────────────────────────────────────────────────────────────


def video_paths(video_ids: Iterable[int]) -> dict[int, Path]:
    # Check first: sqlite3.connect() would silently create an empty DB on a fresh
    # checkout, and the query would then fail with OperationalError instead of the
    # FileNotFoundError that callers (incl. the real-frame tests) treat as "no videos".
    if not DB_PATH.exists():
        raise FileNotFoundError(f"local database not found at {DB_PATH}")
    conn = sqlite3.connect(DB_PATH)
    try:
        ids = list(video_ids)
        q = f"SELECT id, path, filename, fps, width, height FROM video WHERE id IN ({','.join('?' * len(ids))})"
        rows = conn.execute(q, ids).fetchall()
    finally:
        conn.close()
    found = {}
    for vid, path, filename, fps, w, h in rows:
        p = Path(path)
        if not p.is_absolute():
            p = PROJECT_ROOT / p
        if not p.exists():
            raise FileNotFoundError(f"video {vid} ({filename}) missing on disk at {p}")
        found[vid] = p
    missing = set(ids) - set(found)
    if missing:
        raise LookupError(f"video ids not in DB: {sorted(missing)}")
    return found


def write_reads(video_id: int, reads: Sequence[ScoreboardRead], timeline: Sequence[TimelineEntry],
                rallies: Sequence[RallyGT], boundaries: list[dict], audit: dict,
                step_s: float, source: Path) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"video{video_id}_reads.json"
    out.write_text(
        json.dumps(
            {
                "video_id": video_id,
                "source_file": source.name,
                "step_s": step_s,
                "method": "opencv template matching, 3x upsampled, per-cell margin gate",
                "note": "No volleyball rules applied. Time-domain denoising only.",
                "audit": audit,
                "set_boundaries": boundaries,
                "timeline": [asdict(t) for t in timeline],
                "reads": [asdict(r) for r in reads],
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    return out


def write_rallies_csv(video_id: int, rallies: Sequence[RallyGT]) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"video{video_id}_rallies.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(asdict(rallies[0]).keys()) if rallies else ["index"])
        w.writeheader()
        for r in rallies:
            w.writerow(asdict(r))
    return out


# ── Commands ────────────────────────────────────────────────────────────────


def cmd_scan(args: argparse.Namespace) -> None:
    atlas = DigitAtlas.load()
    paths = video_paths(args.videos)
    for vid in args.videos:
        print(f"\n=== video {vid}: {paths[vid].name} ===", flush=True)
        reads = list(scan_video(paths[vid], atlas, args.step))
        timeline = build_timeline(reads)
        rallies = derive_rally_gt(timeline)
        boundaries = find_set_boundaries(timeline)
        audit = audit_timeline(reads, timeline, rallies)
        j = write_reads(vid, reads, timeline, rallies, boundaries, audit, args.step, paths[vid])
        c = write_rallies_csv(vid, rallies)
        print(json.dumps(audit, indent=1))
        print(f"  set boundaries: {len(boundaries)}")
        print(f"  -> {j.relative_to(PROJECT_ROOT)}")
        print(f"  -> {c.relative_to(PROJECT_ROOT)}")


def cmd_rederive(args: argparse.Namespace) -> None:
    """Rebuild timeline/rallies from stored reads — no video decoding, no OCR.

    Derivation logic changes far more often than the pixels do; a full rescan is
    ~9 minutes, this is under a second.
    """
    for vid in args.videos:
        path = OUT_DIR / f"video{vid}_reads.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        reads = [ScoreboardRead(**r) for r in data["reads"]]
        timeline = build_timeline(reads)
        rallies = derive_rally_gt(timeline)
        boundaries = find_set_boundaries(timeline)
        audit = audit_timeline(reads, timeline, rallies)
        data.update({"audit": audit, "set_boundaries": boundaries,
                     "timeline": [asdict(t) for t in timeline]})
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
        write_rallies_csv(vid, rallies)
        print(f"video {vid}: {audit['rallies']} rallies "
              f"({audit['rallies_from_score_increment']} score increments + "
              f"{audit['rallies_from_set_point']} set points), "
              f"{audit['rallies_clean_pct']}% clean, "
              f"marker=winner {audit['marker_equals_winner_pct']}% "
              f"of {audit['marker_equals_winner_of']}")


def cmd_rallies(args: argparse.Namespace) -> None:
    for vid in args.videos:
        data = json.loads((OUT_DIR / f"video{vid}_reads.json").read_text(encoding="utf-8"))
        a = data["audit"]
        print(f"\nvideo {vid}: {a['rallies']} rallies "
              f"({a['rallies_clean']} clean, {a['rallies_clean_pct']}%), "
              f"{len(data['set_boundaries'])} set boundaries")
        for b in data["set_boundaries"]:
            print(f"   set ended {b['final_score']} at t={b['time_s']:.1f}s "
                  f"-> sets {b['sets_before']} => {b['sets_after']}")


def cmd_worksheet(args: argparse.Namespace) -> None:
    """Emit a blank-verdict spot-check worksheet plus a numbered contact sheet."""
    from build_digit_atlas import contact_sheet  # local helper, same folder

    paths = video_paths(args.videos)
    rng = np.random.default_rng(args.seed)
    rows, crops = [], []
    for vid in args.videos:
        data = json.loads((OUT_DIR / f"video{vid}_reads.json").read_text(encoding="utf-8"))
        reads = [r for r in data["reads"] if r["present"]]
        pick = rng.choice(len(reads), size=min(args.n, len(reads)), replace=False)
        cap = cv2.VideoCapture(str(paths[vid]))
        try:
            for k in sorted(pick.tolist()):
                r = reads[k]
                cap.set(cv2.CAP_PROP_POS_FRAMES, r["frame"])
                ok, frame = cap.read()
                if not ok:
                    continue
                xoff = x_offset(frame.shape[1])
                crops.append(frame[0:52, xoff + 460 : xoff + 820])
                rows.append(
                    {
                        "id": len(rows) + 1,
                        "video_id": vid,
                        "frame": r["frame"],
                        "time_s": round(r["time_s"], 2),
                        "ocr_read": f"Z{r['rot_l']} ({r['sets_l']}) "
                                    f"{r['score_l']:02d}-{r['score_r']:02d} "
                                    f"({r['sets_r']}) Z{r['rot_r']}"
                        if r["score_l"] is not None else "REFUSED",
                        "ocr_serve_marker": r["serve_marker"] or "",
                        "human_read": "",  # <- you fill this in
                        "human_serve_marker": "",  # <- and this (L/R)
                        "verdict": "",  # <- OK / WRONG
                    }
                )
        finally:
            cap.release()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUT_DIR / "spotcheck_worksheet.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    sheet = contact_sheet(crops, labels=[str(r["id"]) for r in rows])
    png_path = OUT_DIR / "spotcheck_contact_sheet.png"
    cv2.imwrite(str(png_path), sheet)
    print(f"wrote {len(rows)} rows -> {csv_path.relative_to(PROJECT_ROOT)}")
    print(f"wrote contact sheet  -> {png_path.relative_to(PROJECT_ROOT)}")
    print("\nFill in `human_read`, `human_serve_marker` and `verdict` from the contact sheet.")


def main(argv: Sequence[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="OCR the videos and persist the score timeline")
    s.add_argument("--videos", type=int, nargs="+", default=[96, 97])
    s.add_argument("--step", type=float, default=DEFAULT_STEP_S, help="sample interval (s)")
    s.set_defaults(func=cmd_scan)

    d = sub.add_parser("rederive", help="rebuild timeline/rallies from stored reads (no OCR)")
    d.add_argument("--videos", type=int, nargs="+", default=[96, 97])
    d.set_defaults(func=cmd_rederive)

    r = sub.add_parser("rallies", help="summarise a previous scan")
    r.add_argument("--videos", type=int, nargs="+", default=[96, 97])
    r.set_defaults(func=cmd_rallies)

    w = sub.add_parser("worksheet", help="emit the spot-check worksheet + contact sheet")
    w.add_argument("--videos", type=int, nargs="+", default=[96, 97])
    w.add_argument("--n", type=int, default=40, help="rows per video")
    w.add_argument("--seed", type=int, default=20260726)
    w.set_defaults(func=cmd_worksheet)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
