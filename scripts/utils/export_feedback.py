"""
Export human feedback as YOLO training data.

Reads DetectionFeedback records from the database, finds the corresponding
annotated snapshot frames, converts bounding boxes to YOLO format, and
exports as a training dataset.

- Confirmed detections: exported with original label
- Relabeled detections: exported with corrected label
- Rejected detections: skipped (false positives)

The output can be fed into merge_datasets.py + train_frozen_backbone.py
to close the active learning loop.

Usage:
  python export_feedback.py
"""
import json
import shutil
import yaml
import cv2
from pathlib import Path
from collections import defaultdict
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

# We need to import from the backend to access DB models
from src.vb_backend.core.config import settings
from src.vb_backend.models.models import DetectionFeedback, VideoAnalytics, Video

# === Configuration ===
OUTPUT_DIR = Path("data/feedback_labels")
TRAIN_SPLIT = 0.85

CLASS_NAMES = {0: "ball", 1: "block", 2: "receive", 3: "set", 4: "spike", 5: "serve"}
# Reverse mapping: name -> id
NAME_TO_ID = {v: k for k, v in CLASS_NAMES.items()}


def get_db_session():
    """Create a direct DB session (not via FastAPI dependency)."""
    db_uri = settings.get_db_uri()
    engine = create_engine(db_uri)
    return Session(engine)


def get_bbox_for_frame(analytics: VideoAnalytics, frame: int, action: str):
    """Find the bounding box for a specific action at a specific frame."""
    if not analytics.detections_json:
        return None

    frame_dets = analytics.detections_json.get(str(frame), [])
    for det in frame_dets:
        if det.get("class_name", "").lower() == action.lower():
            return det.get("bbox")
    return None


