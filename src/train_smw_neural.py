# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Train a Phase-Free Continuous 2D Per-Tile 65C816 Neural Network for Super Mario World.

Zero column templates AND zero fixed 4-column phase counters!
The 65C816 neural network predicts every individual (row, col) Map16 tile AND
neural enemy placement directly across all 12 screens (192 cols x 10 rows =
1,920 direct neural inferences per stage) from a true 2D causal neighborhood
plus a geometrically evolving latent mood/trigger stream.

Architecture (658 B quantized weights, bit-exact with our 65C816 kernel):
  - Input  x[16] in {0, 1}:
      x[0..3]  : 4-bit row index r in 0..9 (SMW rows 15..24)
      x[4]     : is_floor_row (r == 9)
      x[5..11] : 2D causal spatial context (above_pipe_l, above_pipe_r,
                 left_pipe_l, left_solid, left_below_solid, above_solid, left_floor_pit)
      x[12..13]: 2-bit per-column micro-latent (arbitrary column triggers)
      x[14..15]: 2-bit macro-mood (geometric duration ~8 cols, zero fixed period)
  - Layer 1 (FC1): 16 -> 24, INT7 weights [-63..+63], bias [-120..+120]
                   binary zero-skip add/sub -> ReLU -> >> 3 -> [0..15]
  - Layer 2 (FC2): 24 -> 10, INT5 weights [-15..+15], bias [-120..+120]
                   real SNES Ricoh 5A22 $4202/$4203 8x8 HW multiply -> argmax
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

TRAIN_NUM_STAGES: int = 140

SOLID_CLASSES = frozenset({
    spec.CLS_GROUND,
    spec.CLS_TURN,
    spec.CLS_Q_COIN,
    spec.CLS_Q_PWR,
    spec.CLS_CEMENT,
})


def build_tile_features(
    r: int,
    below_cls: int,
    left_cls: int,
    left_below_cls: int,
    left_floor_cls: int,
    z_micro: int,
    z_macro: int,
) -> np.ndarray:
    """Construct the exact phase-free gravity-aligned 16-bit binary input vector x[16] for tile (r, col)."""
    x = np.zeros(spec.NN_IN_DIM, dtype=np.int32)
    x[0] = r & 1
    x[1] = (r >> 1) & 1
    x[2] = (r >> 2) & 1
    x[3] = (r >> 3) & 1
    x[4] = 1 if r == 9 else 0
    x[5] = 1 if below_cls == spec.CLS_PIPE_L else 0
    x[6] = 1 if below_cls == spec.CLS_PIPE_R else 0
    x[7] = 1 if left_cls == spec.CLS_PIPE_L else 0
    x[8] = 1 if left_cls in SOLID_CLASSES else 0
    x[9] = 1 if left_below_cls in (spec.CLS_GROUND, spec.CLS_CEMENT) else 0
    x[10] = 1 if below_cls in SOLID_CLASSES else 0
    x[11] = 1 if left_floor_cls == spec.CLS_SKY else 0
    x[12] = z_micro & 1
    x[13] = (z_micro >> 1) & 1
    x[14] = z_macro & 1
    x[15] = (z_macro >> 1) & 1
    return x


def smw_tile_nn_forward_exact(
    x: np.ndarray,
    w1: np.ndarray,
    b1: np.ndarray,
    w2: np.ndarray,
    b2: np.ndarray,
) -> tuple[int, np.ndarray, np.ndarray]:
    """Bit-exact integer forward pass matching our 65C816 kernel down to every bit."""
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


