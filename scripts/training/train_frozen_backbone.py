"""
Frozen backbone fine-tuning: Train YOLO with backbone layers frozen.

Freezes the first N layers (backbone/feature extractor) so the model preserves
its learned visual representations while only updating the detection head to
adapt to new data. This prevents catastrophic forgetting.

Prerequisites:
  1. Run pseudo_label.py to generate pseudo-labels
  2. Run merge_datasets.py to combine datasets
  OR use any single YOLO dataset by changing DATASET_YAML

Usage:
  python train_frozen_backbone.py
"""
from ultralytics import YOLO

# === Configuration ===
EXISTING_WEIGHTS = "weights/action/weights/best.pt"
DATASET_YAML = "data/pseudo_labels/data.yaml"  # 330 pseudo-labeled frames only

# Frozen backbone settings
FREEZE_LAYERS = 10     # Freeze first 10 layers (YOLOv8n backbone)
EPOCHS = 30            # Fewer epochs — head-only converges faster
BATCH = 16             # Adjust if OOM (try 8)
IMGSZ = 640
LR0 = 0.005           # Moderate LR — higher than full fine-tune since only head trains
LRF = 0.01            # Final LR factor
DEVICE = "0"           # GPU 0 (RTX 4060)
WORKERS = 4
PROJECT = "runs/frozen_backbone"
NAME = "action_frozen_v1"

# Augmentation
MOSAIC = 0.5
MIXUP = 0.1
DEGREES = 10.0
SCALE = 0.3


def main():
    print("=" * 60)
    print("FROZEN BACKBONE FINE-TUNING")
    print("=" * 60)
    print(f"Starting from: {EXISTING_WEIGHTS}")
    print(f"Dataset: {DATASET_YAML}")
    print(f"Frozen layers: {FREEZE_LAYERS} (backbone)")
    print(f"Epochs: {EPOCHS} | Batch: {BATCH} | LR: {LR0}")
    print(f"Device: cuda:{DEVICE}")
    print("=" * 60)

    # Load existing model
    model = YOLO(EXISTING_WEIGHTS)
    print(f"Model classes: {model.names}")

    # Show which layers will be frozen
    print(f"\nFreezing first {FREEZE_LAYERS} layers (backbone):")
    for i, (name, param) in enumerate(model.model.named_parameters()):
        if i < 50:  # Just show first few
            frozen = i < FREEZE_LAYERS * 3  # Approximate
            status = "FROZEN" if frozen else "TRAINABLE"
            if i < 10 or not frozen:
                print(f"  [{status:9s}] {name}")
        elif i == 50:
            print(f"  ... ({sum(1 for _ in model.model.parameters())} total parameters)")
            break

    # Train with frozen backbone
    results = model.train(
        data=DATASET_YAML,
        epochs=EPOCHS,
        batch=BATCH,
        imgsz=IMGSZ,
        lr0=LR0,
        lrf=LRF,
        freeze=FREEZE_LAYERS,  # This is the key — freezes backbone layers
        device=DEVICE,
        workers=WORKERS,
        project=PROJECT,
        name=NAME,
        # Augmentation
        mosaic=MOSAIC,
        mixup=MIXUP,
        degrees=DEGREES,
        scale=SCALE,
        # Training settings
        patience=10,
        save=True,
        save_period=10,
        val=True,
        plots=True,
        verbose=True,
        resume=False,
    )

    print(f"\n{'=' * 60}")
    print("FROZEN BACKBONE TRAINING COMPLETE!")
    print(f"{'=' * 60}")
    print(f"Best weights: {PROJECT}/{NAME}/weights/best.pt")
    print(f"Results: {PROJECT}/{NAME}/")
    print(f"\nNext steps:")
    print(f"  1. Compare results: update MODEL_PATH in diagnose_model.py")
    print(f"     MODEL_PATH = '{PROJECT}/{NAME}/weights/best.pt'")
    print(f"  2. Run: python diagnose_model.py")
    print(f"  3. If improved, copy to production:")
    print(f"     cp {PROJECT}/{NAME}/weights/best.pt weights/action/weights/best.pt")
    print(f"  4. Re-process a video to test the full pipeline")


if __name__ == "__main__":
    main()
