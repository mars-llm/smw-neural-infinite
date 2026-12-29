# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Train a Per-Tile Autoregressive Spatial 65C816 Neural Network for Super Mario World.

Zero hand-crafted column templates! The 65C816 neural network predicts every single
(row, col) Map16 tile directly across all 7 neural screens (112 cols x 10 playable
rows = 1,120 direct neural tile inferences per stage).

Architecture (bit-exact with our 65C816 engine & SNES Ricoh 5A22 $4202/$4203):
  - Input  x[16] in {0, 1}:
      x[0..3]  : 4-bit row index r in 0..9 (SMW rows 15..24)
      x[4]     : is_floor_row (r == 9)
      x[5..6]  : 2-bit horizontal phase (col & 1, (col >> 1) & 1)
      x[7..11] : 2D causal spatial context (above_pipe_l, above_pipe_r,
                 left_pipe_l, left_solid, above_solid)
      x[12..15]: 4-bit latent style vector z0..z3 from 16-bit Galois LFSR
  - Layer 1 (FC1): 16 -> 16, INT7 weights [-63..+63], bias [-120..+120]
                   binary input -> pure 16-bit add/sub (no multiply) -> ReLU -> >> 3 -> [0..15]
  - Layer 2 (FC2): 16 -> 9, INT5 weights [-15..+15], bias [-120..+120]
                   real SNES Ricoh 5A22 $4202/$4203 8x8 hardware multiply -> argmax over 9 tiles
  - Total parameters: 425 bytes (256 + 16 + 144 + 9), 0 bytes of column templates.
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

SOLID_CLASSES = frozenset({
    spec.CLS_GROUND,
    spec.CLS_TURN,
    spec.CLS_Q_COIN,
    spec.CLS_Q_PWR,
    spec.CLS_CEMENT,
})


def build_tile_features(
    r: int,
    col_phase: int,
    above_cls: int,
    left_cls: int,
    z_nibble: int,
) -> np.ndarray:
    """Construct the exact 16-bit binary input vector x[16] for tile (r, col)."""
    x = np.zeros(spec.NN_IN_DIM, dtype=np.int32)
    x[0] = r & 1
    x[1] = (r >> 1) & 1
    x[2] = (r >> 2) & 1
    x[3] = (r >> 3) & 1
    x[4] = 1 if r == 9 else 0
    x[5] = col_phase & 1
    x[6] = (col_phase >> 1) & 1
    x[7] = 1 if above_cls == spec.CLS_PIPE_L else 0
    x[8] = 1 if above_cls == spec.CLS_PIPE_R else 0
    x[9] = 1 if left_cls == spec.CLS_PIPE_L else 0
    x[10] = 1 if left_cls in SOLID_CLASSES else 0
    x[11] = 1 if above_cls in (spec.CLS_GROUND, spec.CLS_CEMENT) else 0
    x[12] = z_nibble & 1
    x[13] = (z_nibble >> 1) & 1
    x[14] = (z_nibble >> 2) & 1
    x[15] = (z_nibble >> 3) & 1
    return x


def smw_tile_nn_forward_exact(
    x: np.ndarray,
    w1: np.ndarray,
    b1: np.ndarray,
    w2: np.ndarray,
    b2: np.ndarray,
) -> tuple[int, np.ndarray, np.ndarray]:
    """Bit-exact integer forward pass matching our 65C816 kernel down to every bit.

    Returns (best_class, hidden_h[16], logits[9]).
    """
    h = np.zeros(spec.NN_HID_DIM, dtype=np.int32)
    for j in range(spec.NN_HID_DIM):
        acc = int(b1[j])
        for i in range(spec.NN_IN_DIM):
            if int(x[i]) != 0:
                acc += int(w1[j, i])
        if acc <= 0:
            h[j] = 0
        else:
            v = acc >> spec.NN_SHIFT1
            h[j] = 15 if v > 15 else v

    logits = np.zeros(spec.NN_OUT_DIM, dtype=np.int32)
    best_c = 0
    best_s = -32768
    for c in range(spec.NN_OUT_DIM):
        acc = int(b2[c])
        for j in range(spec.NN_HID_DIM):
            hj = int(h[j])
            w = int(w2[c, j])
            if hj != 0 and w != 0:
                if w > 0:
                    acc += w * hj
                else:
                    acc -= (-w) * hj
        logits[c] = acc
        if acc > best_s:
            best_s = acc
            best_c = c
    return best_c, h, logits


