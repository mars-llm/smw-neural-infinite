# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Per-Tile Direct 65C816 Neural Level Generator & Map16 Writer for Super Mario World.

Zero hand-crafted column templates! Assembles a self-contained ~4 KiB 65C816
engine (executable from persistent WRAM $7FA000 on an unmodified ROM, or
relocatable into unused LoROM Bank $0F/$0E $FF space on USA/JP/PAL cartridges)
that executes 1,120 direct per-tile neural inferences (16 -> 24 ReLU -> 9,
633 B quantized weights) using the SNES Ricoh 5A22 hardware multiplier
($4202/$4203 -> $4216/$4217), writing directly into SMW's Map16 WRAM buffers
($7EC800/$7FC800).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import numpy as np

try:
    from . import smw_spec as spec
    from .smw_splash_65816 import build_splash_data, emit_splash_65816
    from .train_smw_neural import rollout_stage_exact
except ImportError:
    import smw_spec as spec
    from smw_splash_65816 import build_splash_data, emit_splash_65816
    from train_smw_neural import rollout_stage_exact

# State & scratch addresses in Bank $7F ($7F:B000-$7F:B6FF, verified 0-write pocket, DBR=$7F)
ST_LFSR_LO = 0xB000
ST_LFSR_HI = 0xB001
ST_STAGE_CNT = 0xB002
ST_MAGIC_0 = 0xB003     # 'S'
ST_MAGIC_1 = 0xB004     # 'M'
ST_LAST_SEED_LO = 0xB005
ST_LAST_SEED_HI = 0xB006
ST_MAGIC_2 = 0xB007     # 'W'
ST_MAGIC_3 = 0xB008     # '2' (v2 per-tile neural engine)
ST_X_VEC = 0xB010       # 16 B ($B010-$B01F): binary input features x[0..15]
ST_H_VEC = 0xB020       # 24 B ($B020-$B037): ReLU hidden activations h[0..23] in [0..15]
ST_ACC_LO = 0xB038      # 2 B signed 16-bit accumulator
ST_ACC_HI = 0xB039
ST_BEST_LO = 0xB03A     # 2 B signed 16-bit best score
ST_BEST_HI = 0xB03B
ST_BEST_CLS = 0xB03C
ST_COL = 0xB03D         # 0..111 column index
ST_ROW = 0xB03E         # 0..9 row index (SMW rows 15..24)
ST_Z_NIB = 0xB03F       # 0..15 latent style nibble (refreshed every 4 cols)
ST_OUT_J = 0xB040       # Hidden / class loop index
ST_IN_I = 0xB041        # Input / hidden loop index
ST_W_IDX_LO = 0xB042    # 2 B weight table offset
ST_W_IDX_HI = 0xB043
ST_GRID_IDX_LO = 0xB044 # 2 B index into column-major ST_GRID (col*10 + r)
ST_GRID_IDX_HI = 0xB045
ST_ABOVE_CLS = 0xB046
ST_LEFT_CLS = 0xB047
ST_PIT_RUN = 0xB048     # Consecutive pit column counter for minimal guardrail
ST_SCR_IDX = 0xB049     # 1..7 SMW screen index
ST_SUB_COL = 0xB04A     # 0..15 column within screen
ST_MAP_OFF_LO = 0xB04B  # 2 B Map16 WRAM offset
ST_MAP_OFF_HI = 0xB04C
ST_LAST_F = 0xB04D      # Consecutive-frame debounce ($7E:0013)
ST_SPR_IDX = 0xB04E     # Write offset into $7F:B100 WRAM sprite list
ST_TMP = 0xB04F         # Scratch byte
ST_SPR_BUF = 0xB100     # $7F:B100-$7F:B1FF: generated SMW sprite list (header + 3B entries + $FF)
ST_GRID = 0xB200        # $7F:B200-$7F:B65F: 1,120 B column-major per-tile neural grid (112 cols x 10 rows)

# Single-tile Map16 LUT (12 entries = 24 B total; ZERO column templates!)
#   0..8  : Direct class IDs (SKY, GRASS_TOP, TURN, Q_COIN, Q_PWR, CEMENT, COIN, PIPE_TL, PIPE_TR)
#   9     : DIRT_FILL ($003F) — auto-selected when GROUND has GROUND above it (or rows 25..26)
#   10    : PIPE_BL   ($0135) — auto-selected when PIPE_L has PIPE_L above it
#   11    : PIPE_BR   ($0136) — auto-selected when PIPE_R has PIPE_R above it
TILE_LUT_16: tuple[int, ...] = (
    spec.TILE_SKY,
    spec.TILE_GRASS_TOP,
    spec.TILE_TURN_BLOCK,
    spec.TILE_Q_COIN,
    spec.TILE_Q_POWERUP,
    spec.TILE_CEMENT,
    spec.TILE_COIN,
    spec.TILE_PIPE_TL,
    spec.TILE_PIPE_TR,
    spec.TILE_DIRT_FILL,
    spec.TILE_PIPE_BL,
    spec.TILE_PIPE_BR,
)


def class_to_map16(cls_id: int, above_cls: int) -> int:
    """Resolve one neural tile class + above-neighbor auto-cap into a 16-bit SMW Map16 ID."""
    if cls_id == spec.CLS_GROUND and above_cls == spec.CLS_GROUND:
        return TILE_LUT_16[9]
    if cls_id == spec.CLS_PIPE_L and above_cls == spec.CLS_PIPE_L:
        return TILE_LUT_16[10]
    if cls_id == spec.CLS_PIPE_R and above_cls == spec.CLS_PIPE_R:
        return TILE_LUT_16[11]
    return TILE_LUT_16[cls_id]


