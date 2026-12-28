# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Train a 2-layer INT8/UINT4 65C816 Neural Level Generator for Super Mario World.

Architecture (designed for real SNES 5A22 $4202/$4203 8x8 hardware multiply):
  - Input  x[16] in {0, 15}: 8 latent bits (z0..z7) + 8 one-hot prev_cls
  - Layer 1 (FC1): 16 -> 16, weights in [-15..+15], bias in [-120..+120],
                   16-bit signed accumulator -> ReLU -> >> 4 -> clamp [0..15]
  - Layer 2 (FC2): 16 -> 8,  weights in [-15..+15], bias in [-120..+120],
                   16-bit signed accumulator -> argmax over 8 SMW archetypes
  - Total parameters: 408 (256 + 16 + 128 + 8) = 408 bytes quantized!

Bit-exact integer arithmetic matches our 65C816 WRAM kernel down to every bit.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn

try:
    from . import smw_spec as spec
except ImportError:
    import smw_spec as spec


def smw_nn_forward_exact(
    z_byte: int,
    prev_cls: int,
    w1: np.ndarray,
    b1: np.ndarray,
    w2: np.ndarray,
    b2: np.ndarray,
) -> int:
    """Bit-exact integer reference matching the 65C816 $4202/$4203 kernel."""
    x = np.zeros(spec.NN_IN_DIM, dtype=np.int32)
    for bit in range(8):
        if (z_byte >> bit) & 1:
            x[bit] = 15
    x[8 + (prev_cls & 7)] = 15

    # Layer 1: 16 -> 16 with signed 16-bit accumulation, ReLU, >> 4, clamp [0..15]
    h = np.zeros(spec.NN_HID_DIM, dtype=np.int32)
    for j in range(spec.NN_HID_DIM):
        acc = int(b1[j])
        for i in range(spec.NN_IN_DIM):
            w = int(w1[j, i])
            xi = int(x[i])
            if xi != 0 and w != 0:
                if w > 0:
                    acc += w * xi
                else:
                    acc -= (-w) * xi
        if acc <= 0:
            h[j] = 0
        else:
            v = acc >> spec.NN_SHIFT1
            h[j] = 15 if v > 15 else v

    # Layer 2: 16 -> 8 with signed 16-bit accumulation, argmax (tie-break: lowest class)
    best_c = 0
    best_s = -32768
    for c in range(spec.NN_OUT_DIM):
        acc = int(b2[c])
        for j in range(spec.NN_HID_DIM):
            w = int(w2[c, j])
            hj = int(h[j])
            if hj != 0 and w != 0:
                if w > 0:
                    acc += w * hj
                else:
                    acc -= (-w) * hj
        if acc > best_s:
            best_s = acc
            best_c = c
    return best_c


def target_archetype(z_byte: int, prev_cls: int) -> int:
    """Clean-room SMW platforming grammar across all 2,048 (z_byte, prev_cls) states."""
    lo = z_byte & 0x07
    hi = (z_byte >> 3) & 0x07
    top = (z_byte >> 6) & 0x03

    # Rule 1: Never emit two pits in a row; follow a pit with safe flat/coin/question terrain
    if prev_cls == spec.PIT_CLASS_ID:
        safe = (0, 1, 2, 0, 1, 3, 6, 2)
        return safe[(lo ^ hi) & 7]

    # Rule 2: Never emit two tall pipes back-to-back; break up pipes with coins or blocks
    if prev_cls in (4, 5):
        post_pipe = (1, 0, 2, 3, 6, 1, 0, 7)
        return post_pipe[(lo + top) & 7]

    # Rule 3: After a power-up block, prefer obstacles or elevated ledges
    if prev_cls == 3:
        post_pwr = (4, 5, 6, 1, 7, 0, 4, 6)
        return post_pwr[(hi + top) & 7]

    # Rule 4: After an elevated ledge, prefer coin arcs, pipes, or safe pits
    if prev_cls == 6:
        post_ledge = (1, 4, 7, 2, 0, 5, 1, 3)
        return post_ledge[(lo ^ (hi + top)) & 7]

    # General balanced SMW mix across all 8 archetypes
    mix = (0, 1, 2, 3, 4, 5, 6, 7)
    return mix[(lo + hi + top + prev_cls) & 7]


