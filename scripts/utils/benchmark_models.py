"""
Benchmark two YOLO models side-by-side on the merged validation set.

Runs model.val() on both and prints a per-class mAP comparison table
so you can decide which model to promote to production.

Usage:
  python scripts/utils/benchmark_models.py
"""
from ultralytics import YOLO

# === Configuration ===
MODEL_V1   = "weights/action/weights/best_v1.pt"
MODEL_V2   = "weights/action/weights/best_v2.pt"
DATASET    = "data/merged_dataset/data.yaml"
IMGSZ      = 640
CONF       = 0.25
IOU        = 0.45
DEVICE     = "0"   # GPU; use "cpu" if no GPU available

CLASS_NAMES = ["ball", "block", "receive", "set", "spike", "serve"]


def run_val(model_path, label):
    print(f"\n{'=' * 60}")
    print(f"Validating: {label}  ({model_path})")
    print("=" * 60)
    model = YOLO(model_path)
    metrics = model.val(
        data=DATASET,
        imgsz=IMGSZ,
        conf=CONF,
        iou=IOU,
        device=DEVICE,
        verbose=False,
        plots=False,
    )
    return metrics


def main():
    print("=" * 60)
    print("MODEL BENCHMARK: V1 vs V2")
    print("=" * 60)
    print(f"Dataset : {DATASET}")
    print(f"V1      : {MODEL_V1}")
    print(f"V2      : {MODEL_V2}")

    m1 = run_val(MODEL_V1, "V1 (original)")
    m2 = run_val(MODEL_V2, "V2 (scratch trained)")

    # ── Overall summary ──────────────────────────────────────
    print(f"\n{'=' * 60}")
    print("OVERALL METRICS")
    print(f"{'=' * 60}")
    print(f"{'Metric':<20s} {'V1':>10s} {'V2':>10s} {'Delta':>10s}")
    print("-" * 52)

    overall = [
        ("mAP50",       m1.box.map50,  m2.box.map50),
        ("mAP50-95",    m1.box.map,    m2.box.map),
        ("Precision",   m1.box.mp,     m2.box.mp),
        ("Recall",      m1.box.mr,     m2.box.mr),
    ]
    for name, v1_val, v2_val in overall:
        delta = v2_val - v1_val
        arrow = "▲" if delta > 0 else ("▼" if delta < 0 else " ")
        print(f"{name:<20s} {v1_val:>10.4f} {v2_val:>10.4f} {arrow}{abs(delta):>9.4f}")

    # ── Per-class mAP50 ──────────────────────────────────────
    print(f"\n{'=' * 60}")
    print("PER-CLASS mAP50")
    print(f"{'=' * 60}")
    print(f"{'Class':<12s} {'V1 mAP50':>10s} {'V2 mAP50':>10s} {'Delta':>10s}")
    print("-" * 44)

    ap_v1 = m1.box.ap50   # array of per-class AP50, indexed by class
    ap_v2 = m2.box.ap50

    for i, cls in enumerate(CLASS_NAMES):
        v1_ap = float(ap_v1[i]) if i < len(ap_v1) else 0.0
        v2_ap = float(ap_v2[i]) if i < len(ap_v2) else 0.0
        delta  = v2_ap - v1_ap
        arrow  = "▲" if delta > 0.005 else ("▼" if delta < -0.005 else " ")
        print(f"{cls:<12s} {v1_ap:>10.4f} {v2_ap:>10.4f} {arrow}{abs(delta):>9.4f}")

    # ── Verdict ──────────────────────────────────────────────
    print(f"\n{'=' * 60}")
    print("VERDICT")
    print("=" * 60)
    if m2.box.map50 > m1.box.map50:
        gain = (m2.box.map50 - m1.box.map50) / m1.box.map50 * 100
        print(f"  V2 is BETTER by {gain:.1f}% mAP50")
        print(f"  To promote V2 to production:")
        print(f"    copy weights/action/weights/best_v2.pt")
        print(f"         weights/action/weights/best.pt")
    else:
        loss = (m1.box.map50 - m2.box.map50) / m1.box.map50 * 100
        print(f"  V1 is still better by {loss:.1f}% mAP50 — keep V1 in production")


if __name__ == "__main__":
    main()
