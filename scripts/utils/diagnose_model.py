"""
Diagnostic script: Test YOLO action model across multiple videos.
Compares detection patterns to identify why certain classes aren't detected.
Runs with very low confidence (0.01) to see ALL detections including weak ones.
"""
import cv2
import os
from ultralytics import YOLO
from collections import defaultdict

# Config
MODEL_PATH = "weights/action/weights/best_from_scratch.pt"
CONF_THRESHOLD = 0.01  # Very low to see everything
SAMPLE_EVERY_N = 15    # Sample every 15th frame (~2 per second at 30fps)
MAX_FRAMES = 500       # Stop after processing this many sampled frames per video

# Golden bar: from the same YouTube channel (Volleyball Watchdog) as the training data
GOLDEN_BAR = "Video test 3.mp4"

# Test videos: different domains/camera angles
TEST_VIDEOS = [
    "Videotest.mp4",
    "Video Test 2.mp4",
    "USC (5) v BALL STATE _ MAR 14 _ 2025 NCAA _ MEN'S VOLLEYBALL _ TOP 10 - WEEK 9-1080.mp4",
]

VIDEOS = [GOLDEN_BAR] + TEST_VIDEOS


def analyze_video(model, video_path):
    """Run model on a video and return detection stats."""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"  SKIP: Could not open {video_path}")
        return None

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    duration = total_frames / fps if fps > 0 else 0

    print(f"\n  Video: {os.path.basename(video_path)}")
    print(f"  Frames: {total_frames} | FPS: {fps:.1f} | Duration: {duration:.1f}s")

    # Track detections per class
    detections = defaultdict(list)  # class_name -> [confidences]
    frames_with_detections = defaultdict(set)  # class_name -> {frame_numbers}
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
                    cls_id = int(box.cls[0])
                    conf = float(box.conf[0])
                    class_name = model.names[cls_id]
                    detections[class_name].append(conf)
                    frames_with_detections[class_name].add(frame_num)

        processed += 1
        if processed >= MAX_FRAMES:
            break

    cap.release()

    return {
        "total_frames": total_frames,
        "fps": fps,
        "duration": duration,
        "sampled": processed,
        "detections": detections,
        "frames_with_detections": frames_with_detections,
    }


def print_class_summary(stats, class_name):
    """Print detection summary for a single class."""
    confs = stats["detections"].get(class_name, [])
    frames = stats["frames_with_detections"].get(class_name, set())

    if not confs:
        print(f"    {class_name:10s}: NO DETECTIONS")
        return

    confs_sorted = sorted(confs, reverse=True)
    above_50 = sum(1 for c in confs if c >= 0.50)
    above_25 = sum(1 for c in confs if c >= 0.25)
    above_10 = sum(1 for c in confs if c >= 0.10)
    avg_conf = sum(confs) / len(confs)

    print(f"    {class_name:10s}: {len(confs):4d} total | "
          f">0.50: {above_50:3d} | >0.25: {above_25:3d} | >0.10: {above_10:3d} | "
          f"avg: {avg_conf:.3f} | top3: {[round(c, 3) for c in confs_sorted[:3]]} | "
          f"in {len(frames)} frames")


def main():
    print("=" * 80)
    print("YOLO ACTION MODEL DIAGNOSTIC")
    print("=" * 80)

    # Load model
    print(f"\nLoading model: {MODEL_PATH}")
    model = YOLO(MODEL_PATH)
    print(f"Classes: {model.names}")

    all_classes = list(model.names.values())
    all_results = {}

    # Analyze each video
    for video_path in VIDEOS:
        if not os.path.exists(video_path):
            print(f"\n  SKIP: {video_path} not found")
            continue

        stats = analyze_video(model, video_path)
        if stats:
            all_results[os.path.basename(video_path)] = stats

            print(f"  Results ({stats['sampled']} frames sampled):")
            for cls in all_classes:
                print_class_summary(stats, cls)

    # Cross-video comparison
    print("\n" + "=" * 80)
    print("CROSS-VIDEO COMPARISON")
    print("=" * 80)

    header = f"{'Class':12s}"
    for video_name in all_results:
        short_name = video_name[:20]
        header += f" | {short_name:>22s}"
    print(header)
    print("-" * len(header))

    for cls in all_classes:
        row = f"{cls:12s}"
        for video_name, stats in all_results.items():
            confs = stats["detections"].get(cls, [])
            above_25 = sum(1 for c in confs if c >= 0.25)
            if confs:
                top = max(confs)
                row += f" | {above_25:3d} det (top {top:.2f})   "
            else:
                row += f" |      --- NONE ---     "
        print(row)

    # Diagnosis
    print("\n" + "=" * 80)
    print("DIAGNOSIS")
    print("=" * 80)

    for cls in all_classes:
        if cls == "ball":
            continue  # Ball is always expected

        total_above_25 = 0
        total_any = 0
        for stats in all_results.values():
            confs = stats["detections"].get(cls, [])
            total_above_25 += sum(1 for c in confs if c >= 0.25)
            total_any += len(confs)

        if total_any == 0:
            print(f"  {cls}: INVISIBLE — model cannot recognize this action in ANY test video")
            print(f"    -> Training data likely has very different visual appearance for {cls}")
        elif total_above_25 == 0:
            print(f"  {cls}: VERY WEAK — {total_any} detections but none above 0.25 confidence")
            print(f"    -> Model sees something but isn't confident; camera angle/distance mismatch?")
        elif total_above_25 < 5:
            print(f"  {cls}: RARE — only {total_above_25} confident detections across all videos")
        else:
            print(f"  {cls}: OK — {total_above_25} confident detections")


if __name__ == "__main__":
    main()