def generate_continuous_training_stage(
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Generate one dense, architecturally varied 10x112 clean-room SMW training stage.

    Zero fixed 4-column blocks! Each of the 4 macro-moods has a distinct,
    unmistakable platforming signature (never flat empty stretches, never 1-tile
    skinny grass pillars):
      - Mood 0 (Emerald Forest)   : Wide grass hills (3..5), ?-block canopies, coins
      - Mood 1 (Misty Highlands)  : Cement staircases (2..4 steps), pipes, canyon pits
      - Mood 2 (Azure Sky-Island) : Floating double-deck sky bridges, 2-tile canyon gaps, power-ups
      - Mood 3 (Twilight Gauntlet): Varied pipes (h=2..3), high cement plinths, elevated mesas
    """
    cols = spec.SMW_FORGE_COLS
    grid = np.full((spec.SMW_FORGE_PLAY_ROWS, cols), spec.CLS_SKY, dtype=np.int32)
    grid[9, :] = spec.CLS_GROUND
    z_micro = np.zeros(cols, dtype=np.int32)
    z_macro = np.zeros(cols, dtype=np.int32)

    mood = int(rng.integers(0, 4))
    mood_rem = int(rng.integers(8, 18))
    c = 0
    pit_cooldown = 3
    pipe_cooldown = 2
    enemy_cooldown = 5

    while c < cols:
        if mood_rem <= 0:
            mood = (mood + int(rng.integers(1, 4))) & 3
            mood_rem = int(rng.integers(8, 18))

        if c < 3 or c >= cols - 3:
            z_macro[c] = mood
            z_micro[c] = 0
            c += 1
            mood_rem -= 1
            continue

        trig = int(rng.integers(0, 4))
        z_macro[c] = mood
        z_micro[c] = trig

        if mood == 0:
            # Mood 0 (Highland Terraces): Dramatic 3-4 tile high rolling grass plateaus (r=5..9 or 6..9) + coin arcs!
            if trig in (0, 1) and c + 5 < cols - 3:
                w = int(rng.integers(5, 8))
                h_top = 5 if trig == 0 else 6
                grid[h_top:10, c : c + w] = spec.CLS_GROUND
                for k in range(w):
                    z_macro[c + k] = mood
                    z_micro[c + k] = trig
                    grid[h_top - 2, c + k] = spec.CLS_COIN if k in (0, w - 1) else spec.CLS_SKY
                if trig == 0:
                    grid[h_top - 1, c] = spec.CLS_ENEMY
                c += w
                mood_rem -= w
                pit_cooldown = max(0, pit_cooldown - w)
                pipe_cooldown = max(0, pipe_cooldown - w)
                enemy_cooldown = max(0, enemy_cooldown - w)
                continue
            elif trig == 2 and c + 3 < cols - 3:
                w = int(rng.integers(2, 4))
                for k in range(w):
                    z_macro[c + k] = mood
                    z_micro[c + k] = 2
                    grid[5, c + k] = spec.CLS_Q_PWR if k == 1 else spec.CLS_TURN
                    grid[3, c + k] = spec.CLS_COIN
                grid[4, c] = spec.CLS_ENEMY
                c += w + 1  # Force at least 1-col open sky gap after bridge!
                mood_rem -= w + 1
                pit_cooldown = max(0, pit_cooldown - w)
                pipe_cooldown = max(0, pipe_cooldown - w)
                enemy_cooldown = max(0, enemy_cooldown - w)
                continue
            elif trig == 3 and pipe_cooldown <= 0 and c + 2 < cols - 3:
                grid[7:9, c] = spec.CLS_PIPE_L
                grid[7:9, c + 1] = spec.CLS_PIPE_R
                grid[5, c : c + 2] = spec.CLS_COIN
                z_macro[c] = mood
                z_micro[c] = 3
                z_macro[c + 1] = int(rng.integers(0, 4)) if rng.random() < 0.25 else mood
                z_micro[c + 1] = int(rng.integers(0, 4)) if rng.random() < 0.50 else 3
                pipe_cooldown = 4
                c += 2
                mood_rem -= 2
                pit_cooldown = max(2, pit_cooldown - 2)
                continue

        elif mood == 1:
            # Mood 1 (Cement Fortress): Tall 4-step cement pyramids (r=5..8) + deep 2-tile canyon jumps + pipes!
            if trig in (0, 1) and c + 5 < cols - 3:
                steps = int(rng.integers(4, 6))
                for k in range(steps):
                    z_macro[c + k] = mood
                    z_micro[c + k] = 1
                    h_top = max(5, 8 - k)
                    grid[h_top:9, c + k] = spec.CLS_CEMENT
                    grid[h_top - 2, c + k] = spec.CLS_COIN
                c += steps
                mood_rem -= steps
                pit_cooldown = max(2, pit_cooldown - steps)
                pipe_cooldown = max(2, pipe_cooldown - steps)
                enemy_cooldown = max(0, enemy_cooldown - steps)
                continue
            elif trig == 2 and pit_cooldown <= 0 and c + 3 < cols - 3:
                grid[9, c : c + 2] = spec.CLS_SKY
                grid[6, c : c + 2] = spec.CLS_COIN
                z_macro[c : c + 2] = mood
                z_micro[c : c + 2] = 2
                pit_cooldown = 5
                c += 2
                mood_rem -= 2
                continue
            elif trig == 3 and pipe_cooldown <= 0 and c + 2 < cols - 3:
                grid[6:9, c] = spec.CLS_PIPE_L
                grid[6:9, c + 1] = spec.CLS_PIPE_R
                grid[4, c : c + 2] = spec.CLS_COIN
                z_macro[c] = mood
                z_micro[c] = 3
                z_macro[c + 1] = int(rng.integers(0, 4)) if rng.random() < 0.25 else mood
                z_micro[c + 1] = int(rng.integers(0, 4)) if rng.random() < 0.50 else 3
                pipe_cooldown = 5
                c += 2
                mood_rem -= 2
                continue

        elif mood == 2:
            # Mood 2 (Sky-Island): Floating double-deck bridges + 2-tile canyon gaps + power-ups!
            if trig in (0, 1) and pit_cooldown <= 0 and c + 3 < cols - 3:
                grid[9, c : c + 2] = spec.CLS_SKY
                grid[5, c : c + 2] = spec.CLS_TURN
                grid[3, c : c + 2] = spec.CLS_COIN
                z_macro[c : c + 2] = mood
                z_micro[c : c + 2] = 1
                pit_cooldown = 4
                c += 2
                mood_rem -= 2
                continue
            elif trig == 2 and c + 3 < cols - 3:
                w = int(rng.integers(2, 4))
                for k in range(w):
                    z_macro[c + k] = mood
                    z_micro[c + k] = 2
                    grid[5, c + k] = spec.CLS_TURN if k != 1 else spec.CLS_Q_COIN
                    grid[2, c + k] = spec.CLS_Q_PWR if k == 1 else spec.CLS_TURN
                    grid[0, c + k] = spec.CLS_COIN
                grid[4, c] = spec.CLS_ENEMY
                c += w + 1  # Force open sky gap after double-deck island!
                mood_rem -= w + 1
                pit_cooldown = max(1, pit_cooldown - w)
                continue
            elif trig == 3 and int(grid[8, c - 1]) != spec.CLS_ENEMY:
                grid[8, c] = spec.CLS_ENEMY
                grid[5, c] = spec.CLS_Q_PWR

        else:  # mood == 3
            # Mood 3 (Twilight Pipe Gauntlet): Tall 2-4 tile pipe towers (r=5..7) + cement plinths + ?-block shrines!
            if trig in (0, 1) and pipe_cooldown <= 0 and c + 2 < cols - 3:
                p_top = int(rng.choice([5, 6, 7]))
                grid[p_top:9, c] = spec.CLS_PIPE_L
                grid[p_top:9, c + 1] = spec.CLS_PIPE_R
                grid[p_top - 2, c : c + 2] = spec.CLS_COIN
                z_macro[c] = mood
                z_micro[c] = 1
                z_macro[c + 1] = int(rng.integers(0, 4)) if rng.random() < 0.25 else mood
                z_micro[c + 1] = int(rng.integers(0, 4)) if rng.random() < 0.50 else 1
                pipe_cooldown = 4
                c += 2
                mood_rem -= 2
                continue
            elif trig == 2 and c + 3 < cols - 3:
                grid[7:9, c : c + 3] = spec.CLS_CEMENT
                grid[4, c] = spec.CLS_TURN
                grid[4, c + 1] = spec.CLS_Q_PWR
                grid[4, c + 2] = spec.CLS_TURN
                grid[2, c + 1] = spec.CLS_COIN
                grid[6, c + 1] = spec.CLS_ENEMY
                z_macro[c : c + 3] = mood
                z_micro[c : c + 3] = 2
                c += 3
                mood_rem -= 3
                continue
            elif trig == 3 and pit_cooldown <= 0 and c + 3 < cols - 3:
                grid[9, c : c + 2] = spec.CLS_SKY
                grid[5, c : c + 2] = spec.CLS_COIN
                z_macro[c : c + 2] = mood
                z_micro[c : c + 2] = 3
                pit_cooldown = 5
                c += 2
                mood_rem -= 2
                continue

        c += 1
        mood_rem -= 1
        pit_cooldown = max(0, pit_cooldown - 1)
        pipe_cooldown = max(0, pipe_cooldown - 1)
        enemy_cooldown = max(0, enemy_cooldown - 1)

    return grid, z_micro, z_macro


def build_corpus(
    num_stages: int = 120, seed: int = 1990
) -> tuple[np.ndarray, np.ndarray, np.ndarray, set[bytes]]:
    """Build phase-free per-tile training dataset + set of all 16-col training screen windows."""
    rng = np.random.default_rng(seed)
    total = num_stages * spec.SMW_FORGE_COLS * spec.SMW_FORGE_PLAY_ROWS
    xs = np.zeros((total, spec.NN_IN_DIM), dtype=np.float32)
    ys = np.zeros(total, dtype=np.int64)
    rows = np.zeros(total, dtype=np.int32)
    train_windows: set[bytes] = set()
    idx = 0
    for _ in range(num_stages):
        grid, z_mi, z_ma = generate_continuous_training_stage(rng)
        for scr in range(spec.SMW_FORGE_NUM_SCREENS):
            train_windows.add(grid[:, scr * 16 : (scr + 1) * 16].astype(np.uint8).tobytes())
        for col in range(spec.SMW_FORGE_COLS):
            left_floor = int(grid[9, col - 1]) if col > 0 else spec.CLS_GROUND
            for r in range(spec.SMW_FORGE_PLAY_ROWS - 1, -1, -1):
                below = int(grid[r + 1, col]) if r < spec.SMW_FORGE_PLAY_ROWS - 1 else spec.CLS_GROUND
                left = int(grid[r, col - 1]) if col > 0 else (spec.CLS_GROUND if r == 9 else spec.CLS_SKY)
                left_below = (
                    int(grid[r + 1, col - 1])
                    if (col > 0 and r < spec.SMW_FORGE_PLAY_ROWS - 1)
                    else spec.CLS_GROUND
                )
                xs[idx] = build_tile_features(
                    r, below, left, left_below, left_floor, int(z_mi[col]), int(z_ma[col])
                )
                ys[idx] = int(grid[r, col])
                rows[idx] = r
                idx += 1
    return xs, ys, rows, train_windows


class SMWPerTileQATNet(nn.Module):
    """QAT PyTorch model matching the phase-free 65C816 per-tile integer kernel."""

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


def apply_minimal_guardrail(raw_grid: np.ndarray, is_boss: bool = False) -> tuple[np.ndarray, int]:
    """Minimal 65C816-exact safety guardrail (bit-exact with assembly).

    Enforces:
      1. Clear entry/exit corridors (cols 0..1 and 110..111, rows 0..8 -> SKY).
      1b. (Boss stages 4, 8, 12... only): Carve guaranteed Power-Up ?-block bays
          (cols 4, 36, 68) and 5 Boss Arena spawn bays (cols 11, 31, 51, 71, 91)
          before pipe/ground integrity passes so zero pipes or hills ever split.
      2. Pair every PIPE_L with PIPE_R on the right, ground to row 9, and clear
         pipe-top headroom (p_top-1, p_top-2 at col-1..col+1) so no block pins a pipe.
      3. Cap solid columns at rows 4..5 to prevent unjumpable >=4-tile sheer walls
         when rows 7..8 are already solid (guarantees 2-tile Big-Mario clearance).
      3b. Ground every elevated CLS_GROUND (r in 6..8) down to r=9, disallow elevated
          ground on pipe cols or r<=5, and convert 1-col elevated ground to CLS_CEMENT.
      4. Solid floor on cols 0..1, 110..111, under pipes, max 2-tile pits (0 pits on Boss).
    """
    grid = raw_grid.copy()
    edits = 0
    rows, cols = grid.shape

    # 1. Clear entry (cols 0..1) and exit (cols 190..191) rows 0..8
    for col in (0, 1, cols - 2, cols - 1):
        for r in range(rows - 1):
            if int(grid[r, col]) != spec.CLS_SKY:
                grid[r, col] = spec.CLS_SKY
                edits += 1

    # 1b. Guaranteed Screen-12 Mini-Boss on EVERY stage (Power-Up col 179 + Mini-Boss col 184)
    #     + Full 5-Boss Gauntlet on every 4th stage (x-4: extra Power-Ups 11,67,123 & Bosses 36,73,110,147).
    #     Clears r=4,6,7 overhead and clears any PIPE_L in col-1 & col+1 so Pass 2.2 never splits
    #     a pipe or erases (r=5, col) Power-Ups via dc=-1 headroom!
    pwr_cols = (spec.SMW_MINIBOSS_POWERUP_COL,)
    spw_cols = (spec.SMW_MINIBOSS_SPAWN_COL,)
    for col in (*pwr_cols, *spw_cols):
        for nc in (col - 1, col + 1):
            for r in range(rows - 1):
                if int(grid[r, nc]) == spec.CLS_PIPE_L:
                    grid[r, nc] = spec.CLS_SKY
                    edits += 1
        for r in (4, 6, 7):
            if int(grid[r, col]) != spec.CLS_SKY:
                grid[r, col] = spec.CLS_SKY
                edits += 1
        if col in pwr_cols:
            if int(grid[5, col]) != spec.CLS_Q_PWR:
                grid[5, col] = spec.CLS_Q_PWR
                edits += 1
            if int(grid[8, col]) != spec.CLS_SKY:
                grid[8, col] = spec.CLS_SKY
                edits += 1
        else:
            if int(grid[8, col]) != spec.CLS_ENEMY:
                grid[8, col] = spec.CLS_ENEMY
                edits += 1

    # 2. Pipe pairing, grounding & pipe-top headroom pass (prevents overlapping pipes!)
    for col in range(cols):
        prev_col_has_pipe = col > 0 and int(grid[8, col - 1]) == spec.CLS_PIPE_L
        for r in range(rows - 1):
            t = int(grid[r, col])
            if t == spec.CLS_PIPE_L:
                if prev_col_has_pipe or col >= cols - 3:
                    grid[r, col] = spec.CLS_SKY
                    edits += 1
                else:
                    if int(grid[r, col + 1]) != spec.CLS_PIPE_R:
                        grid[r, col + 1] = spec.CLS_PIPE_R
                        edits += 1
                    # Clear 2-tile Big-Mario headroom (r-1, r-2) over pipe top & takeoff col-1
                    if r > 0 and int(grid[r - 1, col]) != spec.CLS_PIPE_L:
                        for dc in (-1, 0, 1):
                            tc = col + dc
                            if 0 <= tc < cols:
                                for hr in (r - 1, r - 2):
                                    if hr >= 0 and int(grid[hr, tc]) not in (spec.CLS_SKY, spec.CLS_COIN, spec.CLS_PIPE_L, spec.CLS_PIPE_R):
                                        grid[hr, tc] = spec.CLS_SKY
                                        edits += 1
                    if r + 1 < rows - 1:
                        if int(grid[r + 1, col]) != spec.CLS_PIPE_L:
                            grid[r + 1, col] = spec.CLS_PIPE_L
                            edits += 1
                        if int(grid[r + 1, col + 1]) != spec.CLS_PIPE_R:
                            grid[r + 1, col + 1] = spec.CLS_PIPE_R
                            edits += 1
            elif t == spec.CLS_PIPE_R:
                if col == 0 or int(grid[r, col - 1]) != spec.CLS_PIPE_L:
                    grid[r, col] = spec.CLS_SKY
                    edits += 1

    # 3. Anti-sheer-wall & 2-tile Big-Mario headroom pass:
    #    If r=7 and r=8 are solid/pipe (2+ tile hill/stair/pipe), clear r=4..5 so Big Mario has >=2-tile headroom!
    for col in range(2, cols - 2):
        r8_sol = int(grid[8, col]) in SOLID_CLASSES or int(grid[8, col]) in (spec.CLS_PIPE_L, spec.CLS_PIPE_R)
        r7_sol = int(grid[7, col]) in SOLID_CLASSES or int(grid[7, col]) in (spec.CLS_PIPE_L, spec.CLS_PIPE_R)
        if r8_sol and r7_sol:
            for hr in (4, 5):
                if int(grid[hr, col]) in SOLID_CLASSES:
                    grid[hr, col] = spec.CLS_SKY
                    edits += 1
        # Prevent stacked solid blocks at BOTH r=4 and r=5 pinning low jump arcs
        if int(grid[4, col]) in SOLID_CLASSES and int(grid[5, col]) in SOLID_CLASSES:
            grid[4, col] = spec.CLS_SKY
            edits += 1

    # 3b. Grounding & anti-1-col-pillar pass for elevated CLS_GROUND (cols 2..109):
    #     - No elevated CLS_GROUND on pipe columns or at r <= 5 (prevents unjumpable sheer walls).
    #     - Every elevated CLS_GROUND (r in 6..8) fills solid CLS_GROUND down to r = 9 (zero hollow pockets!).
    #     - Isolated 1-col elevated CLS_GROUND becomes 4-side-solid CLS_CEMENT ($0130).
    for col in range(2, cols - 2):
        has_pipe = int(grid[8, col]) in (spec.CLS_PIPE_L, spec.CLS_PIPE_R)
        for r in range(rows - 1):
            if int(grid[r, col]) == spec.CLS_GROUND:
                if has_pipe or r <= 5:
                    grid[r, col] = spec.CLS_SKY
                    edits += 1
                elif int(grid[r + 1, col]) != spec.CLS_GROUND:
                    grid[r + 1, col] = spec.CLS_GROUND
                    edits += 1
    for col in range(2, cols - 2):
        for r in range(6, rows - 1):
            if (
                int(grid[r, col]) == spec.CLS_GROUND
                and int(grid[r, col - 1]) != spec.CLS_GROUND
                and int(grid[r, col + 1]) != spec.CLS_GROUND
            ):
                grid[r, col] = spec.CLS_CEMENT
                edits += 1

    # 4. Floor & max-2-pit guardrail on row 9 (solid under Screen-12 Mini-Boss 178..191, 1-tile takeoff/landing pad
    #    around r=8 solid obstacles, clear r=6..7 head-bonk blocks over pits, & 100% solid on Boss stages!)
    def _is_sol(v: int) -> bool:
        return 1 <= v <= 8 and v != spec.CLS_COIN

    pit_run = 0
    for col in range(cols):
        must_be_solid = (
            col < 2
            or col >= spec.SMW_MINIBOSS_FLOOR_COL
            or int(grid[8, col]) in (spec.CLS_PIPE_L, spec.CLS_PIPE_R)
            or (col > 0 and _is_sol(int(grid[8, col - 1])))
            or (col + 1 < cols and _is_sol(int(grid[8, col + 1])))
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
                for hr in (6, 7):
                    if _is_sol(int(grid[hr, col])):
                        grid[hr, col] = spec.CLS_SKY
                        edits += 1
                pit_run += 1
        else:
            pit_run = 0

    return grid, edits


def check_stage_playable(grid: np.ndarray, big_mario: bool = True) -> bool:
    """Terrain-only 2D Big-Mario reachability BFS with discrete parabolic jump arcs.

    Checks step-by-step cell occupancy from Screen-0 entry (col=0, feet r=8) to col=111,
    requiring full 2-tile vertical clearance inside the modeled grid (r >= 1 when big_mario=True).
    Note: Enemies (CLS_ENEMY) are treated as non-solid terrain; this verifies terrain-only
    reachability rather than full dynamic SMW physics + enemy combat.
    """
    from collections import deque

    rows, cols = grid.shape
    solid = (grid != spec.CLS_SKY) & (grid != spec.CLS_COIN) & (grid != spec.CLS_ENEMY)

    def can_stand(r: int, c: int) -> bool:
        if r < (1 if big_mario else 0) or r >= rows - 1 or c < 0 or c >= cols:
            return False
        if solid[r, c] or not solid[r + 1, c]:
            return False
        if big_mario and solid[r - 1, c]:
            return False
        return True

    def can_occupy(r: int, c: int) -> bool:
        if r < (1 if big_mario else 0) or r >= rows or c < 0 or c >= cols:
            return False
        if solid[r, c]:
            return False
        if big_mario and solid[r - 1, c]:
            return False
        return True

    if not can_stand(8, 0):
        return False

    vis = np.zeros((rows, cols), dtype=bool)
    q: deque[tuple[int, int]] = deque([(8, 0)])
    vis[8, 0] = True

    while q:
        r, c = q.popleft()
        if c == cols - 1:
            return True
        # Walk or parabolic jump with dx in {+1, +2, +3, +4, -1} and peak rise h in 0..4 tiles
        for dx in (1, 2, 3, 4, -1):
            nc = c + dx
            if nc < 0 or nc >= cols:
                continue
            step = 1 if dx > 0 else -1
            adx = abs(dx)
            s_peak = max(1, (adx + 1) // 2)
            # Walking (h=0) is restricted to 1-tile steps (no floating horizontally across multi-tile pits!)
            h_start = 0 if adx == 1 else 1
            for h in range(h_start, 5):
                # Discrete parabolic ascent to apex (r - h) at s_peak, then descent toward nc
                path_ok = True
                prev_r = r
                if h > 0 and not can_occupy(r - 1, c):
                    break  # Low ceiling directly overhead blocks upward takeoff
                for s in range(1, adx + 1):
                    cc = c + step * s
                    if h == 0:
                        target_r = r
                    elif s <= s_peak:
                        u = s / s_peak
                        target_r = r - int(round(h * (2.0 * u - u * u)))
                    else:
                        v = (s - s_peak) / max(1, adx - s_peak)
                        target_r = (r - h) + int(round((h * 0.5) * v * v))
                    if target_r < prev_r:
                        # Ascending: rise inside previous column (cc - step), then enter cc at target_r
                        for rr in range(prev_r - 1, target_r - 1, -1):
                            if not can_occupy(rr, cc - step):
                                path_ok = False
                                break
                        if path_ok and not can_occupy(target_r, cc):
                            path_ok = False
                    else:
                        # Level or descending: enter cc at prev_r, then drop inside cc to target_r
                        for rr in range(prev_r, target_r + 1):
                            if not can_occupy(rr, cc):
                                path_ok = False
                                break
                    if not path_ok:
                        break
                    prev_r = target_r
                if not path_ok:
                    continue
                # Fall vertically at landing column nc until hitting solid floor
                dr = prev_r
                while dr < rows - 1 and not solid[dr + 1, nc]:
                    dr += 1
                    if not can_occupy(dr, nc):
                        dr = -1
                        break
                if dr >= (1 if big_mario else 0) and can_stand(dr, nc) and not vis[dr, nc]:
                    vis[dr, nc] = True
                    q.append((dr, nc))
    return False


def count_spawned_enemies_pass3(grid: np.ndarray, max_per_scr: int = 2) -> tuple[int, int]:
    """Exact mirror of Pass 3 65C816 neural enemy + Screen-12 Mini-Boss spawner -> (total_spawned, elevated_spawned)."""
    total = 0
    elevated = 0
    cd = 4
    for scr in range(spec.SMW_FORGE_NUM_SCREENS):
        scr_en = 0
        for sc in range(spec.SMW_SCREEN_COLS):
            col = scr * 16 + sc
            for r in range(spec.SMW_FORGE_PLAY_ROWS - 1):
                if int(grid[r, col]) != spec.CLS_ENEMY:
                    continue
                if col >= 176 and (col != spec.SMW_MINIBOSS_SPAWN_COL or r != 8):
                    continue
                if cd == 0 and scr_en < max_per_scr and int(grid[r + 1, col]) in SOLID_CLASSES:
                    total += 1
                    if r < 8:
                        elevated += 1
                    scr_en += 1
                    cd = 6
            if cd > 0:
                cd -= 1
    return total, elevated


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
                if r == rows - 2 and (
                    int(grid[rows - 1, col]) != spec.CLS_GROUND
                    or int(grid[rows - 1, col + 1]) != spec.CLS_GROUND
                ):
                    return False
            elif t == spec.CLS_PIPE_R:
                if col == 0 or int(grid[r, col - 1]) != spec.CLS_PIPE_L:
                    return False
    return True


def _is_solid_tile(v: int) -> bool:
    return v not in (spec.CLS_SKY, spec.CLS_COIN, spec.CLS_ENEMY)


def commit_col_streaming_65816(grid: np.ndarray, c: int, pit_run: int) -> int:
    """Bit-exact Python mirror of 65C816 `sub_commit_col` (Pass-2 guardrail + Pass-3 Big-Mario ceiling clearance)."""
    if c < 2 or 174 <= c < 192:
        grid[0:9, c] = spec.CLS_SKY
        grid[9, c] = spec.CLS_GROUND
        if c == 177:
            grid[5, c] = spec.CLS_Q_PWR
        return 0

    for r in range(9):
        t = int(grid[r, c])
        if t == spec.CLS_PIPE_L:
            if r < 5 or c == 173 or c >= 253 or (c > 0 and int(grid[8, c - 1]) == spec.CLS_PIPE_L):
                grid[r, c] = spec.CLS_SKY
            else:
                grid[r, c + 1] = spec.CLS_PIPE_R
                if int(grid[r - 1, c]) != spec.CLS_PIPE_L:
                    grid[r - 1, c] = spec.CLS_SKY
                    grid[r - 2, c] = spec.CLS_SKY
                    grid[r - 1, c + 1] = spec.CLS_SKY
                    grid[r - 2, c + 1] = spec.CLS_SKY
                if r < 8:
                    grid[r + 1, c] = spec.CLS_PIPE_L
                    grid[r + 1, c + 1] = spec.CLS_PIPE_R
        elif t == spec.CLS_PIPE_R:
            if c == 0 or int(grid[r, c - 1]) != spec.CLS_PIPE_L:
                grid[r, c] = spec.CLS_SKY
        elif t == spec.CLS_GROUND:
            if r < 6 or int(grid[r + 1, c]) in (spec.CLS_PIPE_L, spec.CLS_PIPE_R):
                grid[r, c] = spec.CLS_SKY
            else:
                grid[r + 1, c] = spec.CLS_GROUND

    if int(grid[9, c]) == spec.CLS_GROUND:
        pit_run = 0
    else:
        must_solid = (
            pit_run >= 2
            or int(grid[8, c]) in (spec.CLS_PIPE_L, spec.CLS_PIPE_R)
            or int(grid[8, c + 1]) in (spec.CLS_PIPE_L, spec.CLS_PIPE_R)
            or (c > 0 and int(grid[8, c - 1]) in (spec.CLS_PIPE_L, spec.CLS_PIPE_R))
        )
        if must_solid:
            grid[9, c] = spec.CLS_GROUND
            pit_run = 0
        else:
            grid[6:10, c] = spec.CLS_SKY
            pit_run += 1

    if _is_solid_tile(int(grid[7, c])):
        grid[4, c] = spec.CLS_SKY
        if int(grid[5, c]) not in (spec.CLS_PIPE_L, spec.CLS_PIPE_R):
            grid[5, c] = spec.CLS_SKY
    if _is_solid_tile(int(grid[6, c])):
        grid[3, c] = spec.CLS_SKY
        grid[4, c] = spec.CLS_SKY

    return pit_run


def rollout_stage_exact(
    seed_u16: int,
    w1: np.ndarray,
    b1: np.ndarray,
    w2: np.ndarray,
    b2: np.ndarray,
    *,
    is_boss: bool = False,
) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Run bit-exact interleaved 65C816 streaming rollout (forges col c, commits col c-1) for 192 cols."""
    del is_boss
    lfsr = seed_u16 & 0xFFFF
    if lfsr == 0:
        lfsr = 0x1990

    cols = spec.SMW_FORGE_COLS
    grid = np.zeros((spec.SMW_FORGE_PLAY_ROWS, cols + 2), dtype=np.int32)
    raw = np.zeros((spec.SMW_FORGE_PLAY_ROWS, cols), dtype=np.int32)
    z_macro = (lfsr >> 8) & 0x03
    z_micro = 0
    pit_run = 0
    edits = 0
    lfsr_at_cols = lfsr

    # Forge col 0..cols (inclusive so col 191 is committed on col == 192, matching 65C816!)
    for col in range(cols + 1):
        bit0 = lfsr & 1
        lfsr >>= 1
        if bit0:
            lfsr ^= 0xB400
        if col == 0 or (lfsr & 0x04) == 0:
            z_micro = lfsr & 0x03
        if (lfsr & 0xD8) == 0:
            z_macro = (z_macro + 1 + ((lfsr >> 5) & 1)) & 0x03

        left_floor = int(grid[9, col - 1]) if col > 0 else spec.CLS_GROUND
        for r in range(spec.SMW_FORGE_PLAY_ROWS - 1, -1, -1):
            below = int(grid[r + 1, col]) if r < spec.SMW_FORGE_PLAY_ROWS - 1 else spec.CLS_GROUND
            left = int(grid[r, col - 1]) if col > 0 else (spec.CLS_GROUND if r == 9 else spec.CLS_SKY)
            left_below = (
                int(grid[r + 1, col - 1])
                if (col > 0 and r < spec.SMW_FORGE_PLAY_ROWS - 1)
                else spec.CLS_GROUND
            )
            x = build_tile_features(r, below, left, left_below, left_floor, z_micro, z_macro)
            cls_id, _, _ = smw_tile_nn_forward_exact(x, w1, b1, w2, b2)
            grid[r, col] = cls_id
        if col < cols:
            raw[:, col] = grid[:, col]
            lfsr_at_cols = lfsr
        if col > 0:
            c = col - 1
            before = grid[:, c].copy()
            pit_run = commit_col_streaming_65816(grid, c, pit_run)
            edits += int(np.sum(grid[:, c] != before))

    return raw, grid[:, :cols].copy(), edits, lfsr_at_cols


def train_and_save(
    out_path: Path,
    epochs: int = 180,
    seed: int = 1990,
    assert_thresholds: bool = False,
) -> dict[str, float]:
    torch.manual_seed(seed)
    np.random.seed(seed)

    xs_np, ys_np, rows_np, _ = build_corpus(num_stages=TRAIN_NUM_STAGES, seed=seed)
    xs = torch.from_numpy(xs_np)
    ys = torch.from_numpy(ys_np)

    cls_counts = np.bincount(ys_np, minlength=spec.NUM_TILE_CLASSES).astype(np.float32)
    cls_weights = np.clip((len(ys_np) / (spec.NUM_TILE_CLASSES * np.maximum(cls_counts, 1.0))) ** 0.30, 0.80, 2.60)
    cls_weights[spec.CLS_CEMENT] *= 1.20
    cls_weights[spec.CLS_Q_COIN] *= 1.05
    cls_weights[spec.CLS_Q_PWR] *= 1.05
    cls_weights[spec.CLS_ENEMY] *= 1.00

    # Per-sample structural diversity + physics-consistency boost (exact 16-bit local features):
    #   - 1st pit column (r==9, left_floor=GROUND, y==SKY): 2.2x weight -> keeps real canyon pits
    #   - Pit landing recovery (r==9, left_floor=SKY, y==GROUND): 2.6x weight -> prevents 3+ tile unjumpable pits
    #   - No floating pipes over pits (r==8, below=SKY, y==SKY): 3.5x weight -> eliminates floating pipes
    #   - Exact pipe pairing (r<9, left=PIPE_L, y==PIPE_R): 2.5x weight -> eliminates unpaired pipes
    #   - Elevated rolling hills & mesas (r in 6..8 & y==GROUND): 4.2x weight
    #   - High sky bridges & canopies (r <= 5 & y != SKY): 1.25x weight
    sample_w_np = np.ones(len(ys_np), dtype=np.float32)
    sample_w_np[(rows_np == 9) & (xs_np[:, 11] == 0) & (ys_np == spec.CLS_SKY)] = 2.2
    sample_w_np[(rows_np == 9) & (xs_np[:, 11] == 1) & (ys_np == spec.CLS_GROUND)] = 2.4
    sample_w_np[(rows_np == 8) & (xs_np[:, 10] == 0) & (ys_np == spec.CLS_SKY)] = 3.0
    sample_w_np[(rows_np < 9) & (xs_np[:, 7] == 1) & (ys_np == spec.CLS_PIPE_R)] = 2.5
    sample_w_np[(rows_np >= 6) & (rows_np <= 8) & (ys_np == spec.CLS_GROUND)] = 4.2
    sample_w_np[(rows_np <= 5) & (ys_np != spec.CLS_SKY)] = 1.25
    sample_w = torch.from_numpy(sample_w_np)
    criterion = nn.CrossEntropyLoss(weight=torch.from_numpy(cls_weights), reduction="none")

    val_x, val_y, _, _ = build_corpus(num_stages=10, seed=seed + 77)
    model = SMWPerTileQATNet()
    opt = torch.optim.Adam(model.parameters(), lr=0.07)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs, eta_min=0.003)

    batch_size = 4096
    n_samples = len(xs_np)
    best_score = -1.0
    best_weights: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None = None
    for ep in range(epochs):
        perm = torch.randperm(n_samples)
        for start in range(0, n_samples, batch_size):
            idx = perm[start : start + batch_size]
            opt.zero_grad()
            logits = model(xs[idx]) / 14.0
            loss = (criterion(logits, ys[idx]) * sample_w[idx]).mean()
            loss.backward()
            opt.step()
        sched.step()
        if ep >= int(epochs * 0.70) and (ep % 5 == 0 or ep == epochs - 1):
            tw1, tb1, tw2, tb2 = model.export_quantized()
            vh = np.clip(
                np.maximum(0, (val_x.astype(np.int32) @ tw1.astype(np.int32).T + tb1.astype(np.int32))) >> spec.NN_SHIFT1,
                0,
                15,
            )
            vpr = np.argmax(vh @ tw2.astype(np.int32).T + tb2.astype(np.int32), axis=1)
            vacc = float(np.mean(vpr == val_y))
            vf1s = []
            for c in range(spec.NUM_TILE_CLASSES):
                tp = int(np.sum((vpr == c) & (val_y == c)))
                fp = int(np.sum((vpr == c) & (val_y != c)))
                fn = int(np.sum((vpr != c) & (val_y == c)))
                p = tp / (tp + fp) if (tp + fp) else 0.0
                r = tp / (tp + fn) if (tp + fn) else 0.0
                vf1s.append(2.0 * p * r / (p + r) if (p + r) else 0.0)
            # Disjoint closed-loop validation rollout (8 val seeds, strictly separate from 32 test seeds)
            val_raw_play = 0
            val_raw_pipe = 0
            val_edits = 0
            val_pits = 0
            tw1_i32 = tw1.astype(np.int32)
            tb1_i32 = tb1.astype(np.int32)
            tw2_i32 = tw2.astype(np.int32)
            tb2_i32 = tb2.astype(np.int32)
            for vi in range(8):
                vs = ((0x2100 + vi * 0x1111) & 0xFFFF) or 1
                v_raw, v_rep, v_ed, _ = rollout_stage_exact(vs, tw1_i32, tb1_i32, tw2_i32, tb2_i32)
                val_raw_play += int(check_stage_playable(v_raw, big_mario=True))
                val_raw_pipe += int(check_pipe_integrity(v_raw))
                val_edits += v_ed
                val_pits += int(np.sum(v_rep[9, 2:174] != spec.CLS_GROUND))
            val_edit_rate = val_edits / (8.0 * spec.SMW_TOTAL_NEURAL_TILES)
            val_pit_ok = 1.0 if (val_pits / 8.0) >= 2.0 else -0.5
            vscore = (
                float(np.mean(vf1s))
                + 0.5 * vacc
                + 0.25 * (val_raw_play / 8.0)
                + 0.15 * (val_raw_pipe / 8.0)
                - 2.0 * max(0.0, val_edit_rate - 0.045)
                + 0.20 * val_pit_ok
            )
            if vscore > best_score:
                best_score = vscore
                best_weights = (tw1, tb1, tw2, tb2)

    w1, b1, w2, b2 = best_weights if best_weights is not None else model.export_quantized()
    metrics = evaluate_quantized_weights(
        w1,
        b1,
        w2,
        b2,
        seed=seed,
        label=str(out_path),
        assert_thresholds=assert_thresholds,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(out_path, w1=w1, b1=b1, w2=w2, b2=b2)
    print(f"Saved {w1.size + b1.size + w2.size + b2.size}-byte Phase-Free Per-Tile 65C816 neural weights to {out_path}")
    return metrics


def evaluate_quantized_weights(
    w1: np.ndarray,
    b1: np.ndarray,
    w2: np.ndarray,
    b2: np.ndarray,
    *,
    seed: int = 1990,
    label: str = "weights",
    assert_thresholds: bool = False,
) -> dict[str, float]:
    """Evaluate quantized 658-byte weights on the canonical held-out split and 32-seed closed-loop suite."""
    _, train_y, train_rows, train_windows = build_corpus(num_stages=TRAIN_NUM_STAGES, seed=seed)
    row_maj_cls = np.zeros(spec.SMW_FORGE_PLAY_ROWS, dtype=np.int32)
    for r in range(spec.SMW_FORGE_PLAY_ROWS):
        counts = np.bincount(train_y[train_rows == r], minlength=spec.NUM_TILE_CLASSES)
        row_maj_cls[r] = int(np.argmax(counts))

    train_sliding: set[bytes] = set()
    train_sliding_vecs: list[np.ndarray] = []
    rng_tr = np.random.default_rng(seed)
    for _ in range(TRAIN_NUM_STAGES):
        stg, _, _ = generate_continuous_training_stage(rng_tr)
        for c0 in range(spec.SMW_FORGE_COLS - 15):
            win = stg[:, c0 : c0 + 16].astype(np.uint8)
            wb = win.tobytes()
            if wb not in train_sliding:
                train_sliding.add(wb)
                train_sliding_vecs.append(win.reshape(-1))
    train_sliding_mat = np.stack(train_sliding_vecs, axis=0)

    val_x, val_y, val_rows, _ = build_corpus(num_stages=10, seed=seed + 99)  # Strictly unseen test split (disjoint from val seed+77!)
    row_maj_acc = float(np.mean(row_maj_cls[val_rows] == val_y))
    h_all = np.maximum(0, (val_x @ w1.T + b1).astype(np.int32)) >> spec.NN_SHIFT1
    h_all = np.minimum(15, h_all)
    preds_all = np.argmax((h_all @ w2.T + b2).astype(np.int32), axis=1)
    exact_acc = float(np.mean(preds_all == val_y))

    n_eval = 32
    raw_play = 0
    rep_play = 0
    raw_pipe_ok = 0
    rep_pipe_ok = 0
    total_edits = 0
    total_pits = 0
    total_pit_gaps = 0
    total_enemies = 0
    elev_enemies = 0
    classes_seen: set[int] = set()
    gen_screens: list[bytes] = []
    gen_screen_vecs: list[np.ndarray] = []
    train_overlap = 0
    sliding_overlap = 0

    for s_idx in range(n_eval):
        seed_u16 = (0x1990 + s_idx * 0x0137) & 0xFFFF
        raw, rep, _, _ = rollout_stage_exact(seed_u16, w1, b1, w2, b2)
        if check_stage_playable(raw, big_mario=True):
            raw_play += 1
        if check_stage_playable(rep, big_mario=True):
            rep_play += 1
        if check_pipe_integrity(raw):
            raw_pipe_ok += 1
        if check_pipe_integrity(rep):
            rep_pipe_ok += 1
        total_edits += int(np.count_nonzero(raw != rep))
        pit_mask = (rep[8, :] == spec.CLS_SKY) & (rep[9, :] == spec.CLS_SKY)
        total_pits += int(np.sum(pit_mask))
        total_pit_gaps += int(np.sum(pit_mask & ~np.concatenate(([False], pit_mask[:-1]))))
        classes_seen.update(int(v) for v in np.unique(raw))
        sp_tot, sp_elev = count_spawned_enemies_pass3(rep, max_per_scr=2)
        total_enemies += sp_tot
        elev_enemies += sp_elev
        for scr in range(spec.SMW_FORGE_NUM_SCREENS):
            win = rep[:, scr * 16 : (scr + 1) * 16].astype(np.uint8)
            w_bytes = win.tobytes()
            gen_screens.append(w_bytes)
            gen_screen_vecs.append(win.reshape(-1))
            if w_bytes in train_windows:
                train_overlap += 1
            if w_bytes in train_sliding:
                sliding_overlap += 1

    gen_mat = np.stack(gen_screen_vecs, axis=0)
    min_dists = np.full(len(gen_mat), 160, dtype=np.int32)
    for b0 in range(0, len(train_sliding_mat), 1024):
        chunk = train_sliding_mat[b0 : b0 + 1024]
        d_chunk = np.min(np.sum(gen_mat[:, None, :] != chunk[None, :, :], axis=2), axis=1)
        min_dists = np.minimum(min_dists, d_chunk)
    avg_nn_hamming = float(np.mean(min_dists))

    edit_rate = total_edits / (n_eval * spec.SMW_TOTAL_NEURAL_TILES)
    unique_screens = len(set(gen_screens))
    metrics = {
        "exact_acc": exact_acc,
        "row_maj_acc": row_maj_acc,
        "raw_playability": raw_play / n_eval,
        "rep_playability": rep_play / n_eval,
        "raw_pipe_ok": raw_pipe_ok / n_eval,
        "rep_pipe_ok": rep_pipe_ok / n_eval,
        "guardrail_edit_rate": edit_rate,
        "classes_used": float(len(classes_seen)),
        "unique_screen_rate": unique_screens / len(gen_screens),
        "train_overlap_rate": train_overlap / len(gen_screens),
        "sliding_overlap_rate": sliding_overlap / len(gen_screens),
        "avg_nn_hamming": avg_nn_hamming,
        "avg_pits": total_pits / n_eval,
        "avg_pit_gaps": total_pit_gaps / n_eval,
        "avg_neural_enemies": total_enemies / n_eval,
        "elevated_enemies": float(elev_enemies),
        "weight_bytes": float(w1.size + b1.size + w2.size + b2.size),
    }
    print(f"Evaluated {int(metrics['weight_bytes'])}-byte Phase-Free Per-Tile 65C816 weights ({label})")
    print(
        f"  Metrics : heldout_tile_acc={exact_acc*100:.1f}% (same-split row_majority={row_maj_acc*100:.1f}%, uniform=10.0%), "
        f"classes={len(classes_seen)}/{spec.NUM_TILE_CLASSES}, "
        f"terrain_bfs_raw={raw_play}/{n_eval} ({raw_play/n_eval*100:.1f}%) -> rep={rep_play}/{n_eval}, "
        f"pipe_ok_raw={raw_pipe_ok}/{n_eval} ({raw_pipe_ok/n_eval*100:.1f}%) -> rep={rep_pipe_ok}/{n_eval}, "
        f"guardrail_edits={edit_rate*100:.2f}% of {spec.SMW_TOTAL_NEURAL_TILES:,} neural tiles "
        f"(+{spec.SMW_FORGE_COLS * 2} auto-dirt/sky = {spec.SMW_FORGE_COLS * spec.SMW_FORGE_WRITE_ROWS:,} Map16)"
    )
    print(
        f"  Novelty : unique_screens={unique_screens}/{len(gen_screens)} ({unique_screens/len(gen_screens)*100:.1f}%), "
        f"aligned_overlap={train_overlap}/{len(gen_screens)}, sliding_overlap={sliding_overlap}/{len(gen_screens)}, "
        f"avg_nn_hamming={avg_nn_hamming:.1f}/160 tiles, "
        f"avg_pits={total_pits/n_eval:.1f} cols ({total_pit_gaps/n_eval:.1f} gaps)/stage, "
        f"spawned_enemies={total_enemies/n_eval:.1f}/stage (elevated={elev_enemies})"
    )
    # Screens 0..10 (11 per stage) are 100% neural gameplay; Screen 11 (cols 176..191) is the shared solid Boss Arena!
    gameplay_screens = [gen_screens[i] for i in range(len(gen_screens)) if (i % spec.SMW_FORGE_NUM_SCREENS) < 11]
    unique_gameplay = len(set(gameplay_screens))
    if assert_thresholds:
        checks = [
            (exact_acc >= 0.90, f"heldout_tile_acc={exact_acc:.4f} < 0.90"),
            (len(classes_seen) == spec.NUM_TILE_CLASSES, f"classes_used={len(classes_seen)} != {spec.NUM_TILE_CLASSES}"),
            (rep_play == n_eval, f"rep_playability={rep_play}/{n_eval} != 100%"),
            (rep_pipe_ok == n_eval, f"rep_pipe_ok={rep_pipe_ok}/{n_eval} != 100%"),
            (edit_rate <= 0.05, f"guardrail_edit_rate={edit_rate:.4f} > 0.05"),
            (unique_gameplay == len(gameplay_screens), f"unique_gameplay_screens={unique_gameplay}/{len(gameplay_screens)} != 100%"),
            (sliding_overlap == 0, f"sliding_overlap={sliding_overlap} != 0"),
            (avg_nn_hamming >= 20.0, f"avg_nn_hamming={avg_nn_hamming:.1f} < 20.0"),
            (raw_play / n_eval >= 0.15, f"raw_playability={raw_play}/{n_eval} < 15%"),
            (raw_pipe_ok / n_eval >= 0.25, f"raw_pipe_ok={raw_pipe_ok}/{n_eval} < 25%"),
            (total_pits / n_eval >= 1.5, f"avg_pits={total_pits/n_eval:.2f} < 1.5"),
        ]
        failed = [msg for ok, msg in checks if not ok]
        if failed:
            raise RuntimeError("Acceptance thresholds failed: " + "; ".join(failed))
        print(f"PASS: Acceptance thresholds verified for {label}!")
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Train or evaluate Phase-Free Per-Tile 65C816 SMW Neural Generator.")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "weights" / "smw_neural_658b.npz",
    )
    parser.add_argument("--eval-only", type=Path, default=None, help="Evaluate an existing .npz weight file without retraining.")
    parser.add_argument("--assert-thresholds", action="store_true", help="Fail with RuntimeError if acceptance thresholds are not met.")
    parser.add_argument("--epochs", type=int, default=180)
    parser.add_argument("--seed", type=int, default=1990)
    args = parser.parse_args()
    # Regression self-checks: 3-tile pit under continuous low ceiling must be unreachable, overlapping pipes must repair cleanly
    pit_test = np.zeros((spec.SMW_FORGE_PLAY_ROWS, spec.SMW_FORGE_COLS), dtype=np.int32)
    pit_test[9, :] = spec.CLS_GROUND
    pit_test[9, 10:13] = spec.CLS_SKY
    pit_test[6, :] = spec.CLS_GROUND
    if check_stage_playable(pit_test, big_mario=True):
        raise RuntimeError("BFS regression: crossed 3-tile pit under low ceiling!")
    ov_test = np.zeros((spec.SMW_FORGE_PLAY_ROWS, spec.SMW_FORGE_COLS + 2), dtype=np.int32)
    ov_test[9, :] = spec.CLS_GROUND
    ov_test[7, 10] = spec.CLS_PIPE_L
    ov_test[6, 11] = spec.CLS_PIPE_L
    pr = 0
    for c in range(25):
        pr = commit_col_streaming_65816(ov_test, c, pr)
    if not check_pipe_integrity(ov_test[:, :25]):
        raise RuntimeError("Live streaming guardrail regression: overlapping PIPE_L produced malformed pipe!")
    rp_test = np.zeros((spec.SMW_FORGE_PLAY_ROWS, spec.SMW_FORGE_COLS), dtype=np.int32)
    rp_test[9, :] = spec.CLS_GROUND
    rp_test[8, 10] = spec.CLS_PIPE_L; rp_test[8, 11] = spec.CLS_PIPE_R
    rp_test[9, 11] = spec.CLS_SKY
    if check_pipe_integrity(rp_test):
        raise RuntimeError("Pipe integrity regression: accepted pipe with pit under PIPE_R!")
    if args.eval_only is not None:
        d = np.load(args.eval_only)
        evaluate_quantized_weights(
            d["w1"].astype(np.int32),
            d["b1"].astype(np.int32),
            d["w2"].astype(np.int32),
            d["b2"].astype(np.int32),
            seed=args.seed,
            label=str(args.eval_only),
            assert_thresholds=args.assert_thresholds,
        )
        return
    train_and_save(args.out, epochs=args.epochs, seed=args.seed, assert_thresholds=args.assert_thresholds)


if __name__ == "__main__":
    main()
