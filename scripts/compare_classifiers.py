#!/usr/bin/env python3
"""Rule-based terrain classifier vs a learned CNN, on identical tiles.

V1 chose threshold rules over a network and said why: no labelled planetary
terrain to train on, and an under-trained classifier produces an answer nobody
can justify. This script exists so that choice can be *tested* rather than
merely asserted.

The comparison is fair in the ways that matter and limited in ways that are
stated rather than hidden:

* Both classifiers see the same tiles, produced by the same generator, with the
  same seeds. Labels are ground truth by construction — the generator knows
  which preset it emitted.
* The rule classifier runs on the full-resolution tile, because that is what it
  was designed for. The CNN gets the same tile downsampled to 32x32, because
  that is what it was designed for. Handicapping either by forcing a shared
  input would measure the resizing, not the classifier.
* Train and test tiles come from disjoint seed ranges, so the CNN is never
  scored on a tile it trained on.

What it cannot show: both models are validated on one synthetic distribution.
A good score means the CNN recovered the rule set's decision boundary from
examples. It says nothing about real Mars terrain, and must not be quoted as if
it did.

Usage::

    python scripts/compare_classifiers.py
    python scripts/compare_classifiers.py --train-per-class 40 --epochs 40
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import Settings  # noqa: E402
from app.services.terrain_analyzer import analyze_terrain  # noqa: E402
from app.services.terrain_cnn import TerrainCNN, accuracy, train  # noqa: E402
from generate_terrain import PRESETS, generate  # noqa: E402

CLASSES = ["sandy_plain", "rocky_highland", "crater_field"]
LABEL = {name: index for index, name in enumerate(CLASSES)}


def build_dataset(
    per_class: int, seed_base: int, tile: int
) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    """Return ``(cnn_input, labels, full_resolution_tiles)``."""
    import cv2

    patches, labels, tiles = [], [], []
    for name in CLASSES:
        for index in range(per_class):
            image = generate(name, tile, seed=seed_base + index * 7 + LABEL[name] * 1013)
            tiles.append(image)
            small = cv2.resize(image, (32, 32), interpolation=cv2.INTER_AREA)
            # Standardise per tile: the network should key on texture and
            # structure, not on a tile's absolute brightness, which the
            # normalisation in the generator makes arbitrary anyway.
            small = small.astype(np.float64)
            small = (small - small.mean()) / (small.std() + 1e-8)
            patches.append(small[None, :, :])
            labels.append(LABEL[name])
    return np.array(patches), np.array(labels), tiles


def rule_predictions(tiles: list[np.ndarray], settings: Settings) -> np.ndarray:
    """Run the V1 rule classifier on full-resolution tiles."""
    import cv2
    import tempfile

    out = []
    for image in tiles:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            cv2.imwrite(handle.name, image)
            analysis = analyze_terrain(handle.name, settings)
        out.append(LABEL[analysis.classification.value])
    return np.array(out)


def confusion(true: np.ndarray, predicted: np.ndarray) -> np.ndarray:
    matrix = np.zeros((len(CLASSES), len(CLASSES)), dtype=int)
    for t, p in zip(true, predicted, strict=True):
        matrix[t, p] += 1
    return matrix


def show_confusion(title: str, matrix: np.ndarray) -> None:
    print(f"\n  {title}")
    print("                    predicted")
    print("                 " + "".join(f"{c[:9]:>11}" for c in CLASSES))
    for index, name in enumerate(CLASSES):
        row = "".join(f"{value:>11}" for value in matrix[index])
        print(f"  true {name:<14}{row}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-per-class", type=int, default=30)
    parser.add_argument("--test-per-class", type=int, default=12)
    parser.add_argument("--tile", type=int, default=256)
    parser.add_argument("--epochs", type=int, default=35)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    settings = Settings(_env_file=None)

    print(f"Generating {args.train_per_class * len(CLASSES)} training tiles "
          f"and {args.test_per_class * len(CLASSES)} test tiles at {args.tile}px...")
    x_train, y_train, _ = build_dataset(args.train_per_class, 1_000, args.tile)
    # Disjoint seed range: no test tile was seen in training.
    x_test, y_test, test_tiles = build_dataset(args.test_per_class, 500_000, args.tile)

    print(f"\nTraining CNN ({args.epochs} epochs)...")
    model = TerrainCNN(num_classes=len(CLASSES), seed=args.seed)
    history = train(model, x_train, y_train, epochs=args.epochs, seed=args.seed)
    print(f"  loss {history[0]:.4f} -> {history[-1]:.4f}")

    cnn_train_accuracy = accuracy(model, x_train, y_train)
    cnn_predicted = model.predict(x_test)
    cnn_accuracy = float((cnn_predicted == y_test).mean())

    print("\nRunning the rule-based classifier on the same test tiles...")
    rule_predicted = rule_predictions(test_tiles, settings)
    rule_accuracy = float((rule_predicted == y_test).mean())

    print("\n" + "=" * 62)
    print("RESULTS  (synthetic terrain, disjoint train/test seeds)")
    print("=" * 62)
    print(f"  rule-based   test accuracy   {rule_accuracy:6.1%}")
    print(f"  CNN          test accuracy   {cnn_accuracy:6.1%}   "
          f"(train {cnn_train_accuracy:.1%})")

    gap = cnn_train_accuracy - cnn_accuracy
    if gap > 0.15:
        print(f"  NOTE: train-test gap {gap:.1%} indicates the CNN is memorising; "
              f"more tiles or fewer parameters needed before the number means anything.")

    show_confusion("rule-based", confusion(y_test, rule_predicted))
    show_confusion("CNN", confusion(y_test, cnn_predicted))

    disagreements = int((rule_predicted != cnn_predicted).sum())
    print(f"\n  the two disagree on {disagreements}/{len(y_test)} tiles")

    print("\n" + "-" * 62)
    print("Both classifiers are validated on one synthetic distribution. A high")
    print("CNN score means it recovered the rule set's decision boundary from")
    print("examples - not that it would work on real Mars terrain, for which")
    print("neither model has been validated and no labelled data exists here.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
