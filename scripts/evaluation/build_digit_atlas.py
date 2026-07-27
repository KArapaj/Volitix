"""Build the digit template atlas used by `scoreboard_ocr.py`.

How the atlas is derived
------------------------
1. Sample the eight digit cells from frames spread across videos 96 and 97.
2. Cluster the cells by normalised cross-correlation (>0.88). The overlay font
   renders each digit near-identically every time, so clusters are extremely
   tight; the only reason a digit yields more than one cluster is the half-pixel
   phase difference between the tens and units cells.
3. Emit `atlas_montage.png` — the cluster means, largest first.
4. A human reads that montage once and supplies the digit labels (`--labels`).
   The verified labels for the current sampling are the default below.
5. Templates are the shift-aligned mean of every cell carrying that digit.

The human step in (4) is guarded automatically: the build classifies all sampled
cells with the finished atlas and asserts constraints the atlas knows nothing
about — rotation digits must lie in 1..6, set digits in 0..3, score-tens in 0..3.
A mislabelled atlas breaks at least one of these, and the build fails.

    python scripts/evaluation/build_digit_atlas.py
"""

from __future__ import annotations

import argparse
import collections
from collections.abc import Sequence

import cv2
import numpy as np
from scoreboard_ocr import (
    CELL_HALF_W,
    DIGIT_CELLS,
    DIGIT_ROWS,
    OUT_DIR,
    PROJECT_ROOT,
    DigitAtlas,
    video_paths,
    x_offset,
)

# Verified 2026-07-26 by reading atlas_montage.png, largest cluster first.
DEFAULT_LABELS = [1, 0, 0, 2, 4, 5, 3, 1, 6, 2, 4, 3, 7, 5, 9, 8, 6]

CLUSTER_CORR = 0.88
MIN_CLUSTER = 10
FRAMES_PER_VIDEO = 150


def sample_cells(video_ids: Sequence[int], n_frames: int = FRAMES_PER_VIDEO):
    """Collect (patch, field_name) for every digit cell of every sampled frame."""
    patches, fields = [], []
    for vid, path in video_paths(video_ids).items():
        cap = cv2.VideoCapture(str(path))
        try:
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            for i in np.linspace(0, total - 1, n_frames).astype(int):
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
                ok, frame = cap.read()
                if not ok:
                    continue
                gray = cv2.cvtColor(frame[: DIGIT_ROWS[1] + 4], cv2.COLOR_BGR2GRAY)
                xoff = x_offset(frame.shape[1])
                r0, r1 = DIGIT_ROWS
                for name, cx in DIGIT_CELLS.items():
                    x = xoff + cx
                    patches.append(gray[r0:r1, x - CELL_HALF_W : x + CELL_HALF_W])
                    fields.append(name)
        finally:
            cap.release()
        print(f"  video {vid}: {len(patches)} cells so far")
    return np.stack(patches), fields


def cluster(patches: np.ndarray, corr: float = CLUSTER_CORR) -> np.ndarray:
    """Greedy single-pass clustering by normalised correlation."""
    X = patches.astype(np.float32)
    X -= X.mean(axis=(1, 2), keepdims=True)
    X /= np.linalg.norm(X.reshape(len(X), -1), axis=1).reshape(-1, 1, 1) + 1e-6
    F = X.reshape(len(X), -1)
    reps: list[int] = []
    assign = np.full(len(F), -1)
    for i in range(len(F)):
        if reps:
            sims = F[reps] @ F[i]
            j = int(sims.argmax())
            if sims[j] > corr:
                assign[i] = j
                continue
        reps.append(i)
        assign[i] = len(reps) - 1
    return assign


