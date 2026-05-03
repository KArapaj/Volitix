"""
Compare V1 vs V2 models on unseen real-world videos.

Runs both models on the same videos and prints a side-by-side detection
summary per class at production confidence (0.25).

Usage:
  python scripts/utils/compare_on_videos.py
"""
import cv2
import os
from ultralytics import YOLO
from collections import defaultdict
from pathlib import Path

# === Configuration ===
MODEL_V1 = "weights/action/weights/best_v1.pt"
MODEL_V2 = "weights/action/weights/best_v2.pt"

CONF_THRESHOLD = 0.25   # production confidence — same as video_processor.py
SAMPLE_EVERY_N = 15     # every 15th frame (~2/sec at 30fps)
MAX_FRAMES     = 600    # max sampled frames per video (~5 mins of footage)

# Unseen videos — NOT from VolleyballWatchdog or krizo3824 channels
TEST_VIDEOS = [
    "All_videos/CHINA v INDONESIA.mp4",
    "All_videos/Perth VC vs Gentlemen _ Scottish volleyball league-1080p.mp4",
    "All_videos/UEL 1 VS Northumbria Men's Volleyball - BUCS Quarterfinals-1080p-EN.mp4",
    "All_videos/UEL VS CITY Set 2 2025-1080p-HI.mp4",
    "All_videos/One of The Craziest Matches in Volleyball History (HD)-1080p-EN.mp4",
]

CLASS_NAMES = ["ball", "block", "receive", "set", "spike", "serve"]


def analyze_video(model, video_path):
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return None

    detections = defaultdict(list)
    frame_num = 0
    processed = 0

    while True:
        ret, frame = cap.read()
        if not ret:
            break
        frame_num += 1
        if frame_num % SAMPLE_EVERY_N != 0:
            continue

        results = model(frame, conf=CONF_THRESHOLD, iou=0.45, verbose=False)
        for result in results:
            if result.boxes is not None:
                for box in result.boxes:
                    cls_name = model.names[int(box.cls[0])]
                    detections[cls_name].append(float(box.conf[0]))

        processed += 1
        if processed >= MAX_FRAMES:
            break

    cap.release()
    return detections, processed


def main():
    print("=" * 70)
    print("REAL-WORLD COMPARISON: V1 vs V2 on Unseen Videos")
    print("=" * 70)
    print(f"Confidence threshold : {CONF_THRESHOLD}")
    print(f"Models: {MODEL_V1}")
    print(f"        {MODEL_V2}")

    model_v1 = YOLO(MODEL_V1)
    model_v2 = YOLO(MODEL_V2)

    # Aggregate totals across all videos
    total_v1 = defaultdict(int)
    total_v2 = defaultdict(int)
    videos_run = 0

    for video_path in TEST_VIDEOS:
        if not os.path.exists(video_path):
            print(f"\n  SKIP (not found): {video_path}")
            continue

        name = Path(video_path).stem[:45]
        print(f"\n{'─' * 70}")
        print(f"Video: {name}")
        print(f"{'─' * 70}")

        r1, n1 = analyze_video(model_v1, video_path)
        r2, n2 = analyze_video(model_v2, video_path)
        videos_run += 1

        print(f"{'Class':<12s} {'V1 det':>8s} {'V1 avg':>8s} | {'V2 det':>8s} {'V2 avg':>8s}  {'Winner':>8s}")
        print("-" * 62)

        for cls in CLASS_NAMES:
            c1 = r1.get(cls, [])
            c2 = r2.get(cls, [])
            avg1 = sum(c1) / len(c1) if c1 else 0
            avg2 = sum(c2) / len(c2) if c2 else 0
            total_v1[cls] += len(c1)
            total_v2[cls] += len(c2)

            if len(c2) > len(c1) * 1.2:
                winner = "V2 ▲"
            elif len(c1) > len(c2) * 1.2:
                winner = "V1 ▲"
            else:
                winner = "~tie"

            print(f"{cls:<12s} {len(c1):>8d} {avg1:>8.3f} | {len(c2):>8d} {avg2:>8.3f}  {winner:>8s}")

        print(f"  (sampled {n1} frames per model)")

    if videos_run == 0:
        print("\nNo test videos found. Update TEST_VIDEOS paths in the script.")
        return

    # ── Grand totals ──────────────────────────────────────────
    print(f"\n{'=' * 70}")
    print(f"TOTALS ACROSS {videos_run} VIDEOS")
    print(f"{'=' * 70}")
    print(f"{'Class':<12s} {'V1 total':>10s} {'V2 total':>10s} {'Delta':>10s}")
    print("-" * 44)

    v2_wins = 0
    v1_wins = 0
    for cls in CLASS_NAMES:
        d1, d2 = total_v1[cls], total_v2[cls]
        delta = d2 - d1
        arrow = "▲" if delta > 0 else ("▼" if delta < 0 else " ")
        print(f"{cls:<12s} {d1:>10d} {d2:>10d} {arrow}{abs(delta):>9d}")
        if d2 > d1 * 1.1:
            v2_wins += 1
        elif d1 > d2 * 1.1:
            v1_wins += 1

    print(f"\n  V2 detected more in {v2_wins}/6 classes")
    print(f"  V1 detected more in {v1_wins}/6 classes")
    print()
    if v2_wins > v1_wins:
        print("  → V2 detects more actions on real-world footage. Promote to production:")
        print("    copy weights/action/weights/best_v2.pt")
        print("         weights/action/weights/best.pt")
    elif v1_wins > v2_wins:
        print("  → V1 still stronger on real-world footage. Keep V1 in production.")
    else:
        print("  → Mixed results. Check per-class delta above and decide based on priority classes.")


if __name__ == "__main__":
    main()
