"""
Ground Truth Event-Level Evaluation for Volleyball Action Detection.

Computes Precision, Recall, F1, and mAP by comparing the system's timeline
output against manually annotated ground truth events.

ANNOTATION FORMAT (ground truth CSV):
    timestamp_sec, class, [notes]
    12.50, spike, team A attack
    14.20, block, team B double block
    18.00, serve, team B serves

    Classes: spike, block, receive, set, serve
    Timestamps: decimal seconds from video start (e.g. 12.50)

USAGE:
    # Step 1 — generate a template from system output (edit this to create GT)
    python scripts/utils/evaluate_model.py --video_id 3 --generate_template evaluation/video3_gt.csv

    # Step 2 — watch the video, correct the template:
    #   - Delete false positive rows
    #   - Add rows for missed events
    #   - Fix wrong class labels

    # Step 3 — run evaluation
    python scripts/utils/evaluate_model.py --video_id 3 --ground_truth evaluation/video3_gt.csv

    # Optional — save results to JSON
    python scripts/utils/evaluate_model.py --video_id 3 --ground_truth evaluation/video3_gt.csv --output evaluation/results/video3.json

    # Optional — compare multiple videos (run separately, results are in JSON)
    python scripts/utils/evaluate_model.py --video_id 4 --ground_truth evaluation/video4_gt.csv --output evaluation/results/video4.json

HOW MATCHING WORKS:
    - For each ground truth event, the script looks for a system prediction of
      the same class within ±MATCH_TOLERANCE_SEC (default 1.5 seconds).
    - Predictions are matched greedily in order of confidence (highest first).
    - Unmatched predictions → False Positives.
    - Unmatched GT events → False Negatives.
    - mAP is computed via 11-point interpolated precision-recall curve per class.
"""

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

# Add project root so we can import from src/
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.vb_backend.core.config import settings
from src.vb_backend.models.models import Video, VideoAnalytics

# ---------------------------------------------------------------------------
# Constants — must match analytics.py
# ---------------------------------------------------------------------------
MATCH_TOLERANCE_SEC = 1.5   # seconds; predictions within this window count as a match

CLASSES = ["spike", "block", "receive", "set", "serve"]

TIMELINE_COOLDOWN_FRAMES: dict[str, int] = {
    "serve":   150,
    "spike":    45,
    "block":    45,
    "receive":  45,
    "set":      45,
}

PER_CLASS_MIN_CONFIDENCE: dict[str, float] = {
    "spike":   0.55,
    "block":   0.65,
    "receive": 0.50,
    "set":     0.50,
    "serve":   0.50,
}


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db_session() -> Session:
    engine = create_engine(settings.get_db_uri())
    return Session(engine)


def get_video_fps(video_id: int, session: Session) -> float:
    video = session.query(Video).filter(Video.id == video_id).first()
    if video and video.fps and video.fps > 0:
        return float(video.fps)
    return 30.0


# ---------------------------------------------------------------------------
# Ground truth loading
# ---------------------------------------------------------------------------

def load_ground_truth(csv_path: Path) -> dict[str, list[float]]:
    """
    Load ground truth from CSV.

    Returns dict mapping class_name -> sorted list of timestamps (seconds).
    Accepts both 'timestamp_sec' and 'timestamp' as the time column name.
    """
    gt: dict[str, list[float]] = defaultdict(list)
    unknown_classes: set[str] = set()

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        # Normalise header names to lowercase+stripped
        for row in reader:
            row = {k.strip().lower(): v.strip() for k, v in row.items()}
            cls = row.get("class", row.get("class_name", "")).lower()
            ts_str = row.get("timestamp_sec", row.get("timestamp", ""))

            if not cls or not ts_str:
                continue
            if cls not in CLASSES:
                unknown_classes.add(cls)
                continue
            try:
                gt[cls].append(float(ts_str))
            except ValueError:
                print(f"  Warning: Invalid timestamp '{ts_str}' — skipping row")

    for cls in gt:
        gt[cls].sort()

    if unknown_classes:
        print(f"  Warning: Unknown classes in GT (ignored): {unknown_classes}")

    return dict(gt)


# ---------------------------------------------------------------------------
# System predictions (mirrors analytics.py timeline logic)
# ---------------------------------------------------------------------------

