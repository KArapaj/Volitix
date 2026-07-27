"""Measure the serving-side -> rally-winner chain against scoreboard OCR ground truth.

Reproduces the chain validated in `docs/research/spike-serving-side-outcomes.md` §2
(serve bbox near rally start -> 1-D 2-means over serve y -> side-change rule) and
scores it against the OCR ground truth produced by `scoreboard_ocr.py`.

Two things this measurement gets right that a naive one does not
-----------------------------------------------------------------

**1. Ground truth is anchored on GT rallies, not detected rallies.** The server of
rally *k* is the winner of rally *k-1* — exact, and independent of when the
scoreboard operator pressed the button. Reading the serve marker at the detected
rally's start instead lands right on the scoreboard-update boundary (measured lag:
median -0.17s, p90 0.74s) and mislabels ~19% of rallies purely on timing.

**2. Winner accuracy and serve-side accuracy are the same number.** Given a
two-element side set, "no side change => server won, side change => receiver won"
reduces algebraically to "the winner is whoever serves next". The side-change rule
therefore contributes no independent information: the entire chain rests on
serve-side detection. They are reported once, not twice, so the chain is not
credited with a validation it did not earn.

Reported alongside coverage, per the two-number honesty rule.

    python scripts/evaluation/measure_serving_side.py --videos 96 97
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import sqlite3
from dataclasses import dataclass

import numpy as np
from scoreboard_ocr import DB_PATH, OUT_DIR, PROJECT_ROOT

SERVE_WINDOW = (-30, 90)  # frames around rally start, per the spike's §2 step 1
MATCH_TOLERANCE_S = 4.0  # scoreboard-operator lag after a rally ends
KMEANS_ITERS = 50


@dataclass
class GTRally:
    """A ground-truth rally joined to whichever detected rally covers it."""

    gt_index: int
    set_index: int
    end_time_s: float
    winner_col: str
    true_server_col: str | None = None  # winner of the previous GT rally, same set
    detected_index: int | None = None
    serve_y: float | None = None
    serve_cluster: int | None = None


def two_means_1d(values: np.ndarray) -> tuple[np.ndarray, tuple[float, float]]:
    """Deterministic 1-D 2-means. Returns (labels, centres) with centres sorted."""
    lo, hi = float(values.min()), float(values.max())
    c = np.array([lo + (hi - lo) / 4, hi - (hi - lo) / 4])
    labels = np.zeros(len(values), int)
    for _ in range(KMEANS_ITERS):
        labels = np.abs(values[:, None] - c[None, :]).argmin(axis=1)
        for k in (0, 1):
            if (labels == k).any():
                c[k] = values[labels == k].mean()
    order = np.argsort(c)
    remap = {int(old): new for new, old in enumerate(order)}
    return np.array([remap[int(l)] for l in labels]), (float(c[order[0]]), float(c[order[1]]))


def load_gt_rallies(video_id: int) -> list[dict]:
    path = OUT_DIR / f"video{video_id}_rallies.csv"
    if not path.exists():
        raise SystemExit(f"no OCR ground truth at {path}. Run `scoreboard_ocr.py scan` first.")
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["end_time_s"] = float(r["end_time_s"])
        r["set_index"] = int(r["set_index"])
        r["clean"] = r["clean"] == "True"
    return rows


def load_pipeline(video_id: int) -> tuple[list[dict], dict]:
    conn = sqlite3.connect(DB_PATH)
    try:
        row = conn.execute(
            "SELECT rallies_json, detections_json FROM videoanalytics WHERE video_id = ?",
            (video_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row or not row[0]:
        raise SystemExit(f"video {video_id} has no rallies_json")
    return json.loads(row[0]), json.loads(row[1])


def serve_y_for_rally(dets: dict, start_frame: int) -> float | None:
    """Highest-confidence serve detection with a bbox in the window around rally start."""
    best, best_conf = None, -1.0
    for f in range(start_frame + SERVE_WINDOW[0], start_frame + SERVE_WINDOW[1] + 1):
        for d in dets.get(str(f), ()):
            if d.get("class_name") != "serve" or not d.get("bbox"):
                continue
            if d["confidence"] > best_conf:
                b = d["bbox"]
                best_conf, best = d["confidence"], (b["y1"] + b["y2"]) / 2
    return best


def build(video_id: int) -> tuple[list[GTRally], dict, dict]:
    gt_rows = load_gt_rallies(video_id)
    detected, dets = load_pipeline(video_id)

    rallies = [
        GTRally(gt_index=i, set_index=r["set_index"], end_time_s=r["end_time_s"],
                winner_col=r["winner_side"])
        for i, r in enumerate(gt_rows) if r["clean"]
    ]

    # true server of rally k == winner of rally k-1, when both are in the same set.
    for prev, cur in itertools.pairwise(rallies):
        if prev.set_index == cur.set_index:
            cur.true_server_col = prev.winner_col

    # join: the detected rally whose span covers this GT rally's score change
    for r in rallies:
        cands = [
            d for d in detected
            if d["timestamp_start"] < r.end_time_s <= d["timestamp_end"] + MATCH_TOLERANCE_S
        ]
        if cands:
            best = min(cands, key=lambda d: abs(d["timestamp_end"] - r.end_time_s))
            r.detected_index = best["rally_index"]
            r.serve_y = serve_y_for_rally(dets, best["start_frame"])

    ys = np.array([r.serve_y for r in rallies if r.serve_y is not None], float)
    clusters: dict = {}
    if len(ys) >= 2:
        labels, centres = two_means_1d(ys)
        k = 0
        for r in rallies:
            if r.serve_y is not None:
                r.serve_cluster = int(labels[k])
                k += 1
        spread = float(ys.max() - ys.min())
        clusters = {
            "centres": [round(c, 1) for c in centres],
            "gap": round(centres[1] - centres[0], 1),
            "spread": round(spread, 1),
            "separation_ratio": round((centres[1] - centres[0]) / spread, 3) if spread else None,
            "n": len(ys),
        }
    return rallies, clusters, {"detected_rallies": len(detected), "gt_rows": len(gt_rows)}


def fit_binding(rallies: list[GTRally]) -> dict[int, dict[int, str]]:
    """Per set, bind each serve cluster to a score column by majority vote.

    One fitted bit per set — teams swap ends between sets so the binding must flip.
    Because it is fitted, the chance floor for serve-side accuracy is 50%, not 0%.
    Stated here rather than buried: this is the one place the measurement is not
    parameter-free.
    """
    binding: dict[int, dict[int, str]] = {}
    for s in sorted({r.set_index for r in rallies}):
        votes = {0: {"L": 0, "R": 0}, 1: {"L": 0, "R": 0}}
        for r in rallies:
            if r.set_index == s and r.serve_cluster is not None and r.true_server_col:
                votes[r.serve_cluster][r.true_server_col] += 1
        straight = votes[0]["L"] + votes[1]["R"]
        flipped = votes[0]["R"] + votes[1]["L"]
        binding[s] = {0: "L", 1: "R"} if straight >= flipped else {0: "R", 1: "L"}
    return binding


def evaluate(video_id: int) -> dict:
    rallies, clusters, meta = build(video_id)
    binding = fit_binding(rallies)
    by_index = {r.gt_index: r for r in rallies}

    # ── serve-side accuracy (== winner accuracy; see module docstring) ──
    scored = [r for r in rallies if r.serve_cluster is not None and r.true_server_col]
    correct = sum(1 for r in scored if binding[r.set_index][r.serve_cluster] == r.true_server_col)

    # ── winner resolution, stated in the chain's own terms ──
    # winner(k) is predicted from the serve side of rally k+1 (same set).
    resolved, winner_correct = 0, 0
    for r in rallies:
        nxt = by_index.get(r.gt_index + 1)
        if nxt is None or nxt.set_index != r.set_index or nxt.serve_cluster is None:
            continue
        resolved += 1
        winner_correct += binding[nxt.set_index][nxt.serve_cluster] == r.winner_col

    # sanity: ends should swap every set
    order = sorted(binding)
    flips = sum(1 for a, b in itertools.pairwise(order) if binding[a] != binding[b])

    n_gt = len(rallies)
    matched = sum(1 for r in rallies if r.detected_index is not None)
    with_serve = sum(1 for r in rallies if r.serve_cluster is not None)
    return {
        "video_id": video_id,
        "detected_rallies": meta["detected_rallies"],
        "gt_rallies": meta["gt_rows"],
        "gt_rallies_clean": n_gt,
        "over_segmentation": round(meta["detected_rallies"] / max(meta["gt_rows"], 1), 3),
        "serve_clusters": clusters,
        "binding_per_set": {str(k): v for k, v in binding.items()},
        "binding_flips_between_sets": f"{flips}/{max(len(order) - 1, 0)}",
        "coverage": {
            "gt_matched_to_a_detected_rally": matched,
            "gt_matched_pct": round(100 * matched / max(n_gt, 1), 1),
            "gt_with_serve_bbox": with_serve,
            "gt_with_serve_bbox_pct": round(100 * with_serve / max(n_gt, 1), 1),
            "winner_resolved": resolved,
            "winner_resolved_pct": round(100 * resolved / max(n_gt, 1), 1),
        },
        "accuracy": {
            "serve_side_n": len(scored),
            "serve_side_correct": correct,
            "serve_side_pct": round(100 * correct / max(len(scored), 1), 1),
            "winner_n": resolved,
            "winner_correct": winner_correct,
            "winner_pct": round(100 * winner_correct / max(resolved, 1), 1),
            "note": "winner == serve-side by algebra; not an independent validation",
        },
    }


def verdict(pct: float) -> str:
    if pct >= 85:
        return "BUILD as headline (>=85%)"
    if pct >= 70:
        return "BUILD with prominent confidence (70-85%)"
    return "PARK and pivot to court calibration (<70%)"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--videos", type=int, nargs="+", default=[96, 97])
    args = p.parse_args()

    results = [evaluate(v) for v in args.videos]
    for r in results:
        print(json.dumps(r, indent=1))

    n = sum(r["accuracy"]["winner_n"] for r in results)
    c = sum(r["accuracy"]["winner_correct"] for r in results)
    gt = sum(r["gt_rallies_clean"] for r in results)
    pct = 100 * c / max(n, 1)

    print("\n" + "=" * 74)
    print("AGGREGATE — the two numbers, never merged")
    print("=" * 74)
    for r in results:
        a, cov = r["accuracy"], r["coverage"]
        print(f"  video {r['video_id']}: winner/serve-side {a['winner_pct']:5.1f}% "
              f"(n={a['winner_n']:3d})  |  coverage {cov['winner_resolved_pct']:5.1f}% "
              f"of {r['gt_rallies_clean']:3d} GT rallies  |  "
              f"detected/true rallies = {r['over_segmentation']}")
    print(f"\n  LOGIC ACCURACY  (rally winner)      : {pct:.1f}%   (n={n})")
    print(f"  DETECTION COVERAGE (of GT rallies)  : {100 * n / max(gt, 1):.1f}%   ({n}/{gt})")
    print(f"\n  Pre-registered rule -> {verdict(pct)}")
    print("  (chance floor is 50%, not 0% — one binding bit per set is fitted)")

    out = OUT_DIR / "serving_side_accuracy.json"
    out.write_text(
        json.dumps(
            {
                "per_video": results,
                "aggregate": {
                    "winner_n": n, "winner_correct": c, "winner_pct": round(pct, 2),
                    "gt_rallies_clean": gt,
                    "coverage_pct": round(100 * n / max(gt, 1), 2),
                    "verdict": verdict(pct),
                    "caveats": [
                        "winner accuracy == serve-side accuracy by algebra",
                        "one cluster->column binding bit fitted per set; chance floor 50%",
                    ],
                },
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"\n  -> {out.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