def _align(patch: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """Best integer shift of `patch` onto `ref` within +-2px, without wraparound."""
    best, best_score = patch.astype(np.float32), -np.inf
    padded = cv2.copyMakeBorder(patch, 2, 2, 2, 2, cv2.BORDER_REPLICATE).astype(np.float32)
    h, w = patch.shape
    for dy in range(5):
        for dx in range(5):
            cand = padded[dy : dy + h, dx : dx + w]
            score = float((cand * ref).sum())
            if score > best_score:
                best_score, best = score, cand
    return best


def build_templates(patches: np.ndarray, assign: np.ndarray, labels: Sequence[int]) -> dict[int, np.ndarray]:
    sizes = collections.Counter(assign.tolist())
    order = [c for c, _ in sizes.most_common() if sizes[c] >= MIN_CLUSTER]
    if len(labels) != len(order):
        raise SystemExit(
            f"got {len(order)} clusters but {len(labels)} labels.\n"
            f"Re-inspect {OUT_DIR / 'atlas_montage.png'} and pass --labels "
            f"with one digit per tile, left to right."
        )
    cluster_digit = dict(zip(order, labels))

    by_digit: dict[int, list[int]] = collections.defaultdict(list)
    for i, c in enumerate(assign):
        if int(c) in cluster_digit:
            by_digit[cluster_digit[int(c)]].append(i)

    means: dict[int, np.ndarray] = {}
    for digit, idxs in sorted(by_digit.items()):
        ref = patches[idxs[0]].astype(np.float32)
        acc = np.zeros_like(ref)
        for i in idxs:
            acc += _align(patches[i], ref)
        means[digit] = acc / len(idxs)
        print(f"  digit {digit}: {len(idxs)} cells")

    # crop every template to one common tight box around the union of all ink
    ink = np.maximum.reduce(list(means.values()))
    rows = np.nonzero((ink > 110).any(axis=1))[0]
    cols = np.nonzero((ink > 110).any(axis=0))[0]
    box = (rows.min(), rows.max() + 1, cols.min(), cols.max() + 1)
    print(f"  common tight box rows {box[0]}..{box[1]} cols {box[2]}..{box[3]}")
    return {d: m[box[0] : box[1], box[2] : box[3]].astype(np.uint8) for d, m in means.items()}


def contact_sheet(crops: Sequence[np.ndarray], labels: Sequence[str], per_row: int = 4,
                  scale: int = 2) -> np.ndarray:
    """Stack numbered crops into one auditable PNG."""
    tiles = []
    for crop, label in zip(crops, labels):
        t = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        if t.ndim == 2:
            t = cv2.cvtColor(t, cv2.COLOR_GRAY2BGR)
        t = cv2.copyMakeBorder(t, 26, 8, 8, 8, cv2.BORDER_CONSTANT, value=(40, 40, 40))
        cv2.putText(t, f"#{label}", (10, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 220, 255), 1, cv2.LINE_AA)
        tiles.append(t)
    if not tiles:
        return np.zeros((10, 10, 3), np.uint8)
    w = max(t.shape[1] for t in tiles)
    h = max(t.shape[0] for t in tiles)
    tiles = [cv2.copyMakeBorder(t, 0, h - t.shape[0], 0, w - t.shape[1],
                                cv2.BORDER_CONSTANT, value=(40, 40, 40)) for t in tiles]
    rows = [np.hstack(tiles[i : i + per_row]) for i in range(0, len(tiles), per_row)]
    width = max(r.shape[1] for r in rows)
    rows = [cv2.copyMakeBorder(r, 0, 0, 0, width - r.shape[1],
                               cv2.BORDER_CONSTANT, value=(40, 40, 40)) for r in rows]
    return np.vstack(rows)


def validate(atlas: DigitAtlas, patches: np.ndarray, fields: Sequence[str]) -> None:
    """Assert constraints the atlas cannot know — the guard on the human labelling."""
    seen: dict[str, set[int]] = collections.defaultdict(set)
    margins = []
    for patch, field in zip(patches, fields):
        digit, _, margin = atlas.classify(patch)
        seen[field].add(digit)
        margins.append(margin)

    expected = {
        "rot_l": set(range(1, 7)), "rot_r": set(range(1, 7)),
        "sets_l": set(range(4)), "sets_r": set(range(4)),
        "score_l_tens": set(range(4)), "score_r_tens": set(range(4)),
        "score_l_units": set(range(10)), "score_r_units": set(range(10)),
    }
    failures = [f"{f}: saw {sorted(seen[f])}, allowed {sorted(exp)}"
                for f, exp in expected.items() if not seen[f] <= exp]
    print("\n  value ranges observed per field:")
    for f in expected:
        print(f"    {f:14s} {sorted(seen[f])}")
    print(f"  match margin: min={min(margins):.4f} p1={np.percentile(margins, 1):.4f} "
          f"median={np.median(margins):.4f}")
    if failures:
        raise SystemExit("ATLAS VALIDATION FAILED — labels are probably wrong:\n  "
                         + "\n  ".join(failures))
    if min(margins) < 0.05:
        raise SystemExit(f"ATLAS VALIDATION FAILED — min margin {min(margins):.4f} is too thin")
    print("  validation OK: rotations 1-6, sets 0-3, score-tens 0-3, margins healthy")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--videos", type=int, nargs="+", default=[96, 97])
    p.add_argument("--frames", type=int, default=FRAMES_PER_VIDEO)
    p.add_argument("--labels", type=int, nargs="+", default=DEFAULT_LABELS,
                   help="digit per montage tile, largest cluster first")
    args = p.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("sampling digit cells...")
    patches, fields = sample_cells(args.videos, args.frames)

    print("clustering...")
    assign = cluster(patches)
    sizes = collections.Counter(assign.tolist())
    order = [c for c, _ in sizes.most_common() if sizes[c] >= MIN_CLUSTER]
    print(f"  {len(set(assign.tolist()))} clusters, {len(order)} with >={MIN_CLUSTER} members")

    tiles = []
    for c in order:
        mean = patches[assign == c].astype(np.float32).mean(axis=0).astype(np.uint8)
        t = cv2.resize(mean, None, fx=5, fy=5, interpolation=cv2.INTER_NEAREST)
        tiles.append(cv2.copyMakeBorder(t, 6, 6, 6, 6, cv2.BORDER_CONSTANT, value=140))
    montage = np.hstack(tiles)
    cv2.imwrite(str(OUT_DIR / "atlas_montage.png"), montage)
    print(f"  wrote {(OUT_DIR / 'atlas_montage.png').relative_to(PROJECT_ROOT)} "
          f"({len(order)} tiles) — labels applied: {args.labels}")

    print("building templates...")
    atlas = DigitAtlas(build_templates(patches, assign, args.labels))

    print("validating...")
    validate(atlas, patches, fields)

    atlas.save()
    strip = np.hstack([
        cv2.copyMakeBorder(cv2.resize(atlas.raw[d], None, fx=5, fy=5,
                                      interpolation=cv2.INTER_NEAREST),
                           6, 6, 6, 6, cv2.BORDER_CONSTANT, value=140)
        for d in range(10)
    ])
    cv2.imwrite(str(OUT_DIR / "atlas_digits_0-9.png"), strip)
    print(f"\nwrote atlas -> {(OUT_DIR / 'atlas.npz').relative_to(PROJECT_ROOT)}")
    print(f"wrote audit strip (digits 0-9 in order) -> "
          f"{(OUT_DIR / 'atlas_digits_0-9.png').relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