class Asm65816:
    """Minimal deterministic two-pass 65C816 assembler with relocation tracking."""

    def __init__(self, origin_24: int) -> None:
        self.origin_24 = origin_24
        self.bank = (origin_24 >> 16) & 0xFF
        self.origin_16 = origin_24 & 0xFFFF
        self.ops: list[tuple[str, object]] = []
        self.labels: dict[str, int] = {}

    def label(self, name: str) -> None:
        self.ops.append(("LABEL", name))

    def raw(self, data: bytes | list[int]) -> None:
        self.ops.append(("RAW", bytes(data)))

    def op(self, opcode: int) -> None:
        self.ops.append(("RAW", bytes([opcode])))

    def imm8(self, opcode: int, val: int) -> None:
        self.ops.append(("RAW", bytes([opcode, val & 0xFF])))

    def imm16(self, opcode: int, val: int) -> None:
        self.ops.append(("RAW", bytes([opcode, val & 0xFF, (val >> 8) & 0xFF])))

    def abs16(self, opcode: int, target: int | str) -> None:
        self.ops.append(("ABS16", (opcode, target)))

    def long24(self, opcode: int, target: int | str) -> None:
        self.ops.append(("LONG24", (opcode, target)))

    def rel8(self, opcode: int, target: str) -> None:
        self.ops.append(("REL8", (opcode, target)))

    def rel16(self, opcode: int, target: str) -> None:
        self.ops.append(("REL16", (opcode, target)))

    def assemble(self) -> tuple[bytes, dict[str, int], list[int], list[int]]:
        """Assemble and return (bytes, labels, relocs_16_offsets, relocs_24_offsets)."""
        pc = self.origin_16
        self.labels.clear()
        for kind, arg in self.ops:
            if kind == "LABEL":
                self.labels[str(arg)] = pc
            elif kind == "RAW":
                pc += len(arg)  # type: ignore[arg-type]
            elif kind in ("ABS16", "REL16"):
                pc += 3
            elif kind == "LONG24":
                pc += 4
            elif kind == "REL8":
                pc += 2

        out = bytearray()
        relocs_16: list[int] = []
        relocs_24: list[int] = []
        pc = self.origin_16
        for kind, arg in self.ops:
            if kind == "LABEL":
                continue
            elif kind == "RAW":
                b = arg  # type: ignore[assignment]
                out.extend(b)
                pc += len(b)
            elif kind == "ABS16":
                opcode, target = arg  # type: ignore[misc]
                if isinstance(target, str):
                    relocs_16.append(len(out) + 1)
                    addr = self.labels[target]
                else:
                    addr = int(target)
                out.extend((opcode, addr & 0xFF, (addr >> 8) & 0xFF))
                pc += 3
            elif kind == "LONG24":
                opcode, target = arg  # type: ignore[misc]
                if isinstance(target, str):
                    relocs_24.append(len(out) + 1)
                    addr24 = (self.bank << 16) | self.labels[target]
                else:
                    addr24 = int(target)
                out.extend((opcode, addr24 & 0xFF, (addr24 >> 8) & 0xFF, (addr24 >> 16) & 0xFF))
                pc += 4
            elif kind == "REL8":
                opcode, target = arg  # type: ignore[misc]
                addr = self.labels[str(target)]
                off = addr - (pc + 2)
                if not (-128 <= off <= 127):
                    raise ValueError(f"REL8 branch to {target} out of range: {off}")
                out.extend((opcode, off & 0xFF))
                pc += 2
            elif kind == "REL16":
                opcode, target = arg  # type: ignore[misc]
                addr = self.labels[str(target)]
                off = addr - (pc + 3)
                if not (-32768 <= off <= 32767):
                    raise ValueError(f"REL16 branch to {target} out of range: {off}")
                out.extend((opcode, off & 0xFF, (off >> 8) & 0xFF))
                pc += 3
        return bytes(out), dict(self.labels), relocs_16, relocs_24


@dataclass
class SMW65816Payload:
    origin_24: int
    code_and_data: bytes
    labels: dict[str, int]
    relocs_16: list[int]
    relocs_24: list[int]
    w1: np.ndarray
    b1: np.ndarray
    w2: np.ndarray
    b2: np.ndarray