def get_system_predictions(
    video_id: int,
    session: Session,
) -> dict[str, list[tuple[float, float]]]:
    """
    Extract system predictions from DB using the same dedup logic as the
    timeline endpoint in analytics.py.

    Returns dict mapping class_name -> list of (timestamp_sec, confidence).
    """
    analytics = session.query(VideoAnalytics).filter(
        VideoAnalytics.video_id == video_id
    ).first()
    if not analytics:
        print(f"Error: No analytics found for video_id={video_id}. "
              "Make sure the video has been processed.")
        sys.exit(1)

    fps = get_video_fps(video_id, session)
    predictions: dict[str, list[tuple[float, float]]] = defaultdict(list)

    non_serve_classes = {"spike", "block", "receive", "set"}

    # --- Non-serve actions from YOLO detections ---
    if analytics.detections_json:
        last_action_frame: dict[str, int] = {}
        sorted_frames = sorted(analytics.detections_json.items(), key=lambda x: int(x[0]))

        for frame_str, detections in sorted_frames:
            frame_num = int(frame_str)
            timestamp = frame_num / fps

            for det in detections:
                class_name = det.get("class_name", "").lower()
                confidence = det.get("confidence", 0)
                min_conf = PER_CLASS_MIN_CONFIDENCE.get(class_name, 0.50)

                if class_name not in non_serve_classes or confidence < min_conf:
                    continue

                cooldown = TIMELINE_COOLDOWN_FRAMES.get(class_name, 45)
                last_frame = last_action_frame.get(class_name, -cooldown - 1)
                if frame_num - last_frame > cooldown:
                    predictions[class_name].append((timestamp, confidence))
                    last_action_frame[class_name] = frame_num

    # --- Serves from VideoMAE service segments ---
    if analytics.game_segments_json:
        dismissed_starts: set[int] = set()
        if analytics.cross_validation_json:
            for flag in analytics.cross_validation_json:
                if flag.get("user_override") == "dismissed":
                    dismissed_starts.add(flag.get("segment_start_frame"))

        for seg in analytics.game_segments_json:
            if seg.get("game_state") != "service":
                continue
            seg_start = seg.get("start_frame", 0)
            if seg_start in dismissed_starts:
                continue

            # Use the segment's VideoMAE confidence as the base score;
            # upgrade to YOLO serve confidence if a serve was found inside.
            best_conf = float(seg.get("confidence", 0.7))
            if analytics.detections_json:
                seg_end = seg.get("end_frame", seg_start)
                for frame_str, dets in analytics.detections_json.items():
                    fn = int(frame_str)
                    if seg_start <= fn <= seg_end:
                        for d in dets:
                            if d.get("class_name", "").lower() == "serve":
                                c = float(d.get("confidence", 0))
                                if c > best_conf:
                                    best_conf = c

            anchor_frame = seg_start + min(30, seg.get("end_frame", seg_start) - seg_start)
            timestamp = anchor_frame / fps
            predictions["serve"].append((timestamp, best_conf))

    return dict(predictions)


# ---------------------------------------------------------------------------
# Template generation
# ---------------------------------------------------------------------------

