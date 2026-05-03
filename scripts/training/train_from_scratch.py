"""
Train YOLO from scratch on combined VolleyVision + pseudo-labels dataset.

Starts from a COCO-pretrained YOLOv8n and trains all layers on the merged
dataset (14k+ images). This builds a new model with diverse training data
rather than adapting the existing single-source model.

Prerequisites:
  1. Run prepare_volleyvision_dataset.py
  2. Run merge_datasets.py (combines VolleyVision + pseudo-labels)

Usage:
  python train_from_scratch.py
"""
from ultralytics import YOLO

# === Configuration ===
BASE_MODEL = "yolov8n.pt"  # COCO-pretrained YOLOv8n (downloads automatically)
DATASET_YAML = "data/merged_dataset/data.yaml"

# Training settings
EPOCHS = 100
BATCH = 16              # Adjust if OOM (try 8)
IMGSZ = 640
LR0 = 0.01             # Default YOLOv8 LR for full training
LRF = 0.01             # Final LR factor
DEVICE = "0"            # GPU 0 (RTX 4060)
WORKERS = 4
PROJECT = "runs/from_scratch"
NAME = "action_scratch_v1"

# Augmentation — stronger since training from scratch
MOSAIC = 1.0
MIXUP = 0.15
DEGREES = 10.0
SCALE = 0.5
FLIPLR = 0.5
HSV_H = 0.015
HSV_S = 0.7
HSV_V = 0.4


def main():
    print("=" * 60)
    print("TRAINING FROM SCRATCH — YOLOV8N + MERGED DATASET")
    print("=" * 60)
    print(f"Base model: {BASE_MODEL} (COCO-pretrained)")
    print(f"Dataset: {DATASET_YAML}")
    print(f"Epochs: {EPOCHS} | Batch: {BATCH} | LR: {LR0}")
    print(f"Device: cuda:{DEVICE}")
    print("=" * 60)

    # Load COCO-pretrained model
    model = YOLO(BASE_MODEL)

    # Train on merged dataset
    results = model.train(
        data=DATASET_YAML,
        epochs=EPOCHS,
        batch=BATCH,
        imgsz=IMGSZ,
        lr0=LR0,
        lrf=LRF,
        device=DEVICE,
        workers=WORKERS,
        project=PROJECT,
        name=NAME,
        # Augmentation
        mosaic=MOSAIC,
        mixup=MIXUP,
        degrees=DEGREES,
        scale=SCALE,
        fliplr=FLIPLR,
        hsv_h=HSV_H,
        hsv_s=HSV_S,
        hsv_v=HSV_V,
        # Training settings
        patience=20,       # More patience — larger dataset needs more epochs
        save=True,
        save_period=10,
        val=True,
        plots=True,
        verbose=True,
        resume=False,
    )

    print(f"\n{'=' * 60}")
    print("FROM-SCRATCH TRAINING COMPLETE!")
    print(f"{'=' * 60}")
    print(f"Best weights: {PROJECT}/{NAME}/weights/best.pt")
    print(f"Results: {PROJECT}/{NAME}/")
    print(f"\nNext steps:")
    print(f"  1. Compare with frozen backbone model:")
    print(f"     python diagnose_model.py  (update MODEL_PATH first)")
    print(f"  2. If better, copy to production:")
    print(f"     cp {PROJECT}/{NAME}/weights/best.pt weights/action/weights/best.pt")


if __name__ == "__main__":
    main()
