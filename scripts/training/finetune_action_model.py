"""
Fine-tune the YOLO action detection model on the Roboflow dataset.

Prerequisites:
  1. Run prepare_roboflow_dataset.py first to remap classes
  2. Dataset should be in data/finetune_dataset/

This starts from your existing trained weights and fine-tunes
with a lower learning rate to preserve what the model already knows
while learning from the new diverse data.

Usage:
  python finetune_action_model.py
"""
from ultralytics import YOLO

# === Configuration ===
EXISTING_WEIGHTS = "weights/action/weights/best.pt"
DATASET_YAML = "data/finetune_dataset/data.yaml"

# Fine-tuning hyperparameters
EPOCHS = 50            # Fewer epochs needed since we start from trained weights
BATCH = 16             # Adjust if you run out of GPU memory (try 8 if OOM)
IMGSZ = 640            # Standard YOLO input size
LR0 = 0.001           # Lower than default (0.01) to preserve existing knowledge
LRF = 0.01            # Final learning rate factor
DEVICE = "0"           # GPU 0 (your RTX 4060)
WORKERS = 4            # DataLoader workers
PROJECT = "runs/finetune"
NAME = "action_v2"

# Augmentation (moderate — we want diversity but not too extreme)
AUGMENT = True
MOSAIC = 0.5           # Reduced from default 1.0 — our images are already diverse
MIXUP = 0.1            # Slight mixup for regularization
DEGREES = 10.0         # Rotation augmentation
SCALE = 0.3            # Scale augmentation


def main():
    print("=" * 60)
    print("FINE-TUNING YOLO ACTION MODEL")
    print("=" * 60)
    print(f"Starting from: {EXISTING_WEIGHTS}")
    print(f"Dataset: {DATASET_YAML}")
    print(f"Epochs: {EPOCHS} | Batch: {BATCH} | LR: {LR0}")
    print(f"Device: cuda:{DEVICE}")
    print("=" * 60)

    # Load existing model
    model = YOLO(EXISTING_WEIGHTS)
    print(f"Model classes: {model.names}")

    # Fine-tune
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
        augment=AUGMENT,
        mosaic=MOSAIC,
        mixup=MIXUP,
        degrees=DEGREES,
        scale=SCALE,
        # Training settings
        patience=10,       # Early stopping if no improvement for 10 epochs
        save=True,
        save_period=10,    # Save checkpoint every 10 epochs
        val=True,
        plots=True,
        verbose=True,
        # Don't resume — we're fine-tuning, not continuing the exact same run
        resume=False,
    )

    print("\n" + "=" * 60)
    print("FINE-TUNING COMPLETE!")
    print(f"Best weights saved to: {PROJECT}/{NAME}/weights/best.pt")
    print(f"Results and plots in: {PROJECT}/{NAME}/")
    print("=" * 60)
    print("\nNext steps:")
    print("  1. Check results/plots in the output directory")
    print("  2. Run: python diagnose_model.py  (update MODEL_PATH first)")
    print("  3. If happy, copy best.pt to weights/action/weights/best.pt")
    print("  4. Re-process a video to test the full pipeline")


if __name__ == "__main__":
    main()