def main():
    print("=" * 60)
    print("EXPORT FEEDBACK AS YOLO TRAINING DATA")
    print("=" * 60)

    session = get_db_session()

    # Get all feedback records
    feedback_list = session.query(DetectionFeedback).all()
    if not feedback_list:
        print("No feedback records found. Review some detections first!")
        session.close()
        return

    print(f"Found {len(feedback_list)} feedback records")

    # Group by type
    by_type = defaultdict(list)
    for fb in feedback_list:
        by_type[fb.feedback_type].append(fb)

    print(f"  Confirmed: {len(by_type['confirm'])}")
    print(f"  Rejected:  {len(by_type['reject'])} (will be skipped)")
    print(f"  Relabeled: {len(by_type['relabel'])}")

    # Clean output
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)

    all_images = OUTPUT_DIR / "all" / "images"
    all_labels = OUTPUT_DIR / "all" / "labels"
    all_images.mkdir(parents=True, exist_ok=True)
    all_labels.mkdir(parents=True, exist_ok=True)

    exported = 0
    skipped = 0
    class_stats = defaultdict(int)

    for fb in feedback_list:
        # Skip rejected detections
        if fb.feedback_type == "reject":
            skipped += 1
            continue

        # Get the video analytics for bbox data
        analytics = session.query(VideoAnalytics).filter(
            VideoAnalytics.video_id == fb.video_id
        ).first()
        if not analytics:
            print(f"  Warning: No analytics for video {fb.video_id}, skipping")
            skipped += 1
            continue

        video = session.query(Video).filter(Video.id == fb.video_id).first()
        if not video:
            skipped += 1
            continue

        # Determine the correct action label
        if fb.feedback_type == "relabel" and fb.corrected_action:
            action = fb.corrected_action.lower()
        else:
            action = fb.original_action.lower()

        class_id = NAME_TO_ID.get(action)
        if class_id is None:
            print(f"  Warning: Unknown action '{action}', skipping")
            skipped += 1
            continue

        # Find bounding box from detections_json
        bbox = get_bbox_for_frame(analytics, fb.frame, fb.original_action)
        if not bbox:
            print(f"  Warning: No bbox for frame {fb.frame} in video {fb.video_id}, skipping")
            skipped += 1
            continue

        # Try to use the snapshot image (already saved during processing)
        snapshot_path = Path("uploads/snapshots") / str(fb.video_id) / f"frame_{fb.frame}.jpg"

        if not snapshot_path.exists():
            print(f"  Warning: No snapshot for frame {fb.frame}, skipping")
            skipped += 1
            continue

        # Read snapshot to get dimensions (snapshots have bounding boxes drawn,
        # but we need the raw frame for training — extract from video if available)
        # For now, we'll use a clean frame from the video if possible
        frame_img = None
        if video.path and Path(video.path).exists():
            cap = cv2.VideoCapture(video.path)
            cap.set(cv2.CAP_PROP_POS_FRAMES, fb.frame)
            ret, frame_img = cap.read()
            cap.release()

        if frame_img is None:
            # Fallback: snapshot has boxes drawn, but it's still usable data
            frame_img = cv2.imread(str(snapshot_path))

        if frame_img is None:
            skipped += 1
            continue

        height, width = frame_img.shape[:2]

        # Convert bbox to YOLO normalized format
        x1, y1, x2, y2 = bbox["x1"], bbox["y1"], bbox["x2"], bbox["y2"]
        cx = ((x1 + x2) / 2) / width
        cy = ((y1 + y2) / 2) / height
        bw = (x2 - x1) / width
        bh = (y2 - y1) / height

        # Clamp to [0, 1]
        cx = max(0, min(1, cx))
        cy = max(0, min(1, cy))
        bw = max(0, min(1, bw))
        bh = max(0, min(1, bh))

        # Save
        fname = f"v{fb.video_id}_frame{fb.frame:06d}"
        img_path = all_images / f"{fname}.jpg"
        lbl_path = all_labels / f"{fname}.txt"

        cv2.imwrite(str(img_path), frame_img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        lbl_path.write_text(f"{class_id} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}\n")

        class_stats[action] += 1
        exported += 1

    session.close()

    if exported == 0:
        print("\nNo frames exported! Make sure you have confirmed or relabeled detections.")
        return

    # Split into train/valid
    import random
    all_imgs = sorted(all_images.glob("*.jpg"))
    random.shuffle(all_imgs)
    split_idx = int(len(all_imgs) * TRAIN_SPLIT)

    for split_name, img_list in [("train", all_imgs[:split_idx]), ("valid", all_imgs[split_idx:])]:
        img_dir = OUTPUT_DIR / split_name / "images"
        lbl_dir = OUTPUT_DIR / split_name / "labels"
        img_dir.mkdir(parents=True, exist_ok=True)
        lbl_dir.mkdir(parents=True, exist_ok=True)

        for img_path in img_list:
            img_path.rename(img_dir / img_path.name)
            lbl_src = all_labels / img_path.with_suffix(".txt").name
            if lbl_src.exists():
                lbl_src.rename(lbl_dir / lbl_src.name)

    # Clean temp
    shutil.rmtree(OUTPUT_DIR / "all", ignore_errors=True)

    # Write data.yaml
    data_yaml = {
        "path": str(OUTPUT_DIR.resolve()),
        "train": "train/images",
        "val": "valid/images",
        "nc": 6,
        "names": CLASS_NAMES,
    }
    yaml_path = OUTPUT_DIR / "data.yaml"
    with open(yaml_path, "w") as f:
        yaml.dump(data_yaml, f, default_flow_style=False, sort_keys=False)

    # Summary
    print(f"\n{'=' * 60}")
    print("EXPORT COMPLETE!")
    print(f"{'=' * 60}")
    print(f"  Exported: {exported} frames")
    print(f"  Skipped:  {skipped} (rejected or missing data)")
    print(f"  Train:    {split_idx} images")
    print(f"  Valid:    {exported - split_idx} images")
    print(f"\n  Class distribution:")
    for cls_name, count in sorted(class_stats.items()):
        print(f"    {cls_name}: {count}")
    print(f"\n  Output: {OUTPUT_DIR.resolve()}")
    print(f"\nNext steps:")
    print(f"  1. Add 'feedback_labels' to merge_datasets.py DATASETS list")
    print(f"  2. python merge_datasets.py")
    print(f"  3. python train_frozen_backbone.py")


if __name__ == "__main__":
    main()
