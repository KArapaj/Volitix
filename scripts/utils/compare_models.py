"""
Multi-model comparison: run N YOLO action models on a single video and
print a side-by-side per-class detection table.

Usage:
    python scripts/utils/compare_models.py <video_path>
"""
import sys
import cv2
from collections import defaultdict
from ultralytics import YOLO

MODELS = [
    "weights/action/weights/best.pt",
    "weights/action/weights/best_v1.pt",
    "weights/action/weights/best_v2.pt",
    "weights/action/weights/best_from_scratch.pt",
]

CONF_THRESHOLD  = 0.01   # low — we report at multiple thresholds
SAMPLE_EVERY_N  = 15     # every 15th frame ≈ 2 fps at 30fps
MAX_FRAMES      = 600    # ~5 min of sampled frames


def run_model(model_path: str, video_path: str) -> dict:
    model = YOLO(model_path)
    cap   = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")

    total  = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps    = cap.get(cv2.CAP_PROP_FPS) or 30.0
    print(f"  [{model_path.split('/')[-1]}] {total} frames @ {fps:.1f} fps — sampling every {SAMPLE_EVERY_N}th")

    detections = defaultdict(list)   # class → [conf, ...]
    frame_num  = 0
    processed  = 0

    while processed < MAX_FRAMES:
        ret, frame = cap.read()
        if not ret:
            break
        frame_num += 1
        if frame_num % SAMPLE_EVERY_N != 0:
            continue

        results = model(frame, conf=CONF_THRESHOLD, iou=0.45, verbose=False)
        for r in results:
            if r.boxes is not None:
                for box in r.boxes:
                    cls_name = model.names[int(box.cls[0])]
                    detections[cls_name].append(float(box.conf[0]))
        processed += 1

    cap.release()
    return {"names": list(model.names.values()), "detections": detections, "sampled": processed}


def count(confs, threshold):
    return sum(1 for c in confs if c >= threshold)


def main():
    if len(sys.argv) < 2:
        print("Usage: python compare_models.py <video_path>")
        sys.exit(1)

    video_path  = sys.argv[1]
    thresholds  = [0.50, 0.25, 0.10]
    model_names = [p.split("/")[-1] for p in MODELS]

    print(f"\nVideo: {video_path}")
    print("=" * 90)

    results = {}
    for mp in MODELS:
        print(f"\nRunning {mp.split('/')[-1]} ...")
        results[mp] = run_model(mp, video_path)

    # Collect all class names
    all_classes = []
    for r in results.values():
        for n in r["names"]:
            if n not in all_classes:
                all_classes.append(n)

    # ── Per-threshold tables ───────────────────────────────────────────────────
    for thr in thresholds:
        print(f"\n{'=' * 90}")
        print(f"  DETECTIONS >= conf {thr:.2f}   (out of ~{results[MODELS[0]]['sampled']} sampled frames)")
        print(f"{'=' * 90}")

        col_w = 18
        header = f"  {'class':10s}" + "".join(f"{n:>{col_w}s}" for n in model_names)
        print(header)
        print("  " + "-" * (10 + col_w * len(MODELS)))

        for cls in all_classes:
            row = f"  {cls:10s}"
            counts = []
            for mp in MODELS:
                confs = results[mp]["detections"].get(cls, [])
                n     = count(confs, thr)
                top   = max(confs) if confs else 0.0
                cell  = f"{n} (top {top:.2f})"
                row  += f"{cell:>{col_w}s}"
                counts.append(n)
            # Highlight winner
            if max(counts) > 0:
                row += "  ← best: " + model_names[counts.index(max(counts))]
            print(row)

    # ── Summary: pick winner per class at conf=0.25 ───────────────────────────
    print(f"\n{'=' * 90}")
    print("  WINNER SUMMARY  (most detections at conf >= 0.25)")
    print(f"{'=' * 90}")
    winner_tally = defaultdict(int)
    for cls in all_classes:
        counts = [count(results[mp]["detections"].get(cls, []), 0.25) for mp in MODELS]
        best_n = max(counts)
        if best_n == 0:
            print(f"  {cls:10s}: ALL MODELS — zero detections")
        else:
            winners = [model_names[i] for i, c in enumerate(counts) if c == best_n]
            print(f"  {cls:10s}: {', '.join(winners)}  ({best_n} detections)")
            for w in winners:
                winner_tally[w] += 1

    print(f"\n  Overall tallies: {dict(winner_tally)}")


if __name__ == "__main__":
    main()