def build_dataset() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Enumerate all 2,048 exact (z_byte in 0..255, prev_cls in 0..7) states."""
    xs = np.zeros((256 * 8, spec.NN_IN_DIM), dtype=np.float32)
    ys = np.zeros(256 * 8, dtype=np.int64)
    meta = np.zeros((256 * 8, 2), dtype=np.int32)
    idx = 0
    for z_byte in range(256):
        for prev_cls in range(8):
            for bit in range(8):
                if (z_byte >> bit) & 1:
                    xs[idx, bit] = 15.0
            xs[idx, 8 + prev_cls] = 15.0
            ys[idx] = target_archetype(z_byte, prev_cls)
            meta[idx, 0] = z_byte
            meta[idx, 1] = prev_cls
            idx += 1
    return xs, ys, meta


class QuantRoundSTE(torch.autograd.Function):
    @staticmethod
    def forward(ctx, x: torch.Tensor, lo: float, hi: float) -> torch.Tensor:
        return torch.clamp(torch.round(x), lo, hi)

    @staticmethod
    def backward(ctx, grad_output: torch.Tensor):
        return grad_output, None, None


class SMWColumnNet(nn.Module):
    """QAT-locked 2-layer INT8/UINT4 MLP matching 65C816 $4202/$4203 arithmetic."""

    def __init__(self) -> None:
        super().__init__()
        self.w1 = nn.Parameter(torch.randn(spec.NN_HID_DIM, spec.NN_IN_DIM) * 3.0)
        self.b1 = nn.Parameter(torch.zeros(spec.NN_HID_DIM))
        self.w2 = nn.Parameter(torch.randn(spec.NN_OUT_DIM, spec.NN_HID_DIM) * 3.0)
        self.b2 = nn.Parameter(torch.zeros(spec.NN_OUT_DIM))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        qw1 = QuantRoundSTE.apply(self.w1, -15.0, 15.0)
        qb1 = QuantRoundSTE.apply(self.b1, -120.0, 120.0)
        h_pre = torch.matmul(x, qw1.t()) + qb1
        # Exact floor(ReLU(acc) / 16) clamped to [0..15] with STE
        h_scaled = torch.clamp(torch.relu(h_pre) / 16.0, 0.0, 15.0)
        h_q = h_scaled + (torch.floor(h_scaled) - h_scaled).detach()

        qw2 = QuantRoundSTE.apply(self.w2, -15.0, 15.0)
        qb2 = QuantRoundSTE.apply(self.b2, -120.0, 120.0)
        logits = torch.matmul(h_q, qw2.t()) + qb2
        return logits / 32.0

    def export_int8(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        w1 = np.clip(np.round(self.w1.detach().cpu().numpy()), -15, 15).astype(np.int8)
        b1 = np.clip(np.round(self.b1.detach().cpu().numpy()), -120, 120).astype(np.int8)
        w2 = np.clip(np.round(self.w2.detach().cpu().numpy()), -15, 15).astype(np.int8)
        b2 = np.clip(np.round(self.b2.detach().cpu().numpy()), -120, 120).astype(np.int8)
        return w1, b1, w2, b2


def evaluate_exact(
    w1: np.ndarray,
    b1: np.ndarray,
    w2: np.ndarray,
    b2: np.ndarray,
    ys: np.ndarray,
    meta: np.ndarray,
) -> dict[str, float]:
    preds = np.zeros(len(ys), dtype=np.int64)
    double_pits = 0
    pit_states = 0
    for idx in range(len(ys)):
        z_byte = int(meta[idx, 0])
        prev_cls = int(meta[idx, 1])
        pred = smw_nn_forward_exact(z_byte, prev_cls, w1, b1, w2, b2)
        preds[idx] = pred
        if prev_cls == spec.PIT_CLASS_ID:
            pit_states += 1
            if pred == spec.PIT_CLASS_ID:
                double_pits += 1

    exact_acc = float(np.mean(preds == ys))
    counts = np.bincount(preds, minlength=spec.NUM_CLASSES)
    probs = counts / counts.sum()
    nz = probs[probs > 0]
    entropy = float(-(nz * np.log2(nz)).sum())
    used_classes = int(np.sum(counts > 0))
    return {
        "exact_acc": exact_acc,
        "entropy": entropy,
        "used_classes": float(used_classes),
        "double_pits": float(double_pits),
        "pit_states": float(pit_states),
    }


def train_smw_net(
    out_path: Path,
    epochs: int = 800,
    seed: int = 1990,
) -> dict[str, float]:
    torch.manual_seed(seed)
    np.random.seed(seed)

    xs_np, ys_np, meta = build_dataset()
    xs = torch.from_numpy(xs_np)
    ys = torch.from_numpy(ys_np)

    majority_acc = float(np.bincount(ys_np, minlength=spec.NUM_CLASSES).max() / len(ys_np))
    uniform_acc = 1.0 / spec.NUM_CLASSES

    model = SMWColumnNet()
    opt = torch.optim.Adam(model.parameters(), lr=0.08)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    loss_fn = nn.CrossEntropyLoss()

    for _ in range(epochs):
        opt.zero_grad()
        logits = model(xs)
        loss = loss_fn(logits, ys)
        loss.backward()
        opt.step()
        sched.step()

    w1, b1, w2, b2 = model.export_int8()
    metrics = evaluate_exact(w1, b1, w2, b2, ys_np, meta)
    metrics["uniform_baseline"] = uniform_acc
    metrics["majority_baseline"] = majority_acc

    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(
        out_path,
        w1=w1,
        b1=b1,
        w2=w2,
        b2=b2,
        exact_acc=np.array([metrics["exact_acc"]], dtype=np.float32),
        entropy=np.array([metrics["entropy"]], dtype=np.float32),
        double_pits=np.array([metrics["double_pits"]], dtype=np.int32),
    )

    total_params = w1.size + b1.size + w2.size + b2.size
    print(f"Saved {total_params}-byte 2-layer 65C816 neural weights to {out_path}")
    print(
        f"  Metrics : exact_acc={metrics['exact_acc']*100:.1f}% "
        f"(vs uniform {uniform_acc*100:.1f}%, majority {majority_acc*100:.1f}%), "
        f"classes={int(metrics['used_classes'])}/{spec.NUM_CLASSES}, "
        f"entropy={metrics['entropy']:.2f}b/{np.log2(spec.NUM_CLASSES):.2f}b, "
        f"double_pits={int(metrics['double_pits'])}/{int(metrics['pit_states'])}"
    )
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Train 408-byte 2-layer 65C816 Neural Level Generator for SMW.")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent / "weights" / "smw_neural_65816.npz",
    )
    parser.add_argument("--epochs", type=int, default=800)
    parser.add_argument("--seed", type=int, default=1990)
    args = parser.parse_args()
    train_smw_net(args.out, epochs=args.epochs, seed=args.seed)


if __name__ == "__main__":
    main()
