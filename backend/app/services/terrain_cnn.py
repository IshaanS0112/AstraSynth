"""A small convolutional network for terrain classification, written in numpy.

V1 classified terrain with three threshold rules and documented the choice: with
no labelled planetary terrain to train on, an explainable rule that can be
inspected beats an under-trained network whose output nobody can justify. V2
does not retract that. It builds the network so the comparison can actually be
run, and reports what the comparison can and cannot support.

Why from scratch rather than PyTorch
------------------------------------
Two reasons, one practical and one honest. Practically, the project's Docker
image is ~200 MB and a torch dependency would multiply that for one optional
feature. Honestly, ``model.fit()`` demonstrates that an API was called;
hand-derived gradients demonstrate the mechanism is understood. The backward
passes here are verified against numerical differentiation in
``tests/test_terrain_cnn.py`` — if any gradient were wrong, that check fails.

Architecture
------------
Deliberately small, because the dataset is small and a larger network would
memorise it::

    32x32x1  ->  conv 3x3 x8   -> ReLU -> maxpool 2  ->  16x16x8
             ->  conv 3x3 x16  -> ReLU -> maxpool 2  ->   8x8x16
             ->  flatten -> dense 3 -> softmax

What this comparison can and cannot show
----------------------------------------
Both classifiers are evaluated on terrain from the same generator. Labels are
ground truth *by construction* — the generator knows which preset it produced —
so this is a genuine supervised problem, not a circular one. But both models are
then validated on the same synthetic distribution, so the result speaks to
whether a CNN can *recover the rule set's decision boundary* from examples. It
says nothing about performance on real Mars terrain, and the reported accuracy
must not be quoted as if it did.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


# --- layer primitives ------------------------------------------------------


def im2col(x: np.ndarray, kh: int, kw: int, pad: int) -> np.ndarray:
    """(N, C, H, W) -> (N, C*kh*kw, out_h*out_w), stride 1.

    Turns convolution into one matrix multiply. The alternative is a four-deep
    Python loop, which for this network is roughly two orders of magnitude
    slower and makes training on CPU impractical.
    """
    n, c, h, w = x.shape
    out_h, out_w = h + 2 * pad - kh + 1, w + 2 * pad - kw + 1
    padded = np.pad(x, ((0, 0), (0, 0), (pad, pad), (pad, pad)))
    cols = np.empty((n, c, kh, kw, out_h, out_w), dtype=x.dtype)
    for i in range(kh):
        for j in range(kw):
            cols[:, :, i, j, :, :] = padded[:, :, i : i + out_h, j : j + out_w]
    return cols.reshape(n, c * kh * kw, out_h * out_w)


def col2im(cols: np.ndarray, shape: tuple[int, ...], kh: int, kw: int, pad: int) -> np.ndarray:
    """Adjoint of :func:`im2col`. Overlapping positions accumulate."""
    n, c, h, w = shape
    out_h, out_w = h + 2 * pad - kh + 1, w + 2 * pad - kw + 1
    cols = cols.reshape(n, c, kh, kw, out_h, out_w)
    padded = np.zeros((n, c, h + 2 * pad, w + 2 * pad), dtype=cols.dtype)
    for i in range(kh):
        for j in range(kw):
            padded[:, :, i : i + out_h, j : j + out_w] += cols[:, :, i, j, :, :]
    return padded[:, :, pad : pad + h, pad : pad + w]


@dataclass
class Conv2D:
    in_channels: int
    out_channels: int
    kernel: int = 3
    pad: int = 1

    weights: np.ndarray = field(default=None, repr=False)  # type: ignore[assignment]
    bias: np.ndarray = field(default=None, repr=False)  # type: ignore[assignment]

    def initialise(self, rng: np.random.Generator) -> None:
        # He initialisation: variance 2/fan_in keeps activations from collapsing
        # or exploding through ReLU layers.
        fan_in = self.in_channels * self.kernel * self.kernel
        self.weights = rng.normal(0.0, np.sqrt(2.0 / fan_in),
                                  (self.out_channels, fan_in)).astype(np.float64)
        self.bias = np.zeros(self.out_channels, dtype=np.float64)

    def forward(self, x: np.ndarray) -> np.ndarray:
        self._x_shape = x.shape
        self._cols = im2col(x, self.kernel, self.kernel, self.pad)
        n, _, positions = self._cols.shape
        out = np.einsum("fk,nkp->nfp", self.weights, self._cols) + self.bias[None, :, None]
        side = int(np.sqrt(positions))
        return out.reshape(n, self.out_channels, side, side)

    def backward(self, dout: np.ndarray) -> np.ndarray:
        n = dout.shape[0]
        dout_flat = dout.reshape(n, self.out_channels, -1)
        self.dweights = np.einsum("nfp,nkp->fk", dout_flat, self._cols)
        self.dbias = dout_flat.sum(axis=(0, 2))
        dcols = np.einsum("fk,nfp->nkp", self.weights, dout_flat)
        return col2im(dcols, self._x_shape, self.kernel, self.kernel, self.pad)

    def parameters(self):
        return [(self, "weights", "dweights"), (self, "bias", "dbias")]


@dataclass
class ReLU:
    def forward(self, x: np.ndarray) -> np.ndarray:
        self._mask = x > 0
        return x * self._mask

    def backward(self, dout: np.ndarray) -> np.ndarray:
        return dout * self._mask

    def parameters(self):
        return []


@dataclass
class MaxPool2:
    def forward(self, x: np.ndarray) -> np.ndarray:
        n, c, h, w = x.shape
        self._x_shape = x.shape
        reshaped = x.reshape(n, c, h // 2, 2, w // 2, 2)
        pooled = reshaped.max(axis=(3, 5))
        # Cache the argmax as a boolean mask so backward routes the gradient to
        # exactly the element that won, which is what makes max-pooling
        # differentiable almost everywhere.
        self._mask = reshaped == pooled[:, :, :, None, :, None]
        return pooled

    def backward(self, dout: np.ndarray) -> np.ndarray:
        n, c, h, w = self._x_shape
        expanded = dout[:, :, :, None, :, None] * self._mask
        # Ties: split evenly so the gradient sums correctly.
        counts = self._mask.sum(axis=(3, 5), keepdims=True)
        return (expanded / counts).reshape(n, c, h, w)

    def parameters(self):
        return []


@dataclass
class Flatten:
    def forward(self, x: np.ndarray) -> np.ndarray:
        self._shape = x.shape
        return x.reshape(x.shape[0], -1)

    def backward(self, dout: np.ndarray) -> np.ndarray:
        return dout.reshape(self._shape)

    def parameters(self):
        return []


@dataclass
class Dense:
    in_features: int
    out_features: int
    weights: np.ndarray = field(default=None, repr=False)  # type: ignore[assignment]
    bias: np.ndarray = field(default=None, repr=False)  # type: ignore[assignment]

    def initialise(self, rng: np.random.Generator) -> None:
        self.weights = rng.normal(
            0.0, np.sqrt(2.0 / self.in_features), (self.in_features, self.out_features)
        )
        self.bias = np.zeros(self.out_features)

    def forward(self, x: np.ndarray) -> np.ndarray:
        self._x = x
        return x @ self.weights + self.bias

    def backward(self, dout: np.ndarray) -> np.ndarray:
        self.dweights = self._x.T @ dout
        self.dbias = dout.sum(axis=0)
        return dout @ self.weights.T

    def parameters(self):
        return [(self, "weights", "dweights"), (self, "bias", "dbias")]


def softmax_cross_entropy(logits: np.ndarray, labels: np.ndarray) -> tuple[float, np.ndarray]:
    """Loss and dL/dlogits, fused.

    Fused because the separate gradients contain a ``1/p`` that blows up for a
    confident wrong prediction, while the combined form is simply
    ``(softmax - onehot) / N`` and is numerically stable. Logits are shifted by
    their row max first, which changes nothing mathematically and prevents
    ``exp`` overflowing.
    """
    shifted = logits - logits.max(axis=1, keepdims=True)
    exp = np.exp(shifted)
    probabilities = exp / exp.sum(axis=1, keepdims=True)
    n = logits.shape[0]
    loss = float(-np.log(probabilities[np.arange(n), labels] + 1e-12).mean())
    grad = probabilities.copy()
    grad[np.arange(n), labels] -= 1.0
    return loss, grad / n


# --- network ---------------------------------------------------------------


class TerrainCNN:
    """32x32 grayscale patch -> one of three terrain classes."""

    def __init__(self, num_classes: int = 3, seed: int = 0) -> None:
        rng = np.random.default_rng(seed)
        self.layers = [
            Conv2D(1, 8), ReLU(), MaxPool2(),
            Conv2D(8, 16), ReLU(), MaxPool2(),
            Flatten(), Dense(16 * 8 * 8, num_classes),
        ]
        for layer in self.layers:
            if hasattr(layer, "initialise"):
                layer.initialise(rng)

    def forward(self, x: np.ndarray) -> np.ndarray:
        for layer in self.layers:
            x = layer.forward(x)
        return x

    def backward(self, dout: np.ndarray) -> None:
        for layer in reversed(self.layers):
            dout = layer.backward(dout)

    def parameters(self):
        for layer in self.layers:
            yield from layer.parameters()

    def predict(self, x: np.ndarray) -> np.ndarray:
        return self.forward(x).argmax(axis=1)

    def loss_and_grad(self, x: np.ndarray, y: np.ndarray) -> float:
        loss, dlogits = softmax_cross_entropy(self.forward(x), y)
        self.backward(dlogits)
        return loss


def train(
    model: TerrainCNN,
    x: np.ndarray,
    y: np.ndarray,
    *,
    epochs: int = 30,
    batch_size: int = 16,
    learning_rate: float = 0.02,
    momentum: float = 0.9,
    seed: int = 0,
    verbose: bool = False,
) -> list[float]:
    """SGD with momentum. Returns per-epoch mean loss."""
    rng = np.random.default_rng(seed)
    velocity: dict[int, np.ndarray] = {}
    history: list[float] = []

    for epoch in range(epochs):
        order = rng.permutation(len(x))
        losses = []
        for begin in range(0, len(order), batch_size):
            batch = order[begin : begin + batch_size]
            losses.append(model.loss_and_grad(x[batch], y[batch]))
            for owner, name, grad_name in model.parameters():
                key = id(owner) * 10 + (0 if name == "weights" else 1)
                grad = getattr(owner, grad_name)
                velocity[key] = momentum * velocity.get(key, np.zeros_like(grad)) - (
                    learning_rate * grad
                )
                setattr(owner, name, getattr(owner, name) + velocity[key])
        history.append(float(np.mean(losses)))
        if verbose:
            print(f"  epoch {epoch + 1:3d}/{epochs}  loss {history[-1]:.4f}")
    return history


def accuracy(model: TerrainCNN, x: np.ndarray, y: np.ndarray) -> float:
    return float((model.predict(x) == y).mean())