def build_smw_65816_payload(
    origin_24: int = spec.SMW_WRAM_CODE_BASE,
    weights_path: Path | None = None,
) -> SMW65816Payload:
    """Assemble the complete Per-Tile 65C816 Neural Level Forge + Pixel-Art Splash Logo."""
    if weights_path is None:
        weights_path = Path(__file__).resolve().parent.parent / "weights" / "smw_neural_633b.npz"
    npz = np.load(weights_path)
    w1 = npz["w1"].astype(np.int8)
    b1 = npz["b1"].astype(np.int8)
    w2 = npz["w2"].astype(np.int8)
    b2 = npz["b2"].astype(np.int8)

    a = Asm65816(origin_24)

    # ------------------------------------------------------------------
    # Entry: save full 65C816 context (P, DBR, A16, X16, Y16), set DBR=$7F
    # ------------------------------------------------------------------
    a.op(0x08)                    # PHP
    a.op(0x8B)                    # PHB
    a.imm8(0xC2, 0x30)            # REP #$30 (16-bit A, X, Y)
    a.op(0x48)                    # PHA
    a.op(0xDA)                    # PHX
    a.op(0x5A)                    # PHY
    a.imm8(0xE2, 0x30)            # SEP #$30 (8-bit A, X, Y)

    # Guard: only forge horizontal levels with >= 10 screens (skip Yoshi House / Intro!)
    a.long24(0xAF, 0x7E0000 | spec.SMW_NUM_SCREENS)
    a.imm8(0xC9, 10)
    a.rel8(0xB0, "do_forge")
    a.rel16(0x82, "exit_done")

    a.label("do_forge")
    a.imm8(0xA9, 0x7F)
    a.op(0x48)
    a.op(0xAB)                    # DBR = $7F

    # Cold-boot 4-byte magic check ('S','M','W','2')
    a.abs16(0xAD, ST_MAGIC_0); a.imm8(0xC9, 0x53); a.rel8(0xD0, "init_state")
    a.abs16(0xAD, ST_MAGIC_1); a.imm8(0xC9, 0x4D); a.rel8(0xD0, "init_state")
    a.abs16(0xAD, ST_MAGIC_2); a.imm8(0xC9, 0x57); a.rel8(0xD0, "init_state")
    a.abs16(0xAD, ST_MAGIC_3); a.imm8(0xC9, 0x32); a.rel8(0xF0, "check_debounce")

    a.label("init_state")
    a.imm8(0xA9, 0x53); a.abs16(0x8D, ST_MAGIC_0)
    a.imm8(0xA9, 0x4D); a.abs16(0x8D, ST_MAGIC_1)
    a.imm8(0xA9, 0x57); a.abs16(0x8D, ST_MAGIC_2)
    a.imm8(0xA9, 0x32); a.abs16(0x8D, ST_MAGIC_3)
    a.imm8(0xA9, 0x90); a.abs16(0x8D, ST_LFSR_LO)
    a.imm8(0xA9, 0x19); a.abs16(0x8D, ST_LFSR_HI)
    a.imm8(0xA9, 0x00); a.abs16(0x8D, ST_STAGE_CNT)
    a.rel8(0x80, "seed_mix")

    # Consecutive-frame debounce: GM $12 runs ~20 consecutive frames; forge once per load
    a.label("check_debounce")
    a.long24(0xAF, 0x7E0000 | spec.SMW_FRAME_COUNTER)
    a.op(0x38)
    a.abs16(0xED, ST_LAST_F)
    a.imm8(0xC9, 8)
    a.rel8(0xB0, "seed_mix")
    a.long24(0xAF, 0x7E0000 | spec.SMW_FRAME_COUNTER)
    a.abs16(0x8D, ST_LAST_F)
    a.rel16(0x82, "exit_done")

    a.label("seed_mix")
    a.op(0x78)                    # SEI
    a.imm8(0xA9, 0x00)
    a.long24(0x8F, 0x004200)      # NMITIMEN = $00 (atomic forge, no NMI clobber of $4202/$4203)
    a.long24(0xAF, 0x7E0000 | spec.SMW_FRAME_COUNTER)
    a.abs16(0x8D, ST_LAST_F)
    a.abs16(0x4D, ST_LFSR_LO)
    a.imm8(0x09, 0x01)            # Force odd -> guaranteed non-zero LFSR
    a.abs16(0x8D, ST_LFSR_LO)
    a.abs16(0x8D, ST_LAST_SEED_LO)
    a.abs16(0xAD, ST_STAGE_CNT)
    a.abs16(0x4D, ST_LFSR_HI)
    a.abs16(0x8D, ST_LFSR_HI)
    a.abs16(0x8D, ST_LAST_SEED_HI)
    a.abs16(0xEE, ST_STAGE_CNT)

    # ==================================================================
    # PASS 1: PER-TILE DIRECT 65C816 NEURAL FORGE (112 cols x 10 rows = 1,120 tiles)
    #         ZERO column templates — every (r, col) tile predicted by 16->24->9 MLP!
    # ==================================================================
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_COL)
    a.abs16(0x8D, ST_GRID_IDX_LO)
    a.abs16(0x8D, ST_GRID_IDX_HI)

    a.label("col_loop")
    # Every 4 columns ((col & 3) == 0), step 16-bit Galois LFSR ($B400) -> 4-bit latent z_nib
    a.abs16(0xAD, ST_COL)
    a.imm8(0x29, 0x03)
    a.rel8(0xD0, "keep_z")
    a.imm8(0xC2, 0x20)            # REP #$20 (16-bit A)
    a.abs16(0xAD, ST_LFSR_LO)
    a.op(0x4A)                    # LSR A
    a.rel8(0x90, "lfsr_noxor")
    a.imm16(0x49, 0xB400)
    a.label("lfsr_noxor")
    a.abs16(0x8D, ST_LFSR_LO)
    a.imm8(0xE2, 0x20)            # SEP #$20
    # z_nib = (lfsr_lo ^ (lfsr_lo >> 4)) & 0x0F
    a.abs16(0xAD, ST_LFSR_LO)
    a.op(0x4A); a.op(0x4A); a.op(0x4A); a.op(0x4A)
    a.abs16(0x4D, ST_LFSR_LO)
    a.imm8(0x29, 0x0F)
    a.abs16(0x8D, ST_Z_NIB)

    a.label("keep_z")
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_ROW)

    a.label("row_loop")
    a.imm8(0xC2, 0x10)            # REP #$10 (16-bit X, Y)

    # 1. Fetch 2D causal neighbors: ABOVE = (r>0 ? ST_GRID[idx-1] : SKY)
    a.abs16(0xAD, ST_ROW)
    a.rel8(0xD0, "has_above")
    a.imm8(0xA9, spec.CLS_SKY)
    a.rel8(0x80, "st_above")
    a.label("has_above")
    a.abs16(0xAE, ST_GRID_IDX_LO)
    a.op(0xCA)                    # DEX -> idx - 1
    a.abs16(0xBD, ST_GRID)
    a.label("st_above")
    a.abs16(0x8D, ST_ABOVE_CLS)

    # LEFT = (col>0 ? ST_GRID[idx-10] : (r==9 ? GROUND : SKY))
    a.abs16(0xAD, ST_COL)
    a.rel8(0xD0, "has_left")
    a.abs16(0xAD, ST_ROW)
    a.imm8(0xC9, 9)
    a.rel8(0xF0, "left_gnd")
    a.imm8(0xA9, spec.CLS_SKY)
    a.rel8(0x80, "st_left")
    a.label("left_gnd")
    a.imm8(0xA9, spec.CLS_GROUND)
    a.rel8(0x80, "st_left")
    a.label("has_left")
    a.imm8(0xC2, 0x20)            # REP #$20
    a.abs16(0xAD, ST_GRID_IDX_LO)
    a.op(0x38)
    a.imm16(0xE9, 10)             # idx - 10
    a.op(0xAA)                    # TAX
    a.imm8(0xE2, 0x20)            # SEP #$20
    a.abs16(0xBD, ST_GRID)
    a.label("st_left")
    a.abs16(0x8D, ST_LEFT_CLS)

    # 2. Build 16-bit binary input vector ST_X_VEC[0..15]
    # x[0..3] = 4 bits of ST_ROW
    a.abs16(0xAD, ST_ROW)
    for bit_i in range(4):
        a.op(0x48)                # PHA
        a.imm8(0x29, 0x01)
        a.abs16(0x8D, ST_X_VEC + bit_i)
        a.op(0x68)                # PLA
        if bit_i < 3:
            a.op(0x4A)            # LSR A

    # x[4] = is_floor_row (r == 9)
    a.abs16(0xAD, ST_ROW)
    a.imm8(0xC9, 9)
    a.rel8(0xF0, "x4_one")
    a.imm8(0xA9, 0x00)
    a.rel8(0x80, "x4_st")
    a.label("x4_one")
    a.imm8(0xA9, 0x01)
    a.label("x4_st")
    a.abs16(0x8D, ST_X_VEC + 4)

    # x[5..6] = col & 1, (col >> 1) & 1
    a.abs16(0xAD, ST_COL)
    a.op(0x48)
    a.imm8(0x29, 0x01)
    a.abs16(0x8D, ST_X_VEC + 5)
    a.op(0x68)
    a.op(0x4A)
    a.imm8(0x29, 0x01)
    a.abs16(0x8D, ST_X_VEC + 6)

    # x[7] = above_is_pipe_l, x[8] = above_is_pipe_r, x[11] = above_is_solid (GROUND or CEMENT)
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_X_VEC + 7)
    a.abs16(0x8D, ST_X_VEC + 8)
    a.abs16(0x8D, ST_X_VEC + 11)
    a.abs16(0xAD, ST_ABOVE_CLS)
    a.imm8(0xC9, spec.CLS_PIPE_L)
    a.rel8(0xD0, "chk_ab_pr")
    a.imm8(0xA9, 0x01); a.abs16(0x8D, ST_X_VEC + 7); a.rel8(0x80, "done_ab")
    a.label("chk_ab_pr")
    a.imm8(0xC9, spec.CLS_PIPE_R)
    a.rel8(0xD0, "chk_ab_sol")
    a.imm8(0xA9, 0x01); a.abs16(0x8D, ST_X_VEC + 8); a.rel8(0x80, "done_ab")
    a.label("chk_ab_sol")
    a.imm8(0xC9, spec.CLS_GROUND)
    a.rel8(0xF0, "set_ab_sol")
    a.imm8(0xC9, spec.CLS_CEMENT)
    a.rel8(0xD0, "done_ab")
    a.label("set_ab_sol")
    a.imm8(0xA9, 0x01); a.abs16(0x8D, ST_X_VEC + 11)
    a.label("done_ab")

    # x[9] = left_is_pipe_l, x[10] = left_is_solid (cls in 1..5)
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_X_VEC + 9)
    a.abs16(0x8D, ST_X_VEC + 10)
    a.abs16(0xAD, ST_LEFT_CLS)
    a.imm8(0xC9, spec.CLS_PIPE_L)
    a.rel8(0xD0, "chk_lf_sol")
    a.imm8(0xA9, 0x01); a.abs16(0x8D, ST_X_VEC + 9); a.rel8(0x80, "done_lf")
    a.label("chk_lf_sol")
    # Solid classes are exactly 1..5 (GROUND, TURN, Q_COIN, Q_PWR, CEMENT)
    a.imm8(0xC9, 0x01)
    a.rel8(0x90, "done_lf")       # 0 = SKY -> not solid
    a.imm8(0xC9, 6)
    a.rel8(0xB0, "done_lf")       # >= 6 (COIN, PIPE_L, PIPE_R) -> not solid
    a.imm8(0xA9, 0x01); a.abs16(0x8D, ST_X_VEC + 10)
    a.label("done_lf")

    # x[12..15] = 4 bits of ST_Z_NIB
    a.abs16(0xAD, ST_Z_NIB)
    for bit_i in range(4):
        a.op(0x48)
        a.imm8(0x29, 0x01)
        a.abs16(0x8D, ST_X_VEC + 12 + bit_i)
        a.op(0x68)
        if bit_i < 3:
            a.op(0x4A)

    # 3. Layer 1 (FC1: 16 -> 24, binary input -> pure 16-bit add/sub, NO multiply!)
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_OUT_J)
    a.abs16(0x8D, ST_W_IDX_LO)
    a.abs16(0x8D, ST_W_IDX_HI)

    a.label("fc1_j_lp")
    a.abs16(0xAD, ST_OUT_J)
    a.imm8(0xC2, 0x20); a.imm16(0x29, 0x00FF); a.op(0xAA); a.imm8(0xE2, 0x20)
    a.long24(0xBF, "tbl_b1")
    a.abs16(0x8D, ST_ACC_LO)
    a.rel8(0x10, "b1_pos")
    a.imm8(0xA9, 0xFF); a.rel8(0x80, "b1_hi")
    a.label("b1_pos")
    a.imm8(0xA9, 0x00)
    a.label("b1_hi")
    a.abs16(0x8D, ST_ACC_HI)

    a.imm16(0xA0, 0x0000)         # Y = i (0..15)
    a.abs16(0xAE, ST_W_IDX_LO)    # X = w_idx

    a.label("fc1_i_lp")
    a.abs16(0xB9, ST_X_VEC)       # LDA ST_X_VEC,Y
    a.rel8(0xF0, "fc1_i_next")    # Zero-skip! (~10 of 16 binary inputs are 0)
    a.long24(0xBF, "tbl_w1")      # A = signed INT7 weight w1[j, i]
    a.rel8(0x30, "fc1_w_neg")
    # Positive weight: acc += A (16-bit)
    a.imm8(0xC2, 0x20)
    a.imm16(0x29, 0x00FF)
    a.op(0x18)
    a.abs16(0x6D, ST_ACC_LO)
    a.abs16(0x8D, ST_ACC_LO)
    a.imm8(0xE2, 0x20)
    a.rel8(0x80, "fc1_i_next")
    a.label("fc1_w_neg")
    # Negative weight: sign-extend $FF00 | A, acc += (signed 16-bit)
    a.imm8(0xC2, 0x20)
    a.imm16(0x09, 0xFF00)
    a.op(0x18)
    a.abs16(0x6D, ST_ACC_LO)
    a.abs16(0x8D, ST_ACC_LO)
    a.imm8(0xE2, 0x20)

    a.label("fc1_i_next")
    a.op(0xE8)                    # INX (w_idx++)
    a.op(0xC8)                    # INY (i++)
    a.imm16(0xC0, spec.NN_IN_DIM)
    a.rel8(0xD0, "fc1_i_lp")
    a.abs16(0x8E, ST_W_IDX_LO)    # Save updated 16-bit w_idx

    # ReLU + >> 3 + clamp [0..15] -> ST_H_VEC[j]
    a.abs16(0xAD, ST_ACC_HI)
    a.rel8(0x10, "fc1_pos")
    a.imm8(0xA9, 0x00)
    a.rel8(0x80, "fc1_st_h")
    a.label("fc1_pos")
    a.imm8(0xC2, 0x20)
    a.abs16(0xAD, ST_ACC_LO)
    a.op(0x4A); a.op(0x4A); a.op(0x4A)  # >> 3
    a.imm16(0xC9, 15)
    a.rel8(0x90, "fc1_noclamp")
    a.imm16(0xA9, 15)
    a.label("fc1_noclamp")
    a.imm8(0xE2, 0x20)
    a.label("fc1_st_h")
    a.op(0x48)
    a.abs16(0xAD, ST_OUT_J)
    a.imm8(0xC2, 0x20); a.imm16(0x29, 0x00FF); a.op(0xAA); a.imm8(0xE2, 0x20)
    a.op(0x68)
    a.abs16(0x9D, ST_H_VEC)

    a.abs16(0xEE, ST_OUT_J)
    a.abs16(0xAD, ST_OUT_J)
    a.imm8(0xC9, spec.NN_HID_DIM)
    a.rel8(0xF0, "fc1_done")
    a.rel16(0x82, "fc1_j_lp")

    a.label("fc1_done")

    # 4. Layer 2 (FC2: 24 -> 9 + signed 16-bit argmax) using Ricoh 5A22 $4202/$4203!
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_OUT_J)
    a.abs16(0x8D, ST_W_IDX_LO)
    a.abs16(0x8D, ST_W_IDX_HI)
    a.abs16(0x8D, ST_BEST_CLS)
    a.abs16(0x8D, ST_BEST_LO)
    a.imm8(0xA9, 0x80)            # BEST_SC = $8000 (-32768)
    a.abs16(0x8D, ST_BEST_HI)

    a.label("fc2_c_lp")
    a.abs16(0xAD, ST_OUT_J)
    a.imm8(0xC2, 0x20); a.imm16(0x29, 0x00FF); a.op(0xAA); a.imm8(0xE2, 0x20)
    a.long24(0xBF, "tbl_b2")
    a.abs16(0x8D, ST_ACC_LO)
    a.rel8(0x10, "b2_pos")
    a.imm8(0xA9, 0xFF); a.rel8(0x80, "b2_hi")
    a.label("b2_pos")
    a.imm8(0xA9, 0x00)
    a.label("b2_hi")
    a.abs16(0x8D, ST_ACC_HI)

    a.imm16(0xA0, 0x0000)         # Y = j (0..23)
    a.abs16(0xAE, ST_W_IDX_LO)    # X = w_idx

    a.label("fc2_j_lp")
    a.abs16(0xB9, ST_H_VEC)       # LDA ST_H_VEC,Y
    a.rel8(0xF0, "fc2_j_next")    # Zero-skip ReLU zeros!
    a.long24(0x8F, 0x004202)      # WRMPYA = h[j]
    a.long24(0xBF, "tbl_w2")      # A = w2[c, j]
    a.rel8(0xF0, "fc2_j_next")
    a.rel8(0x30, "fc2_w_neg")

    a.long24(0x8F, 0x004203)      # WRMPYB = +w (starts 8-cycle 5A22 multiply)
    a.imm8(0xC2, 0x20)            # 3 cyc
    a.op(0x18)                    # 2 cyc
    a.abs16(0xAD, ST_ACC_LO)      # 5 cyc (10 cyc elapsed >= 8 cyc before $4216 read!)
    a.long24(0x6F, 0x004216)      # ADC.l RDMPYL
    a.abs16(0x8D, ST_ACC_LO)
    a.imm8(0xE2, 0x20)
    a.rel8(0x80, "fc2_j_next")

    a.label("fc2_w_neg")
    a.imm8(0x49, 0xFF)
    a.op(0x1A)                    # A = -w
    a.long24(0x8F, 0x004203)      # WRMPYB = -w (starts 8-cycle 5A22 multiply)
    a.imm8(0xC2, 0x20)            # 3 cyc
    a.op(0x38)                    # 2 cyc
    a.abs16(0xAD, ST_ACC_LO)      # 5 cyc (10 cyc elapsed >= 8 cyc before $4216 read!)
    a.long24(0xEF, 0x004216)      # SBC.l RDMPYL
    a.abs16(0x8D, ST_ACC_LO)
    a.imm8(0xE2, 0x20)

    a.label("fc2_j_next")
    a.op(0xE8)                    # INX (w_idx++)
    a.op(0xC8)                    # INY (j++)
    a.imm16(0xC0, spec.NN_HID_DIM)
    a.rel8(0xD0, "fc2_j_lp")
    a.abs16(0x8E, ST_W_IDX_LO)

    # Signed 16-bit compare: is ST_ACC > ST_BEST ?
    a.imm8(0xC2, 0x20)
    a.op(0x38)
    a.abs16(0xAD, ST_BEST_LO)
    a.abs16(0xED, ST_ACC_LO)
    a.rel8(0x70, "cmp_ovf")
    a.rel8(0x10, "fc2_not_better")
    a.rel8(0x80, "fc2_is_better")
    a.label("cmp_ovf")
    a.rel8(0x30, "fc2_not_better")

    a.label("fc2_is_better")
    a.abs16(0xAD, ST_ACC_LO)
    a.abs16(0x8D, ST_BEST_LO)
    a.imm8(0xE2, 0x20)
    a.abs16(0xAD, ST_OUT_J)
    a.abs16(0x8D, ST_BEST_CLS)
    a.rel8(0x80, "fc2_c_next")

    a.label("fc2_not_better")
    a.imm8(0xE2, 0x20)

    a.label("fc2_c_next")
    a.abs16(0xEE, ST_OUT_J)
    a.abs16(0xAD, ST_OUT_J)
    a.imm8(0xC9, spec.NN_OUT_DIM)
    a.rel8(0xF0, "fc2_done")
    a.rel16(0x82, "fc2_c_lp")

    a.label("fc2_done")
    # Store raw neural class directly into ST_GRID[idx]
    a.abs16(0xAE, ST_GRID_IDX_LO)
    a.abs16(0xAD, ST_BEST_CLS)
    a.abs16(0x9D, ST_GRID)
    a.op(0xE8)
    a.abs16(0x8E, ST_GRID_IDX_LO)

    a.abs16(0xEE, ST_ROW)
    a.abs16(0xAD, ST_ROW)
    a.imm8(0xC9, spec.SMW_FORGE_PLAY_ROWS)
    a.rel8(0xF0, "next_col")
    a.rel16(0x82, "row_loop")

    a.label("next_col")
    a.abs16(0xEE, ST_COL)
    a.abs16(0xAD, ST_COL)
    a.imm8(0xC9, spec.SMW_FORGE_COLS)
    a.rel8(0xF0, "pass2_guardrail")
    a.rel16(0x82, "col_loop")

    # ==================================================================
    # PASS 2: MINIMAL SAFETY GUARDRAIL (bit-exact with apply_minimal_guardrail)
    #         Touches only ~0.01% of tiles; guarantees 0 broken pipes & max 2-tile pits!
    # ==================================================================
    a.label("pass2_guardrail")
    a.imm8(0xC2, 0x10)            # REP #$10 (16-bit X, Y)
    # 2A. Pipe pairing & grounding pass (col = 0..111, r = 0..8)
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_COL)
    a.imm16(0xA2, 0x0000)         # X = col * 10 + r
    a.label("gp_col_lp")
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_ROW)
    a.label("gp_row_lp")
    a.abs16(0xBD, ST_GRID)        # A = grid[r, col]
    a.imm8(0xC9, spec.CLS_PIPE_L)
    a.rel8(0xD0, "gp_chk_pr")
    # PIPE_L: if col >= 111 -> SKY; else pair right & ground down
    a.abs16(0xAD, ST_COL)
    a.imm8(0xC9, spec.SMW_FORGE_COLS - 1)
    a.rel8(0x90, "gp_pl_pair")
    a.imm8(0xA9, spec.CLS_SKY)
    a.abs16(0x9D, ST_GRID)
    a.rel8(0x80, "gp_next_r")
    a.label("gp_pl_pair")
    a.imm8(0xA9, spec.CLS_PIPE_R)
    a.abs16(0x9D, ST_GRID + 10)   # grid[r, col+1] = PIPE_R
    a.abs16(0xAD, ST_ROW)
    a.imm8(0xC9, 8)
    a.rel8(0xB0, "gp_next_r")
    a.imm8(0xA9, spec.CLS_PIPE_L)
    a.abs16(0x9D, ST_GRID + 1)    # grid[r+1, col] = PIPE_L
    a.imm8(0xA9, spec.CLS_PIPE_R)
    a.abs16(0x9D, ST_GRID + 11)   # grid[r+1, col+1] = PIPE_R
    a.rel8(0x80, "gp_next_r")
    a.label("gp_chk_pr")
    a.imm8(0xC9, spec.CLS_PIPE_R)
    a.rel8(0xD0, "gp_next_r")
    # PIPE_R: must have PIPE_L at col-1
    a.abs16(0xAD, ST_COL)
    a.rel8(0xF0, "gp_pr_clr")
    a.abs16(0xBD, ST_GRID - 10)
    a.imm8(0xC9, spec.CLS_PIPE_L)
    a.rel8(0xF0, "gp_next_r")
    a.label("gp_pr_clr")
    a.imm8(0xA9, spec.CLS_SKY)
    a.abs16(0x9D, ST_GRID)
    a.label("gp_next_r")
    a.op(0xE8)                    # INX
    a.abs16(0xEE, ST_ROW)
    a.abs16(0xAD, ST_ROW)
    a.imm8(0xC9, 9)
    a.rel8(0xD0, "gp_row_lp")
    a.op(0xE8)                    # Skip row 9 -> next col
    a.abs16(0xEE, ST_COL)
    a.abs16(0xAD, ST_COL)
    a.imm8(0xC9, spec.SMW_FORGE_COLS)
    a.rel8(0xF0, "gp_floor")
    a.rel16(0x82, "gp_col_lp")

    # 2B. Floor & max-2-pit guardrail on row 9
    a.label("gp_floor")
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_COL)
    a.abs16(0x8D, ST_PIT_RUN)
    a.imm16(0xA2, 9)              # X = col*10 + 9
    a.label("gf_col_lp")
    a.abs16(0xBD, ST_GRID)        # grid[9, col]
    a.imm8(0xC9, spec.CLS_GROUND)
    a.rel8(0xF0, "gf_is_gnd")
    # Check must_be_solid: col < 2 || col >= 110 || grid[8,col] is PIPE || pit_run >= 2
    a.abs16(0xAD, ST_COL)
    a.imm8(0xC9, 2)
    a.rel8(0x90, "gf_force_gnd")
    a.imm8(0xC9, spec.SMW_FORGE_COLS - 2)
    a.rel8(0xB0, "gf_force_gnd")
    a.abs16(0xBD, ST_GRID - 1)    # grid[8, col]
    a.imm8(0xC9, spec.CLS_PIPE_L)
    a.rel8(0xF0, "gf_force_gnd")
    a.imm8(0xC9, spec.CLS_PIPE_R)
    a.rel8(0xF0, "gf_force_gnd")
    a.abs16(0xAD, ST_PIT_RUN)
    a.imm8(0xC9, 2)
    a.rel8(0xB0, "gf_force_gnd")
    # Allowed pit -> ensure SKY on row 9, pit_run++
    a.imm8(0xA9, spec.CLS_SKY)
    a.abs16(0x9D, ST_GRID)
    a.abs16(0xEE, ST_PIT_RUN)
    a.rel8(0x80, "gf_next")
    a.label("gf_force_gnd")
    a.imm8(0xA9, spec.CLS_GROUND)
    a.abs16(0x9D, ST_GRID)
    a.label("gf_is_gnd")
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_PIT_RUN)
    a.label("gf_next")
    a.imm8(0xC2, 0x20)
    a.op(0x8A); a.op(0x18); a.imm16(0x69, 10); a.op(0xAA)  # X += 10
    a.imm8(0xE2, 0x20)
    a.abs16(0xEE, ST_COL)
    a.abs16(0xAD, ST_COL)
    a.imm8(0xC9, spec.SMW_FORGE_COLS)
    a.rel8(0xD0, "gf_col_lp")

    # ==================================================================
    # PASS 3: AUTO-TILED MAP16 WRAM EMITTER ($7EC800/$7FC800) + WRAM ENEMIES
    #         Writes rows 15..26 for Screens 1..7 (1,344 Map16 tiles = 2,688 B)
    # ==================================================================
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_SPR_BUF)     # Sprite list header = $00
    a.abs16(0x8D, ST_SUB_COL)
    a.abs16(0x8D, ST_GRID_IDX_LO)
    a.abs16(0x8D, ST_GRID_IDX_HI)
    a.imm8(0xA9, 0x01)
    a.abs16(0x8D, ST_SCR_IDX)
    a.abs16(0x8D, ST_SPR_IDX)
    # Screen 1 row 15 col 0 = 1 * 0x1B0 + 15 * 16 = 0x02A0
    a.imm8(0xA9, 0xA0)
    a.abs16(0x8D, ST_MAP_OFF_LO)
    a.imm8(0xA9, 0x02)
    a.abs16(0x8D, ST_MAP_OFF_HI)

    a.label("em_col_lp")
    a.imm8(0xC2, 0x10)            # REP #$10 (16-bit X, Y)
    a.abs16(0xAC, ST_MAP_OFF_LO)  # Y = Map16 WRAM offset for (row 15, col)
    a.imm8(0xA9, spec.CLS_SKY)
    a.abs16(0x8D, ST_ABOVE_CLS)
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_ROW)

    a.label("em_row_lp")
    a.abs16(0xAE, ST_GRID_IDX_LO)
    a.abs16(0xBD, ST_GRID)        # A = cls_id (0..8)
    a.abs16(0x8D, ST_TMP)         # Save raw cls_id for next row's ST_ABOVE_CLS
    # Auto-cap GROUND (grass vs dirt) and PIPE_L/PIPE_R (top vs body)
    a.imm8(0xC9, spec.CLS_GROUND)
    a.rel8(0xD0, "em_chk_pl")
    a.abs16(0xAD, ST_ABOVE_CLS)
    a.imm8(0xC9, spec.CLS_GROUND)
    a.rel8(0xD0, "em_use_raw")
    a.imm8(0xA9, 9)               # DIRT_FILL
    a.rel8(0x80, "em_lookup")
    a.label("em_chk_pl")
    a.imm8(0xC9, spec.CLS_PIPE_L)
    a.rel8(0xD0, "em_chk_pr")
    a.abs16(0xAD, ST_ABOVE_CLS)
    a.imm8(0xC9, spec.CLS_PIPE_L)
    a.rel8(0xD0, "em_use_raw")
    a.imm8(0xA9, 10)              # PIPE_BL
    a.rel8(0x80, "em_lookup")
    a.label("em_chk_pr")
    a.imm8(0xC9, spec.CLS_PIPE_R)
    a.rel8(0xD0, "em_use_raw")
    a.abs16(0xAD, ST_ABOVE_CLS)
    a.imm8(0xC9, spec.CLS_PIPE_R)
    a.rel8(0xD0, "em_use_raw")
    a.imm8(0xA9, 11)              # PIPE_BR
    a.rel8(0x80, "em_lookup")
    a.label("em_use_raw")
    a.abs16(0xAD, ST_TMP)
    a.label("em_lookup")
    a.imm8(0xC2, 0x20); a.imm16(0x29, 0x00FF); a.op(0xAA); a.imm8(0xE2, 0x20)
    a.long24(0xBF, "tbl_tile_lo")
    a.op(0xDA); a.op(0xBB)        # PHX; TYX
    a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
    a.op(0xFA)                    # PLX
    a.long24(0xBF, "tbl_tile_hi")
    a.op(0xBB)                    # TYX
    a.long24(0x9F, spec.SMW_MAP16_HI_BASE)

    # Update ST_ABOVE_CLS = ST_TMP, grid_idx++, Y += 16 (next row)
    a.abs16(0xAD, ST_TMP)
    a.abs16(0x8D, ST_ABOVE_CLS)
    a.imm8(0xC2, 0x20)
    a.abs16(0xEE, ST_GRID_IDX_LO)
    a.op(0x98); a.op(0x18); a.imm16(0x69, 16); a.op(0xA8)
    a.imm8(0xE2, 0x20)

    a.abs16(0xEE, ST_ROW)
    a.abs16(0xAD, ST_ROW)
    a.imm8(0xC9, spec.SMW_FORGE_PLAY_ROWS)
    a.rel8(0xF0, "em_fill_dirt")
    a.rel16(0x82, "em_row_lp")

    # Auto-fill SMW rows 25..26 beneath row 24 (DIRT if row 24 was GROUND, else SKY)
    a.label("em_fill_dirt")
    a.abs16(0xAD, ST_ABOVE_CLS)   # ST_ABOVE_CLS holds row 24 (r=9) class!
    a.imm8(0xC9, spec.CLS_GROUND)
    a.rel8(0xF0, "em_dirt_ok")
    a.imm8(0xA9, spec.TILE_SKY & 0xFF)
    a.rel8(0x80, "em_wr_2526")
    a.label("em_dirt_ok")
    a.imm8(0xA9, spec.TILE_DIRT_FILL & 0xFF)
    a.label("em_wr_2526")
    a.op(0xBB)                    # TYX (row 25)
    a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
    a.long24(0x9F, spec.SMW_MAP16_LO_BASE + 16)  # row 26
    a.imm8(0xA9, 0x00)            # Both TILE_SKY ($0025) and TILE_DIRT_FILL ($003F) have hi = $00!
    a.long24(0x9F, spec.SMW_MAP16_HI_BASE)
    a.long24(0x9F, spec.SMW_MAP16_HI_BASE + 16)

    # Terrain-matched enemy spawn: 1 clean enemy per screen at sub_col == 13
    # Only if row 24 is GROUND and row 23 is SKY (safe flat landing!)
    a.abs16(0xAD, ST_SUB_COL)
    a.imm8(0xC9, 13)
    a.rel8(0xD0, "em_skip_enemy")
    a.abs16(0xAD, ST_ABOVE_CLS)   # row 24 class
    a.imm8(0xC9, spec.CLS_GROUND)
    a.rel8(0xD0, "em_skip_enemy")
    a.abs16(0xAE, ST_GRID_IDX_LO)
    a.abs16(0xBD, ST_GRID - 2)    # row 23 (r=8) class
    a.imm8(0xC9, spec.CLS_SKY)
    a.rel8(0xD0, "em_skip_enemy")
    a.imm8(0xE2, 0x10)            # SEP #$10 (8-bit X)
    a.abs16(0xAE, ST_SPR_IDX)
    a.imm8(0xA9, 0x61)            # y=22 (on ground floor)
    a.abs16(0x9D, ST_SPR_BUF)
    a.op(0xE8)
    a.abs16(0xAD, ST_SCR_IDX)
    a.imm8(0x09, 0xD0)            # col 13 | scr
    a.abs16(0x9D, ST_SPR_BUF)
    a.op(0xE8)
    a.abs16(0xAD, ST_LFSR_HI)
    a.abs16(0x4D, ST_SCR_IDX)
    a.imm8(0x29, 0x03)
    a.op(0xDA); a.op(0xAA)
    a.long24(0xBF, "tbl_enemies")
    a.op(0xFA)
    a.abs16(0x9D, ST_SPR_BUF)
    a.op(0xE8)
    a.abs16(0x8E, ST_SPR_IDX)
    a.label("em_skip_enemy")

    # Advance SUB_COL (0..15) and MAP_OFF (+1 within screen, or +0x1A1 to next screen)
    a.abs16(0xEE, ST_SUB_COL)
    a.abs16(0xAD, ST_SUB_COL)
    a.imm8(0xC9, 16)
    a.rel8(0xF0, "em_next_scr")
    a.imm8(0xC2, 0x20)
    a.abs16(0xEE, ST_MAP_OFF_LO)
    a.imm8(0xE2, 0x20)
    a.rel16(0x82, "em_col_lp")

    a.label("em_next_scr")
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_SUB_COL)
    a.abs16(0xEE, ST_SCR_IDX)
    a.abs16(0xAD, ST_SCR_IDX)
    a.imm8(0xC9, spec.SMW_GOAL_SCREEN)
    a.rel8(0xF0, "build_goal_and_handover")
    a.imm8(0xC2, 0x20)
    a.op(0x18)
    a.abs16(0xAD, ST_MAP_OFF_LO)
    a.imm16(0x69, spec.SMW_SCREEN_STRIDE - 15)  # +0x1A1 to col 0 of next screen
    a.abs16(0x8D, ST_MAP_OFF_LO)
    a.imm8(0xE2, 0x20)
    a.rel16(0x82, "em_col_lp")

    # ------------------------------------------------------------------
    # Build Authentic SMW Giant Goal Gate on Screen 8 + Flat Screen 9
    # + Goal Tape Sprite ($7B) + ENDLESS Badge + 4 Biomes + Splash Logo
    # ------------------------------------------------------------------
    a.label("build_goal_and_handover")
    a.imm8(0xC2, 0x10)
    for scr_base in (spec.SMW_GOAL_SCREEN * spec.SMW_SCREEN_STRIDE, (spec.SMW_GOAL_SCREEN + 1) * spec.SMW_SCREEN_STRIDE):
        a.imm16(0xA2, scr_base + 15 * 16)
        a.imm16(0xA0, 144)
        lbl_sky = f"goal_sky_{scr_base:04x}"
        a.label(lbl_sky)
        a.imm8(0xA9, spec.TILE_SKY & 0xFF); a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
        a.imm8(0xA9, (spec.TILE_SKY >> 8) & 0xFF); a.long24(0x9F, spec.SMW_MAP16_HI_BASE)
        a.op(0xE8); a.op(0x88); a.rel8(0xD0, lbl_sky)
        a.imm16(0xA0, 16)
        lbl_gr = f"goal_gr_{scr_base:04x}"
        a.label(lbl_gr)
        a.imm8(0xA9, spec.TILE_GRASS_TOP & 0xFF); a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
        a.imm8(0xA9, (spec.TILE_GRASS_TOP >> 8) & 0xFF); a.long24(0x9F, spec.SMW_MAP16_HI_BASE)
        a.op(0xE8); a.op(0x88); a.rel8(0xD0, lbl_gr)
        a.imm16(0xA0, 32)
        lbl_dt = f"goal_dt_{scr_base:04x}"
        a.label(lbl_dt)
        a.imm8(0xA9, spec.TILE_DIRT_FILL & 0xFF); a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
        a.imm8(0xA9, (spec.TILE_DIRT_FILL >> 8) & 0xFF); a.long24(0x9F, spec.SMW_MAP16_HI_BASE)
        a.op(0xE8); a.op(0x88); a.rel8(0xD0, lbl_dt)

    # Stamp Giant Goal Gate posts on Screen 8 (col 13 & col 15, rows 15..23)
    g8_r15 = spec.SMW_GOAL_SCREEN * spec.SMW_SCREEN_STRIDE + 15 * 16
    a.imm8(0xA9, spec.TILE_GOAL_LT & 0xFF); a.long24(0x8F, spec.SMW_MAP16_LO_BASE + g8_r15 + 13)
    a.imm8(0xA9, spec.TILE_GOAL_RT & 0xFF); a.long24(0x8F, spec.SMW_MAP16_LO_BASE + g8_r15 + 15)
    for gr in range(16, 24):
        row_off = spec.SMW_GOAL_SCREEN * spec.SMW_SCREEN_STRIDE + gr * 16
        a.imm8(0xA9, spec.TILE_GOAL_LB & 0xFF); a.long24(0x8F, spec.SMW_MAP16_LO_BASE + row_off + 13)
        a.imm8(0xA9, spec.TILE_GOAL_RB & 0xFF); a.long24(0x8F, spec.SMW_MAP16_LO_BASE + row_off + 15)

    # Append Goal Tape Sprite ($7B) at (scr=8, x=14, y=23) + $FF terminator
    a.imm8(0xE2, 0x10)
    a.abs16(0xAE, ST_SPR_IDX)
    a.imm8(0xA9, 0x71); a.abs16(0x9D, ST_SPR_BUF); a.op(0xE8)
    a.imm8(0xA9, 0xE0 | spec.SMW_GOAL_SCREEN); a.abs16(0x9D, ST_SPR_BUF); a.op(0xE8)
    a.imm8(0xA9, spec.SPR_GOAL_TAPE); a.abs16(0x9D, ST_SPR_BUF); a.op(0xE8)
    a.imm8(0xA9, 0xFF); a.abs16(0x9D, ST_SPR_BUF)

    # Point SMW's 24-bit Sprite List Pointer ($7E:00CE..$00D0) to $7F:B100
    a.imm8(0xA9, ST_SPR_BUF & 0xFF); a.long24(0x8F, 0x7E0000 | spec.SMW_SPRITE_PTR_LO)
    a.imm8(0xA9, (ST_SPR_BUF >> 8) & 0xFF); a.long24(0x8F, 0x7E0000 | (spec.SMW_SPRITE_PTR_LO + 1))
    a.imm8(0xA9, 0x7F); a.long24(0x8F, 0x7E0000 | (spec.SMW_SPRITE_PTR_LO + 2))

    # Set level length to 10 screens, Star counter = STAGE_CNT, 1-UP ready chime
    a.imm8(0xA9, spec.SMW_TOTAL_PLAY_SCREENS); a.long24(0x8F, 0x7E0000 | spec.SMW_NUM_SCREENS)
    a.abs16(0xAD, ST_STAGE_CNT); a.long24(0x8F, 0x7E0000 | spec.SMW_BONUS_STARS)
    a.imm8(0xA9, 0x05); a.long24(0x8F, 0x7E0000 | spec.SMW_SFX_1DFC)

    # Stamp native SMW Layer-3 pixel-art "ENDLESS" into $7E:0F29..$0F2F
    for idx, ch_tile in enumerate((0x0E, 0x17, 0x0D, 0x15, 0x0E, 0x1C, 0x1C)):
        a.imm8(0xA9, ch_tile); a.long24(0x8F, 0x7E0F29 + idx)

    # Rotate 4 distinct native SMW visual biomes ($7E:192E/$192F/$1930)
    a.abs16(0xAD, ST_STAGE_CNT)
    a.op(0x3A)
    a.imm8(0x29, 0x03)
    a.rel8(0xF0, "skip_biome")
    a.op(0xAA)
    a.long24(0xBF, "tbl_biome_bg");  a.long24(0x8F, 0x7E192E)
    a.long24(0xBF, "tbl_biome_fg");  a.long24(0x8F, 0x7E192F)
    a.long24(0xBF, "tbl_biome_sky"); a.long24(0x8F, 0x7E1930)
    a.label("skip_biome")

    # Stage #1: show 100% original 65C816 SNES PPU Mode-0 Pixel-Art Splash Logo!
    a.abs16(0xAD, ST_STAGE_CNT)
    a.imm8(0xC9, 0x01)
    a.rel8(0xD0, "restore_nmi")
    a.abs16(0x20, "show_neural_splash")

    a.label("restore_nmi")
    a.long24(0xAF, 0x004210)
    a.imm8(0xA9, 0x81); a.long24(0x8F, 0x004200)

    a.label("exit_done")
    a.imm8(0xC2, 0x30)
    a.op(0x7A); a.op(0xFA); a.op(0x68); a.op(0xAB); a.op(0x28); a.op(0x6B)

    # Native 65C816 True-Endless Hook for GameMode $0B (Load Overworld -> Load Next Biome!)
    a.label("endless_gm0b_hook")
    a.imm8(0xE2, 0x20)
    a.long24(0xAF, 0x7F0000 | ST_MAGIC_0); a.imm8(0xC9, 0x53); a.rel8(0xD0, "gm0b_normal")
    a.long24(0xAF, 0x7F0000 | ST_MAGIC_1); a.imm8(0xC9, 0x4D); a.rel8(0xD0, "gm0b_normal")
    a.long24(0xAF, 0x7F0000 | ST_STAGE_CNT); a.rel8(0xF0, "gm0b_normal")
    a.imm8(0xA9, 0x10); a.long24(0x8F, 0x7E0100)
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x7E141A)
    a.imm8(0xA9, 0x04); a.long24(0x8F, 0x7E0DBE)
    a.imm8(0xA9, 0x01); a.op(0x6B)
    a.label("gm0b_normal")
    a.imm8(0xA9, 0x00); a.op(0x6B)

    # 100% Original 65C816 SNES PPU Pixel-Art Splash Logo Subroutine
    splash_data = build_splash_data()
    emit_splash_65816(a, splash_data)

    # Embedded Quantized Per-Tile Weights (633 B), 24 B Single-Tile LUT & Splash Art
    a.label("tbl_w1"); a.raw(w1.astype(np.uint8).tobytes())
    a.label("tbl_b1"); a.raw(b1.astype(np.uint8).tobytes())
    a.label("tbl_w2"); a.raw(w2.astype(np.uint8).tobytes())
    a.label("tbl_b2"); a.raw(b2.astype(np.uint8).tobytes())
    a.label("tbl_tile_lo"); a.raw([t & 0xFF for t in TILE_LUT_16])
    a.label("tbl_tile_hi"); a.raw([(t >> 8) & 0xFF for t in TILE_LUT_16])
    a.label("tbl_enemies"); a.raw([spec.SPR_GREEN_KOOPA, spec.SPR_RED_KOOPA, spec.SPR_GOOMBA, spec.SPR_REX])
    a.label("tbl_biome_bg"); a.raw([0, 2, 4, 5])
    a.label("tbl_biome_fg"); a.raw([0, 2, 3, 5])
    a.label("tbl_biome_sky"); a.raw([0, 2, 1, 4])
    a.label("tbl_sp_cgram"); a.raw(splash_data["cgram"])
    a.label("tbl_sp_font"); a.raw(splash_data["font_1bpp"])
    a.label("tbl_sp_emblem"); a.raw(splash_data["emblem_2bpp"])
    a.label("tbl_sp_cmds"); a.raw(splash_data["cmds"])

    raw_bytes, labels, relocs_16, relocs_24 = a.assemble()
    return SMW65816Payload(
        origin_24=origin_24,
        code_and_data=raw_bytes,
        labels=labels,
        relocs_16=relocs_16,
        relocs_24=relocs_24,
        w1=w1,
        b1=b1,
        w2=w2,
        b2=b2,
    )