def generate_template(video_id: int, output_path: Path, session: Session) -> None:
    """
    Write a CSV template populated with the system's predictions.

    The user edits this file to produce the ground truth:
      - Delete false positive rows
      - Add rows for missed events (FN)
      - Fix wrong class labels
    """
    predictions = get_system_predictions(video_id, session)

    # Flatten and sort by timestamp
    all_events: list[tuple[float, str, float]] = []
    for cls, events in predictions.items():
        for ts, conf in events:
            all_events.append((ts, cls, conf))
    all_events.sort(key=lambda x: x[0])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp_sec", "class", "confidence_system", "notes"])
        for ts, cls, conf in all_events:
            mm = int(ts // 60)
            ss = ts % 60
            writer.writerow([f"{ts:.2f}", cls, f"{conf:.3f}", f"→ {mm}:{ss:05.2f}"])

    print(f"\nTemplate written: {output_path}")
    print(f"  {len(all_events)} events from system predictions")
    for cls in CLASSES:
        count = sum(1 for _, c, _ in all_events if c == cls)
        if count:
            print(f"    {cls}: {count}")

    print(f"""
NEXT STEPS:
  1. Open the video in VLC or the browser at /api/analytics/{video_id}/video-url
  2. Open the template CSV in a spreadsheet or text editor
  3. For each row — seek to the timestamp and verify:
       ✓ Correct detection → keep the row
       ✗ False positive   → DELETE the row
       ~ Wrong class       → fix the 'class' column
  4. After reviewing all rows, watch the full video for MISSED events.
       Add a new row (timestamp_sec, class) for each missed action.
  5. Save the file. The 'confidence_system' column is ignored.
  6. Run:
       python scripts/utils/evaluate_model.py \\
           --video_id {video_id} \\
           --ground_truth {output_path}

See evaluation/annotation_guide.md for action class definitions.
""")


# ---------------------------------------------------------------------------
# Matching and metrics
# ---------------------------------------------------------------------------

def match_events(
    gt_timestamps: list[float],
    pred_events: list[tuple[float, float]],
    tolerance: float,
) -> tuple[int, int, int, list[tuple], list[tuple]]:
    """
    Greedily match predictions to GT events (highest-confidence predictions first).

    Returns:
        tp, fp, fn,
        matched_pairs  [(pred_ts, pred_conf, gt_ts), ...],
        false_positives [(pred_ts, pred_conf), ...]
    """
    sorted_preds = sorted(pred_events, key=lambda x: -x[1])  # descending conf
    matched_gt: set[int] = set()
    matched_pairs: list[tuple] = []
    false_positives: list[tuple] = []

    for pred_ts, pred_conf in sorted_preds:
        best_idx, best_dist = None, float("inf")
        for i, gt_ts in enumerate(gt_timestamps):
            if i in matched_gt:
                continue
            dist = abs(pred_ts - gt_ts)
            if dist <= tolerance and dist < best_dist:
                best_dist = dist
                best_idx = i

        if best_idx is not None:
            matched_gt.add(best_idx)
            matched_pairs.append((pred_ts, pred_conf, gt_timestamps[best_idx]))
        else:
            false_positives.append((pred_ts, pred_conf))

    tp = len(matched_pairs)
    fp = len(false_positives)
    fn = len(gt_timestamps) - len(matched_gt)
    return tp, fp, fn, matched_pairs, false_positives


def compute_ap(
    gt_timestamps: list[float],
    pred_events: list[tuple[float, float]],
    tolerance: float,
) -> float:
    """
    Compute Average Precision via 11-point interpolated PR curve.
    Matches the VOC 2010 mAP style commonly used in detection papers.
    """
    if not gt_timestamps or not pred_events:
        return 0.0

    sorted_preds = sorted(pred_events, key=lambda x: -x[1])
    matched_gt: set[int] = set()
    precisions: list[float] = []
    recalls: list[float] = []

    for i, (pred_ts, _) in enumerate(sorted_preds):
        best_idx, best_dist = None, float("inf")
        for j, gt_ts in enumerate(gt_timestamps):
            if j in matched_gt:
                continue
            dist = abs(pred_ts - gt_ts)
            if dist <= tolerance and dist < best_dist:
                best_dist = dist
                best_idx = j

        if best_idx is not None:
            matched_gt.add(best_idx)

        tp_so_far = len(matched_gt)
        fp_so_far = (i + 1) - tp_so_far
        precisions.append(tp_so_far / (tp_so_far + fp_so_far))
        recalls.append(tp_so_far / len(gt_timestamps))

    # 11-point interpolation
    ap = 0.0
    for recall_thresh in (r / 10 for r in range(11)):
        max_p = max(
            (p for r, p in zip(recalls, precisions) if r >= recall_thresh),
            default=0.0,
        )
        ap += max_p / 11
    return ap


# ---------------------------------------------------------------------------
# Evaluation report
# ---------------------------------------------------------------------------

def evaluate(
    ground_truth: dict[str, list[float]],
    predictions: dict[str, list[tuple[float, float]]],
    tolerance: float,
) -> dict:
    """Run evaluation and print a formatted table. Returns result dict."""
    print(f"\n{'=' * 74}")
    print(f"  EVALUATION RESULTS   (matching tolerance: ±{tolerance}s)")
    print(f"{'=' * 74}")
    header = f"{'Class':<10} {'GT':>5} {'Pred':>5} {'TP':>5} {'FP':>5} {'FN':>5}  {'Prec':>7} {'Recall':>7} {'F1':>7} {'AP':>7}"
    print(f"\n{header}")
    print("-" * 74)

    results: dict = {}
    all_tp = all_fp = all_fn = 0
    ap_scores: list[float] = []

    for cls in CLASSES:
        gt_ts = sorted(ground_truth.get(cls, []))
        preds = predictions.get(cls, [])

        if not gt_ts and not preds:
            continue

        tp, fp, fn, matched, false_pos = match_events(gt_ts, preds, tolerance)
        ap = compute_ap(gt_ts, preds, tolerance)

        prec   = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1     = 2 * prec * recall / (prec + recall) if (prec + recall) > 0 else 0.0

        print(
            f"{cls:<10} {len(gt_ts):>5} {len(preds):>5} {tp:>5} {fp:>5} {fn:>5}"
            f"  {prec:>6.1%} {recall:>6.1%} {f1:>6.1%} {ap:>6.1%}"
        )

        # Show missed events and false positives
        matched_gt_times = {m[2] for m in matched}
        for gt_ts_val in sorted(gt_ts):
            if not any(abs(gt_ts_val - m) <= tolerance for m in matched_gt_times):
                mm, ss = int(gt_ts_val // 60), gt_ts_val % 60
                print(f"  ↳ MISSED {cls} at {mm}:{ss:05.2f}")
        for pred_ts, pred_conf in sorted(false_pos, key=lambda x: x[0]):
            mm, ss = int(pred_ts // 60), pred_ts % 60
            print(f"  ↳ FALSE POSITIVE {cls} at {mm}:{ss:05.2f}  (conf={pred_conf:.2f})")

        all_tp += tp
        all_fp += fp
        all_fn += fn
        ap_scores.append(ap)

        results[cls] = {
            "gt_count":  len(gt_ts),
            "pred_count": len(preds),
            "tp": tp, "fp": fp, "fn": fn,
            "precision": round(prec,   4),
            "recall":    round(recall, 4),
            "f1":        round(f1,     4),
            "ap":        round(ap,     4),
        }

    # Overall summary
    overall_prec   = all_tp / (all_tp + all_fp) if (all_tp + all_fp) > 0 else 0.0
    overall_recall = all_tp / (all_tp + all_fn) if (all_tp + all_fn) > 0 else 0.0
    overall_f1     = (2 * overall_prec * overall_recall / (overall_prec + overall_recall)
                      if (overall_prec + overall_recall) > 0 else 0.0)
    map_score      = sum(ap_scores) / len(ap_scores) if ap_scores else 0.0

    print("-" * 74)
    print(
        f"{'OVERALL':<10} {all_tp + all_fn:>5} {all_tp + all_fp:>5} {all_tp:>5} {all_fp:>5} {all_fn:>5}"
        f"  {overall_prec:>6.1%} {overall_recall:>6.1%} {overall_f1:>6.1%}"
    )
    print(f"\n  mAP (mean Average Precision): {map_score:.1%}")
    print(f"{'=' * 74}")

    results["_overall"] = {
        "tp": all_tp, "fp": all_fp, "fn": all_fn,
        "precision":      round(overall_prec,   4),
        "recall":         round(overall_recall, 4),
        "f1":             round(overall_f1,     4),
        "mAP":            round(map_score,      4),
        "tolerance_sec":  tolerance,
    }
    return results


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate volleyball action detection against ground truth.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--video_id", type=int, required=True,
                        help="Video ID in the database")
    parser.add_argument("--ground_truth", type=Path,
                        help="Path to ground truth CSV (annotated by you)")
    parser.add_argument("--generate_template", type=Path, metavar="OUTPUT_CSV",
                        help="Generate a template CSV from system predictions")
    parser.add_argument("--tolerance", type=float, default=MATCH_TOLERANCE_SEC,
                        help=f"Match window in seconds (default {MATCH_TOLERANCE_SEC})")
    parser.add_argument("--output", type=Path,
                        help="Save evaluation results to a JSON file")
    args = parser.parse_args()

    session = get_db_session()

    if args.generate_template:
        generate_template(args.video_id, args.generate_template, session)
        session.close()
        return

    if not args.ground_truth:
        parser.error("Provide --ground_truth <csv> or --generate_template <csv>")

    if not args.ground_truth.exists():
        print(f"Error: Ground truth file not found: {args.ground_truth}")
        sys.exit(1)

    # Load ground truth
    print(f"\nLoading ground truth:  {args.ground_truth}")
    gt = load_ground_truth(args.ground_truth)
    total_gt = sum(len(v) for v in gt.values())
    print(f"  {total_gt} events")
    for cls in CLASSES:
        if cls in gt:
            print(f"    {cls}: {len(gt[cls])}")

    # Load system predictions
    print(f"\nLoading system predictions for video_id={args.video_id}")
    preds = get_system_predictions(args.video_id, session)
    total_preds = sum(len(v) for v in preds.values())
    print(f"  {total_preds} predictions")
    for cls in CLASSES:
        if cls in preds:
            print(f"    {cls}: {len(preds[cls])}")

    # Run evaluation
    results = evaluate(gt, preds, args.tolerance)

    # Optionally save
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)
        print(f"\nResults saved: {args.output}")

    session.close()


if __name__ == "__main__":
    main()