def generate_training_stage(rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Generate one clean-room 10x112 SMW-style procedural training tilemap + per-4-col z_nibbles.

    100% original procedural generator (zero Nintendo level data). Each 4-column
    zone has a 4-bit latent style z in 0..15 covering 16 rich platformer motifs.
    Rows r=0..9 correspond to SMW rows 15..24 (r=9 is main floor/pit row).
    """
    grid = np.full((spec.SMW_FORGE_PLAY_ROWS, spec.SMW_FORGE_COLS), spec.CLS_SKY, dtype=np.int32)
    z_seq = np.zeros(spec.SMW_FORGE_COLS // 4, dtype=np.int32)
    prev_was_pit = False

    for zone in range(spec.SMW_FORGE_COLS // 4):
        c0 = zone * 4
        z = int(rng.integers(0, 16))
        # Avoid impossible consecutive pits or pits on first/last zone in training corpus
        if z in (14, 15) and (prev_was_pit or zone == 0 or zone == (spec.SMW_FORGE_COLS // 4) - 1):
            z = int(rng.integers(0, 14))
        z_seq[zone] = z
        prev_was_pit = z in (14, 15)

        # Default ground floor on r=9
        grid[9, c0 : c0 + 4] = spec.CLS_GROUND

        if z == 0:
            # Open grass run with low coin line
            grid[7, c0 + 1] = spec.CLS_COIN
            grid[7, c0 + 2] = spec.CLS_COIN
        elif z == 1:
            # High 4-coin jump arc
            grid[6, c0 + 0] = spec.CLS_COIN
            grid[4, c0 + 1] = spec.CLS_COIN
            grid[4, c0 + 2] = spec.CLS_COIN
            grid[6, c0 + 3] = spec.CLS_COIN
        elif z == 2:
            # 3-step ascending cement staircase + summit coins
            grid[8, c0 + 1] = spec.CLS_CEMENT
            grid[7, c0 + 2] = spec.CLS_CEMENT
            grid[8, c0 + 2] = spec.CLS_CEMENT
            grid[6, c0 + 3] = spec.CLS_CEMENT
            grid[7, c0 + 3] = spec.CLS_CEMENT
            grid[8, c0 + 3] = spec.CLS_CEMENT
            grid[4, c0 + 2] = spec.CLS_COIN
            grid[3, c0 + 3] = spec.CLS_COIN
        elif z == 3:
            # Descending cement steps + floating ?(Coin)
            grid[6, c0 + 0] = spec.CLS_CEMENT
            grid[7, c0 + 0] = spec.CLS_CEMENT
            grid[8, c0 + 0] = spec.CLS_CEMENT
            grid[7, c0 + 1] = spec.CLS_CEMENT
            grid[8, c0 + 1] = spec.CLS_CEMENT
            grid[8, c0 + 2] = spec.CLS_CEMENT
            grid[4, c0 + 2] = spec.CLS_Q_COIN
        elif z == 4:
            # Classic ?-block + Turn-Block bridge (r=5)
            grid[5, c0 + 0] = spec.CLS_TURN
            grid[5, c0 + 1] = spec.CLS_Q_COIN
            grid[5, c0 + 2] = spec.CLS_TURN
            grid[5, c0 + 3] = spec.CLS_Q_COIN
            grid[3, c0 + 1] = spec.CLS_COIN
            grid[3, c0 + 2] = spec.CLS_COIN
        elif z == 5:
            # Double-deck floating sky bridge (r=5 lower, r=1 upper)
            grid[5, c0 + 0] = spec.CLS_TURN
            grid[5, c0 + 1] = spec.CLS_Q_COIN
            grid[5, c0 + 2] = spec.CLS_TURN
            grid[1, c0 + 1] = spec.CLS_TURN
            grid[1, c0 + 2] = spec.CLS_Q_COIN
            grid[1, c0 + 3] = spec.CLS_TURN
            grid[3, c0 + 1] = spec.CLS_COIN
            grid[3, c0 + 2] = spec.CLS_COIN
        elif z == 6:
            # Power-Up shrine: raised cement plinth + ?(PowerUp)
            grid[8, c0 + 1] = spec.CLS_CEMENT
            grid[8, c0 + 2] = spec.CLS_CEMENT
            grid[4, c0 + 1] = spec.CLS_TURN
            grid[4, c0 + 2] = spec.CLS_Q_PWR
            grid[2, c0 + 1] = spec.CLS_COIN
            grid[2, c0 + 2] = spec.CLS_COIN
        elif z == 7:
            # High Power-Up canopy with coin runway
            grid[5, c0 + 1] = spec.CLS_Q_PWR
            grid[5, c0 + 2] = spec.CLS_TURN
            grid[2, c0 + 0] = spec.CLS_COIN
            grid[2, c0 + 1] = spec.CLS_COIN
            grid[2, c0 + 2] = spec.CLS_COIN
            grid[2, c0 + 3] = spec.CLS_COIN
        elif z == 8:
            # Short green pipe (height 2: r=7..8) at cols 1..2
            grid[7:9, c0 + 1] = spec.CLS_PIPE_L
            grid[7:9, c0 + 2] = spec.CLS_PIPE_R
            grid[5, c0 + 1] = spec.CLS_COIN
            grid[5, c0 + 2] = spec.CLS_COIN
        elif z == 9:
            # Medium green pipe (height 3: r=6..8) at cols 1..2
            grid[6:9, c0 + 1] = spec.CLS_PIPE_L
            grid[6:9, c0 + 2] = spec.CLS_PIPE_R
            grid[4, c0 + 1] = spec.CLS_COIN
            grid[4, c0 + 2] = spec.CLS_COIN
        elif z == 10:
            # Tall green pipe (height 4: r=5..8) at cols 1..2
            grid[5:9, c0 + 1] = spec.CLS_PIPE_L
            grid[5:9, c0 + 2] = spec.CLS_PIPE_R
            grid[3, c0 + 1] = spec.CLS_COIN
            grid[3, c0 + 2] = spec.CLS_COIN
        elif z == 11:
            # Short green pipe at cols 0..1 + ?(Coin) at col 3
            grid[7:9, c0 + 0] = spec.CLS_PIPE_L
            grid[7:9, c0 + 1] = spec.CLS_PIPE_R
            grid[5, c0 + 3] = spec.CLS_Q_COIN
        elif z == 12:
            # Elevated grass plateau (r=6..9) + floating coins above
            grid[6:10, c0 : c0 + 4] = spec.CLS_GROUND
            grid[4, c0 + 1] = spec.CLS_COIN
            grid[4, c0 + 2] = spec.CLS_COIN
        elif z == 13:
            # High grass mesa (r=7..9) + Turn/Q blocks above (r=3)
            grid[7:10, c0 : c0 + 4] = spec.CLS_GROUND
            grid[3, c0 + 1] = spec.CLS_TURN
            grid[3, c0 + 2] = spec.CLS_Q_COIN
        elif z == 14:
            # 2-tile canyon pit (cols 1..2 open) with high coin arc
            grid[9, c0 + 1] = spec.CLS_SKY
            grid[9, c0 + 2] = spec.CLS_SKY
            grid[6, c0 + 1] = spec.CLS_COIN
            grid[6, c0 + 2] = spec.CLS_COIN
        else:  # z == 15
            # 2-tile canyon pit with floating Turn-Block bridge overhead (r=5)
            grid[9, c0 + 1] = spec.CLS_SKY
            grid[9, c0 + 2] = spec.CLS_SKY
            grid[5, c0 + 1] = spec.CLS_TURN
            grid[5, c0 + 2] = spec.CLS_TURN
            grid[3, c0 + 1] = spec.CLS_COIN
            grid[3, c0 + 2] = spec.CLS_COIN

    return grid, z_seq


def build_corpus(num_stages: int = 80, seed: int = 1990) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build exact per-tile training dataset from clean-room procedural SMW stages."""
    rng = np.random.default_rng(seed)
    total = num_stages * spec.SMW_FORGE_COLS * spec.SMW_FORGE_PLAY_ROWS
    xs = np.zeros((total, spec.NN_IN_DIM), dtype=np.float32)
    ys = np.zeros(total, dtype=np.int64)
    rows = np.zeros(total, dtype=np.int32)
    idx = 0
    for _ in range(num_stages):
        grid, z_seq = generate_training_stage(rng)
        for col in range(spec.SMW_FORGE_COLS):
            z_nib = int(z_seq[col >> 2])
            for r in range(spec.SMW_FORGE_PLAY_ROWS):
                above = int(grid[r - 1, col]) if r > 0 else spec.CLS_SKY
                left = int(grid[r, col - 1]) if col > 0 else (spec.CLS_GROUND if r == 9 else spec.CLS_SKY)
                xs[idx] = build_tile_features(r, col & 3, above, left, z_nib)
                ys[idx] = int(grid[r, col])
                rows[idx] = r
                idx += 1
    return xs, ys, rows


class SMWPerTileQATNet(nn.Module):
    """QAT PyTorch model matching the 65C816 per-tile integer kernel."""

    def __init__(self) -> None:
        super().__init__()
        self.w1 = nn.Parameter(torch.randn(spec.NN_HID_DIM, spec.NN_IN_DIM) * 8.0)
        self.b1 = nn.Parameter(torch.zeros(spec.NN_HID_DIM))
        self.w2 = nn.Parameter(torch.randn(spec.NN_OUT_DIM, spec.NN_HID_DIM) * 3.0)
        self.b2 = nn.Parameter(torch.zeros(spec.NN_OUT_DIM))

    @staticmethod
    def _ste_clamp_round(t: torch.Tensor, lo: float, hi: float) -> torch.Tensor:
        q = torch.round(torch.clamp(t, lo, hi))
        return t + (q - t).detach()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w1q = self._ste_clamp_round(self.w1, -spec.NN_W1_SCALE, spec.NN_W1_SCALE)
        b1q = self._ste_clamp_round(self.b1, -spec.NN_B1_SCALE, spec.NN_B1_SCALE)
        w2q = self._ste_clamp_round(self.w2, -spec.NN_W2_SCALE, spec.NN_W2_SCALE)
        b2q = self._ste_clamp_round(self.b2, -spec.NN_B2_SCALE, spec.NN_B2_SCALE)

        acc1 = torch.matmul(x, w1q.t()) + b1q
        h = torch.clamp(torch.relu(acc1) / float(1 << spec.NN_SHIFT1), 0.0, 15.0)
        h = h + (torch.floor(h) - h).detach()
        return torch.matmul(h, w2q.t()) + b2q

    def export_quantized(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        with torch.no_grad():
            w1 = torch.round(torch.clamp(self.w1, -spec.NN_W1_SCALE, spec.NN_W1_SCALE)).to(torch.int8).numpy()
            b1 = torch.round(torch.clamp(self.b1, -spec.NN_B1_SCALE, spec.NN_B1_SCALE)).to(torch.int8).numpy()
            w2 = torch.round(torch.clamp(self.w2, -spec.NN_W2_SCALE, spec.NN_W2_SCALE)).to(torch.int8).numpy()
            b2 = torch.round(torch.clamp(self.b2, -spec.NN_B2_SCALE, spec.NN_B2_SCALE)).to(torch.int8).numpy()
        return w1, b1, w2, b2


def apply_minimal_guardrail(raw_grid: np.ndarray) -> tuple[np.ndarray, int]:
    """Minimal 65C816-exact safety guardrail (bit-exact with assembly).

    Only enforces:
      1. Solid floor on first 2 and last 2 columns (safe spawn & goal approach).
      2. Max 2 consecutive pit columns (always jumpable in SMW).
      3. Every PIPE_L is paired with PIPE_R on the right and grounded to row 9.
    Returns (repaired_grid, num_tiles_edited).
    """
    grid = raw_grid.copy()
    edits = 0
    rows, cols = grid.shape

    # 1. Pipe pairing & grounding pass (matches 65C816 guardrail)
    for col in range(cols):
        for r in range(rows - 1):
            t = int(grid[r, col])
            if t == spec.CLS_PIPE_L:
                if col >= cols - 1:
                    grid[r, col] = spec.CLS_SKY
                    edits += 1
                else:
                    if int(grid[r, col + 1]) != spec.CLS_PIPE_R:
                        grid[r, col + 1] = spec.CLS_PIPE_R
                        edits += 1
                    if int(grid[r + 1, col]) != spec.CLS_PIPE_L and r + 1 < rows - 1:
                        grid[r + 1, col] = spec.CLS_PIPE_L
                        edits += 1
                    if int(grid[r + 1, col + 1]) != spec.CLS_PIPE_R and r + 1 < rows - 1:
                        grid[r + 1, col + 1] = spec.CLS_PIPE_R
                        edits += 1
            elif t == spec.CLS_PIPE_R:
                if col == 0 or int(grid[r, col - 1]) != spec.CLS_PIPE_L:
                    grid[r, col] = spec.CLS_SKY
                    edits += 1

    # 2. Floor & max-2-pit guardrail on row 9
    pit_run = 0
    for col in range(cols):
        must_be_solid = (
            col < 2
            or col >= cols - 2
            or int(grid[8, col]) in (spec.CLS_PIPE_L, spec.CLS_PIPE_R)
            or pit_run >= 2
        )
        if int(grid[9, col]) != spec.CLS_GROUND:
            if must_be_solid:
                grid[9, col] = spec.CLS_GROUND
                edits += 1
                pit_run = 0
            else:
                if int(grid[9, col]) != spec.CLS_SKY:
                    grid[9, col] = spec.CLS_SKY
                    edits += 1
                pit_run += 1
        else:
            pit_run = 0

    return grid, edits


def check_stage_playable(grid: np.ndarray) -> bool:
    """Strict 2D Mario kinematic reachability check across all 112 columns."""
    rows, cols = grid.shape
    solid = (grid != spec.CLS_SKY) & (grid != spec.CLS_COIN)
    # Mario starts standing on row 9 (feet at row 8) at col 0
    if not solid[9, 0]:
        return False
    reachable = np.zeros((rows, cols), dtype=bool)
    # Mark starting standing positions in col 0 (empty tile with solid tile below)
    for r in range(rows - 1):
        if not solid[r, 0] and solid[r + 1, 0]:
            reachable[r, 0] = True
    # Forward reachability DP (SMW Mario can jump up 4 tiles and cross 4-tile gaps)
    for col in range(cols):
        # Allow vertical drops within same column
        for r in range(1, rows - 1):
            if reachable[r - 1, col] and not solid[r, col]:
                reachable[r, col] = True
        for r in range(rows - 1):
            if not reachable[r, col]:
                continue
            for dx in range(1, 5):
                nc = col + dx
                if nc >= cols:
                    break
                # Can land anywhere from r-4 (jump up 4) down to rows-2
                for nr in range(max(0, r - 4), rows - 1):
                    if not solid[nr, nc] and solid[nr + 1, nc]:
                        reachable[nr, nc] = True
    return bool(np.any(reachable[:, cols - 1]))


def check_pipe_integrity(grid: np.ndarray) -> bool:
    """Return True iff every PIPE_L is paired with PIPE_R and reaches row 8 above solid floor."""
    rows, cols = grid.shape
    for col in range(cols):
        for r in range(rows - 1):
            t = int(grid[r, col])
            if t == spec.CLS_PIPE_L:
                if col + 1 >= cols or int(grid[r, col + 1]) != spec.CLS_PIPE_R:
                    return False
                if r < rows - 2 and int(grid[r + 1, col]) != spec.CLS_PIPE_L:
                    return False
                if r == rows - 2 and int(grid[rows - 1, col]) != spec.CLS_GROUND:
                    return False
            elif t == spec.CLS_PIPE_R:
                if col == 0 or int(grid[r, col - 1]) != spec.CLS_PIPE_L:
                    return False
    return True


def rollout_stage_exact(
    seed_u16: int,
    w1: np.ndarray,
    b1: np.ndarray,
    w2: np.ndarray,
    b2: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Run exact closed-loop autoregressive 1,120-tile neural rollout matching 65C816."""
    lfsr = seed_u16 & 0xFFFF
    if lfsr == 0:
        lfsr = 0x1990

    raw = np.zeros((spec.SMW_FORGE_PLAY_ROWS, spec.SMW_FORGE_COLS), dtype=np.int32)
    z_nib = 0
    for col in range(spec.SMW_FORGE_COLS):
        if (col & 3) == 0:
            bit0 = lfsr & 1
            lfsr >>= 1
            if bit0:
                lfsr ^= 0xB400
            z_nib = (lfsr ^ (lfsr >> 4)) & 0x0F
        for r in range(spec.SMW_FORGE_PLAY_ROWS):
            above = int(raw[r - 1, col]) if r > 0 else spec.CLS_SKY
            left = int(raw[r, col - 1]) if col > 0 else (spec.CLS_GROUND if r == 9 else spec.CLS_SKY)
            x = build_tile_features(r, col & 3, above, left, z_nib)
            cls_id, _, _ = smw_tile_nn_forward_exact(x, w1, b1, w2, b2)
            raw[r, col] = cls_id

    repaired, edits = apply_minimal_guardrail(raw)
    return raw, repaired, edits, lfsr


def train_and_save(out_path: Path, epochs: int = 220, seed: int = 1990) -> dict[str, float]:
    torch.manual_seed(seed)
    np.random.seed(seed)

    xs_np, ys_np, rows_np = build_corpus(num_stages=80, seed=seed)
    xs = torch.from_numpy(xs_np)
    ys = torch.from_numpy(ys_np)

    # Row-wise majority baseline for honest comparison
    row_maj_correct = 0
    for r in range(spec.SMW_FORGE_PLAY_ROWS):
        mask = rows_np == r
        counts = np.bincount(ys_np[mask], minlength=spec.NUM_TILE_CLASSES)
        row_maj_correct += int(counts.max())
    row_maj_acc = row_maj_correct / len(ys_np)

    # Upweight rarer structural tiles (pipes, powerups, ?-blocks, stairs) so the net nails them!
    cls_counts = np.bincount(ys_np, minlength=spec.NUM_TILE_CLASSES).astype(np.float32)
    cls_weights = np.clip((len(ys_np) / (spec.NUM_TILE_CLASSES * np.maximum(cls_counts, 1.0))) ** 0.60, 0.5, 6.0)
    cls_weights[spec.CLS_PIPE_L] *= 1.5
    cls_weights[spec.CLS_PIPE_R] *= 1.5
    criterion = nn.CrossEntropyLoss(weight=torch.from_numpy(cls_weights))

    model = SMWPerTileQATNet()
    opt = torch.optim.Adam(model.parameters(), lr=0.08)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs, eta_min=0.004)

    batch_size = 4096
    n_samples = len(xs_np)
    for _ in range(epochs):
        perm = torch.randperm(n_samples)
        for start in range(0, n_samples, batch_size):
            idx = perm[start : start + batch_size]
            opt.zero_grad()
            logits = model(xs[idx]) / 14.0
            loss = criterion(logits, ys[idx])
            loss.backward()
            opt.step()
        sched.step()

    w1, b1, w2, b2 = model.export_quantized()

    # Exact integer teacher-forced accuracy on held-out corpus
    val_x, val_y, _ = build_corpus(num_stages=8, seed=seed + 77)
    # Fast vectorized check matching exact integer arithmetic
    h_all = np.maximum(0, (val_x @ w1.T + b1).astype(np.int32)) >> spec.NN_SHIFT1
    h_all = np.minimum(15, h_all)
    logits_all = (h_all @ w2.T + b2).astype(np.int32)
    preds_all = np.argmax(logits_all, axis=1)
    exact_acc = float(np.mean(preds_all == val_y))

    # Closed-loop autoregressive rollout audit across 32 full 1,120-tile stages!
    n_eval = 32
    raw_play = 0
    rep_play = 0
    raw_pipe_ok = 0
    total_edits = 0
    classes_seen = set()
    for s_idx in range(n_eval):
        seed_u16 = (0x1990 + s_idx * 0x0137) & 0xFFFF
        raw, rep, edits, _ = rollout_stage_exact(seed_u16, w1, b1, w2, b2)
        if check_stage_playable(raw):
            raw_play += 1
        if check_stage_playable(rep):
            rep_play += 1
        if check_pipe_integrity(raw):
            raw_pipe_ok += 1
        total_edits += edits
        classes_seen.update(int(v) for v in np.unique(raw))

    edit_rate = total_edits / (n_eval * spec.SMW_TOTAL_NEURAL_TILES)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(out_path, w1=w1, b1=b1, w2=w2, b2=b2)

    metrics = {
        "exact_acc": exact_acc,
        "row_maj_acc": row_maj_acc,
        "raw_playability": raw_play / n_eval,
        "rep_playability": rep_play / n_eval,
        "raw_pipe_ok": raw_pipe_ok / n_eval,
        "guardrail_edit_rate": edit_rate,
        "classes_used": float(len(classes_seen)),
        "weight_bytes": float(w1.size + b1.size + w2.size + b2.size),
    }
    print(f"Saved {int(metrics['weight_bytes'])}-byte Per-Tile 65C816 neural weights to {out_path}")
    print(
        f"  Metrics : per_tile_acc={exact_acc*100:.1f}% (vs row_majority={row_maj_acc*100:.1f}%, uniform=11.1%), "
        f"classes={len(classes_seen)}/{spec.NUM_TILE_CLASSES}, "
        f"raw_playable={raw_play}/{n_eval} ({raw_play/n_eval*100:.1f}%), "
        f"raw_pipe_ok={raw_pipe_ok}/{n_eval} ({raw_pipe_ok/n_eval*100:.1f}%), "
        f"guardrail_edits={edit_rate*100:.2f}%, repaired_playable={rep_play}/{n_eval}"
    )
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Train Per-Tile 65C816 SMW Neural Level Generator.")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "weights" / "smw_neural_633b.npz",
    )
    parser.add_argument("--epochs", type=int, default=220)
    parser.add_argument("--seed", type=int, default=1990)
    args = parser.parse_args()
    train_and_save(args.out, epochs=args.epochs, seed=args.seed)


if __name__ == "__main__":
    main()