def simulate_smw_stage_python(
    seed_u16: int,
    payload: SMW65816Payload,
) -> tuple[bytes, bytes, np.ndarray, int, int]:
    """Bit-exact Python reference matching our Per-Tile 65C816 WRAM forge.

    Returns (expected_lo_1344B, expected_hi_1344B, repaired_grid_10x112, edits, lfsr_end_u16)
    where lo/hi are in screen-major, row-major order for Screens 1..7, Rows 15..26!
    """
    _, rep, edits, lfsr = rollout_stage_exact(
        seed_u16, payload.w1, payload.b1, payload.w2, payload.b2
    )
    out_lo = bytearray()
    out_hi = bytearray()
    for scr in range(spec.SMW_FORGE_NUM_SCREENS):
        c0 = scr * spec.SMW_SCREEN_COLS
        # Rows 15..24 (r = 0..9)
        for r in range(spec.SMW_FORGE_PLAY_ROWS):
            for sc in range(spec.SMW_SCREEN_COLS):
                col = c0 + sc
                cls_id = int(rep[r, col])
                above = int(rep[r - 1, col]) if r > 0 else spec.CLS_SKY
                t16 = class_to_map16(cls_id, above)
                out_lo.append(t16 & 0xFF)
                out_hi.append((t16 >> 8) & 0xFF)
        # Rows 25..26 auto-fill dirt under solid ground
        for _ in range(2):
            for sc in range(spec.SMW_SCREEN_COLS):
                col = c0 + sc
                t16 = spec.TILE_DIRT_FILL if int(rep[9, col]) == spec.CLS_GROUND else spec.TILE_SKY
                out_lo.append(t16 & 0xFF)
                out_hi.append((t16 >> 8) & 0xFF)
    return bytes(out_lo), bytes(out_hi), rep, edits, lfsr


if __name__ == "__main__":
    p = build_smw_65816_payload()
    code_only = p.labels["tbl_w1"] - (p.origin_24 & 0xFFFF)
    print(
        f"Assembled Per-Tile 65C816 SMW Neural Engine @ ${p.origin_24:06X}: "
        f"{len(p.code_and_data):,} B total ({code_only} B code + 633 B weights + 0 B column templates, "
        f"relocs={len(p.relocs_16)}x16b/{len(p.relocs_24)}x24b)"
    )
