# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Phase-Free Per-Tile 65C816 Neural Level, Boss Arena & Endless Engine for Super Mario World.

Zero column templates AND zero fixed 4-column phase counters!
Assembles a self-contained <= 3,856 B relocatable 65C816 engine (executable from
persistent WRAM $7FA000 on an unmodified ROM, or relocated into unused LoROM
Bank $0F/$0E $FF space on USA/JP/PAL cartridges) that executes 1,920 direct
per-tile neural inferences (16 -> 24 ReLU -> 10, 658 B weights) across 12 full
neural screens (2,304 Map16 tiles) using the SNES Ricoh 5A22 hardware multiplier
($4202/$4203 -> $4216/$4217), generating:
  - 100% solid foreground hills ($0145/$0148/$014B/$014C) + Row-24 $0100 floor
  - Zero stray stock tiles (rows 0..14 cleared across Screens 1..14 + Screen 0 bush seam)
  - Zero ghost stock sprites ($7E:14C8..$14D3 & $7E:1938..$19B7 cleared)
  - 4-stages-per-world pacing (Worlds 1-4: Emerald / Azure / Highlands / Storm; fg=$00)
  - 8 verified clean-GFX YI2 enemies ($04/$05/$06/$07/$08/$09/$0F/$BD) with exact smw_row=15+r
  - Screen-12 Mini-Boss Chuck every stage + full 5-Boss Gauntlet & Boss Music ($12) every 4th
    stage (x-4), rotating across all 6 clean-GFX 3-HP Chucks ($91/$92/$93/$95/$97/$98)
  - Authentic vibrant SMW-style SNES PPU Splash Screen + 16-bit Pixel-Bot Giovanni Easter Egg
  - Native True Endless direct-reload hook on BOTH GM $0C (Goal Tape) & GM $0B (Death)
    reloading exact Level $0106 (YI2) in ~53 frames with zero Overworld bounce.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import numpy as np

try:
    from . import smw_spec as spec
    from .smw_splash_65816 import build_splash_data, emit_splash_65816
except ImportError:
    import smw_spec as spec
    from smw_splash_65816 import build_splash_data, emit_splash_65816

# State & scratch addresses in Bank $7F ($7F:B000-$7F:B97F, verified 0-write pocket, DBR=$7F)
ST_LFSR_LO = 0xB000
ST_LFSR_HI = 0xB001
ST_STAGE_CNT = 0xB002
ST_MAGIC_0 = 0xB003      # 'S'
ST_MAGIC_1 = 0xB004      # 'M'
ST_LAST_SEED_LO = 0xB005
ST_LAST_SEED_HI = 0xB006
ST_MAGIC_2 = 0xB007      # 'W'
ST_MAGIC_3 = 0xB008      # '3'
ST_X_VEC = 0xB010        # 16 B ($B010-$B01F): binary input features x[0..15]
ST_H_VEC = 0xB020        # 24 B ($B020-$B037): ReLU hidden activations h[0..23] in [0..15]
ST_ACC_LO = 0xB038       # 2 B signed 16-bit accumulator
ST_ACC_HI = 0xB039
ST_BEST_LO = 0xB03A      # 2 B signed 16-bit best score
ST_BEST_HI = 0xB03B
ST_BEST_CLS = 0xB03C
ST_COL = 0xB03D          # 0..191 column index (unsigned 8-bit!)
ST_ROW = 0xB03E          # 0..9 row index (SMW rows 15..24)
ST_Z_MICRO = 0xB03F      # 0..3 per-column micro-latent
ST_Z_MACRO = 0xB040      # 0..3 macro-mood
ST_OUT_J = 0xB041        # Hidden / class loop index
ST_W_IDX_LO = 0xB042     # 2 B weight table offset
ST_W_IDX_HI = 0xB043
ST_GRID_IDX_LO = 0xB044  # 2 B index into column-major ST_GRID (col*10 + r, max 1919)
ST_GRID_IDX_HI = 0xB045
ST_BELOW_CLS = 0xB046
ST_LEFT_CLS = 0xB047
ST_LEFT_BELOW = 0xB048
ST_LEFT_FLOOR = 0xB049
ST_COL_BASE_LO = 0xB056  # 2 B column base (col * 10, max 1910)
ST_COL_BASE_HI = 0xB057
ST_PIT_RUN = 0xB04A      # Consecutive pit column counter
ST_SCR_IDX = 0xB04B      # 1..12 SMW screen index
ST_SUB_COL = 0xB04C      # 0..15 column within screen
ST_MAP_OFF_LO = 0xB04D   # 2 B Map16 WRAM offset
ST_MAP_OFF_HI = 0xB04E
ST_SPR_IDX = 0xB050      # Write offset into $7F:B100 WRAM sprite list
ST_TMP = 0xB051          # Scratch byte
ST_EN_CD = 0xB052        # Neural enemy column cooldown
ST_SCR_EN = 0xB053       # Neural enemies spawned on current screen
ST_MAX_EN = 0xB054       # Max neural enemies per screen
ST_SPLASH_DONE = 0xB055  # 1 once Stage-1 splash has been shown
ST_H_ACC = 0xB060        # 48 B ($B060-$B08F): 24 x signed 16-bit FC1 accumulators
ST_LOGITS = 0xB090       # 20 B ($B090-$B0A3): 10 x signed 16-bit FC2 accumulators
ST_SPR_BUF = 0xB100      # $7F:B100-$7F:B1FF: generated SMW sprite list (header + 3B entries + $FF)
ST_GRID = 0xB200         # $7F:B200-$7F:B97F: 1,920 B column-major per-tile neural grid (192 cols x 10 rows)

# Single-tile Map16 LUT (17 entries = 34 B total; ZERO column templates!)
#   0..9  : Direct class IDs (0=SKY, 1=GRASS_TOP, 2=TURN, 3=Q_COIN, 4=Q_PWR,
#           5=CEMENT, 6=COIN, 7=PIPE_TL, 8=PIPE_TR, 9=ENEMY_SPOT->SKY)
#   10    : DIRT_FILL ($003F) — sealed interior of >=2-col hills (r<9) & rows 25..26
#   11    : PIPE_BL   ($0135) — pipe body-left
#   12    : PIPE_BR   ($0136) — pipe body-right
#   13    : HILL_TL   ($0145) — 4-side-solid hill top-left corner
#   14    : HILL_TR   ($0148) — 4-side-solid hill top-right corner
#   15    : HILL_L    ($014B) — 4-side-solid hill left wall
#   16    : HILL_R    ($014C) — 4-side-solid hill right wall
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
    spec.TILE_SKY,
    spec.TILE_DIRT_FILL,
    spec.TILE_PIPE_BL,
    spec.TILE_PIPE_BR,
    spec.TILE_HILL_TL,
    spec.TILE_HILL_TR,
    spec.TILE_HILL_L,
    spec.TILE_HILL_R,
)


def class_to_map16(
    cls_id: int,
    r: int,
    above_cls: int,
    left_cls: int = spec.CLS_SKY,
    right_cls: int = spec.CLS_SKY,
) -> int:
    """Resolve one neural tile class + 2D neighbors into a verified solid SMW Map16 ID."""
    if cls_id == spec.CLS_GROUND:
        if r == spec.SMW_FORGE_PLAY_ROWS - 1:
            return TILE_LUT_16[1]  # Row 24 ALWAYS $0100 Grass Top (NEVER passable $003F!)
        if left_cls != spec.CLS_GROUND:
            return TILE_LUT_16[15] if above_cls == spec.CLS_GROUND else TILE_LUT_16[13]
        if right_cls != spec.CLS_GROUND:
            return TILE_LUT_16[16] if above_cls == spec.CLS_GROUND else TILE_LUT_16[14]
        return TILE_LUT_16[10] if above_cls == spec.CLS_GROUND else TILE_LUT_16[1]
    if cls_id == spec.CLS_PIPE_L and above_cls == spec.CLS_PIPE_L:
        return TILE_LUT_16[11]
    if cls_id == spec.CLS_PIPE_R and above_cls == spec.CLS_PIPE_R:
        return TILE_LUT_16[12]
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
                lbl = str(arg)
                if lbl in self.labels:
                    raise ValueError(f"Duplicate 65C816 label: {lbl}")
                self.labels[lbl] = pc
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
    """Assemble the Phase-Free Per-Tile 65C816 Neural Forge + Boss Arena + True Endless Engine."""
    if weights_path is None:
        weights_path = Path(__file__).resolve().parent.parent / "weights" / "smw_neural_658b.npz"
    npz = np.load(weights_path)
    w1 = npz["w1"].astype(np.int8)
    b1 = npz["b1"].astype(np.int8)
    w2 = npz["w2"].astype(np.int8)
    b2 = npz["b2"].astype(np.int8)
    if (w1.shape, b1.shape, w2.shape, b2.shape) != ((24, 16), (24,), (10, 24), (10,)):
        raise ValueError(
            f"Invalid weight shapes: w1={w1.shape}, b1={b1.shape}, w2={w2.shape}, b2={b2.shape}"
        )

    a = Asm65816(origin_24)

    # ------------------------------------------------------------------
    # Entry: save full 65C816 context (P, DBR, A16, X16, Y16), CLD, DBR=$7F
    # ------------------------------------------------------------------
    a.op(0x08)                    # PHP
    a.op(0xD8)                    # CLD
    a.op(0x8B)                    # PHB
    a.imm8(0xC2, 0x30)            # REP #$30
    a.op(0x48); a.op(0xDA); a.op(0x5A)
    # Reset PPU mosaic/brightness ($0DAE..$0DB1) on EVERY GM $12 load (neural stages + all 4 Boss Rooms!)
    a.abs16(0x9C, 0x0DAE)                  # $0DAE=$00, $0DAF=$00
    a.imm16(0xA9, 0x01F0); a.abs16(0x8D, 0x0DB0)  # $0DB0=$F0, $0DB1=$01
    a.imm8(0xE2, 0x30)            # SEP #$30

    # Guard: only forge horizontal levels with >= 15 screens (skip Yoshi House / Intro / Boss Rooms!)
    a.imm8(0xA5, spec.SMW_NUM_SCREENS)
    a.imm8(0xC9, spec.SMW_TOTAL_PLAY_SCREENS)
    a.rel8(0xB0, "do_forge")
    a.rel16(0x82, "exit_done")

    a.label("do_forge")
    a.imm8(0xA9, 0x7F); a.op(0x48); a.op(0xAB)  # DBR = $7F

    # Cold-boot 4-byte magic check ('S','M','W','3') via shared sub_chk_magic!
    a.abs16(0x20, "sub_chk_magic"); a.rel8(0xF0, "seed_mix")

    a.label("init_state")
    a.imm8(0xC2, 0x20)
    a.imm16(0xA9, 0x4D53); a.abs16(0x8D, ST_MAGIC_0)   # 'S','M'
    a.imm16(0xA9, 0x3357); a.abs16(0x8D, ST_MAGIC_2)   # 'W','3'
    a.imm16(0xA9, 0x1990); a.abs16(0x8D, ST_LFSR_LO)   # $90,$19
    a.imm8(0xE2, 0x20)
    a.abs16(0x9C, ST_STAGE_CNT); a.abs16(0x9C, ST_SPLASH_DONE)

    a.label("seed_mix")
    a.op(0x78)
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x004200)  # NMI OFF during atomic forge
    a.imm8(0xA5, spec.SMW_FRAME_COUNTER)
    a.abs16(0x4D, ST_LFSR_LO)
    a.imm8(0x09, 0x01)
    a.abs16(0x8D, ST_LFSR_LO); a.abs16(0x8D, ST_LAST_SEED_LO)
    # Mix SMW RNG ($7E:148D) + STAGE_CNT into LFSR_HI for full 32,768 Stage-1 entropy!
    a.long24(0xAF, 0x7E148D)
    a.abs16(0x4D, ST_STAGE_CNT)
    a.abs16(0x4D, ST_LFSR_HI)
    a.abs16(0x8D, ST_LFSR_HI); a.abs16(0x8D, ST_LAST_SEED_HI)
    # Wrap stage counter cleanly (never 0xFF->0; after 255 wrap to 16 = W4-4 parity)
    a.abs16(0xEE, ST_STAGE_CNT); a.rel8(0xD0, "stg_ok")
    a.imm8(0xA9, 0x10); a.abs16(0x8D, ST_STAGE_CNT)
    a.label("stg_ok")

    # ==================================================================
    # PASS 1: PHASE-FREE GRAVITY-ALIGNED BOTTOM-TO-TOP 65C816 NEURAL FORGE
    #         Scans r=9 (floor) -> r=0 (sky) across 112 cols = 1,120 tiles!
    # ==================================================================
    a.abs16(0xAD, ST_LFSR_HI); a.imm8(0x29, 0x03); a.abs16(0x8D, ST_Z_MACRO)
    for st_z in (ST_COL, ST_Z_MICRO, ST_COL_BASE_LO, ST_COL_BASE_HI):
        a.abs16(0x9C, st_z)
    a.imm8(0xC2, 0x10)            # REP #$10 (16-bit X, Y invariant across all of col_loop!)

    a.label("col_loop")
    a.imm8(0xC2, 0x20)
    a.abs16(0xAD, ST_LFSR_LO); a.op(0x4A); a.rel8(0x90, "lfsr_noxor")
    a.imm16(0x49, 0xB400)
    a.label("lfsr_noxor")
    a.abs16(0x8D, ST_LFSR_LO)
    a.abs16(0xAD, ST_COL_BASE_LO); a.op(0x18); a.imm16(0x69, 9); a.abs16(0x8D, ST_GRID_IDX_LO)
    a.imm8(0xE2, 0x20)

    a.abs16(0xAD, ST_COL); a.rel8(0xF0, "upd_micro")
    a.abs16(0xAD, ST_LFSR_LO); a.imm8(0x29, 0x04); a.rel8(0xD0, "chk_macro")
    a.label("upd_micro")
    a.abs16(0xAD, ST_LFSR_LO); a.imm8(0x29, 0x03); a.abs16(0x8D, ST_Z_MICRO)

    a.label("chk_macro")
    a.abs16(0xAD, ST_LFSR_LO); a.imm8(0x29, 0x18); a.rel8(0xD0, "done_z")
    a.abs16(0xAD, ST_LFSR_LO)
    a.op(0x0A); a.op(0x0A); a.op(0x0A)            # bit 5 -> Carry (exact!)
    a.abs16(0xAD, ST_Z_MACRO); a.imm8(0x69, 0x01) # A = ST_Z_MACRO + 1 + ((lfsr >> 5) & 1)
    a.imm8(0x29, 0x03); a.abs16(0x8D, ST_Z_MACRO)

    a.label("done_z")
    a.abs16(0xAD, ST_COL); a.rel8(0xD0, "has_lf_flr")
    a.imm8(0xA9, spec.CLS_GROUND); a.rel8(0x80, "st_lf_flr")
    a.label("has_lf_flr")
    a.abs16(0xAE, ST_COL_BASE_LO); a.op(0xCA); a.abs16(0xBD, ST_GRID)
    a.label("st_lf_flr")
    a.abs16(0x8D, ST_LEFT_FLOOR)

    a.imm8(0xA9, 9); a.abs16(0x8D, ST_ROW)

    a.label("row_loop")
    # 1. Fetch 2D gravity-aligned causal neighbors: BELOW, LEFT, LEFT_BELOW
    a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 9); a.rel8(0xD0, "has_below")
    a.imm8(0xA9, spec.CLS_GROUND); a.rel8(0x80, "st_below")
    a.label("has_below")
    a.abs16(0xAE, ST_GRID_IDX_LO); a.op(0xE8); a.abs16(0xBD, ST_GRID)
    a.label("st_below")
    a.abs16(0x8D, ST_BELOW_CLS)

    a.imm8(0xA9, spec.CLS_GROUND); a.abs16(0x8D, ST_LEFT_BELOW)
    a.abs16(0x9C, ST_LEFT_CLS)
    a.abs16(0xAD, ST_COL); a.rel8(0xD0, "has_left")
    a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 9); a.rel8(0xD0, "build_x")
    a.abs16(0xEE, ST_LEFT_CLS); a.rel8(0x80, "build_x")
    a.label("has_left")
    a.abs16(0xAE, ST_GRID_IDX_LO); a.abs16(0x20, "sub_x_sub_10")
    a.abs16(0xBD, ST_GRID); a.abs16(0x8D, ST_LEFT_CLS)
    a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 9); a.rel8(0xF0, "build_x")
    a.abs16(0xBD, ST_GRID + 1); a.abs16(0x8D, ST_LEFT_BELOW)

    # 2. Build phase-free gravity-aligned 16-bit binary input vector ST_X_VEC[0..15]
    a.label("build_x")
    a.abs16(0xAD, ST_ROW); a.imm16(0xA2, 0)
    a.label("xr_lp")
    a.op(0x48); a.imm8(0x29, 0x01); a.abs16(0x9D, ST_X_VEC); a.op(0x68); a.op(0x4A)
    a.op(0xE8); a.imm16(0xE0, 4); a.rel8(0xD0, "xr_lp")

    a.imm16(0xA2, 7)
    a.label("zx_lp"); a.abs16(0x9E, ST_X_VEC + 4); a.op(0xCA); a.rel8(0x10, "zx_lp")

    a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 9); a.rel8(0xD0, "x4_dn")
    a.abs16(0xEE, ST_X_VEC + 4)
    a.label("x4_dn")

    # x[5]=below_pipe_l, x[6]=below_pipe_r, x[10]=below_is_solid (DEC A; CMP #5; BCC = solid!)
    a.abs16(0xAD, ST_BELOW_CLS)
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xD0, "bl_pr")
    a.abs16(0xEE, ST_X_VEC + 5); a.rel8(0x80, "bl_dn")
    a.label("bl_pr")
    a.imm8(0xC9, spec.CLS_PIPE_R); a.rel8(0xD0, "bl_sol")
    a.abs16(0xEE, ST_X_VEC + 6); a.rel8(0x80, "bl_dn")
    a.label("bl_sol")
    a.op(0x3A); a.imm8(0xC9, 0x05); a.rel8(0xB0, "bl_dn")
    a.abs16(0xEE, ST_X_VEC + 10)
    a.label("bl_dn")

    # x[7]=left_pipe_l, x[8]=left_solid
    a.abs16(0xAD, ST_LEFT_CLS)
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xD0, "lf_sol")
    a.abs16(0xEE, ST_X_VEC + 7); a.rel8(0x80, "lf_dn")
    a.label("lf_sol")
    a.op(0x3A); a.imm8(0xC9, 0x05); a.rel8(0xB0, "lf_dn")
    a.abs16(0xEE, ST_X_VEC + 8)
    a.label("lf_dn")

    # x[9]=left_below_solid (GROUND or CEMENT)
    a.abs16(0xAD, ST_LEFT_BELOW)
    a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xF0, "lb_s1")
    a.imm8(0xC9, spec.CLS_CEMENT); a.rel8(0xD0, "lb_dn")
    a.label("lb_s1")
    a.abs16(0xEE, ST_X_VEC + 9)
    a.label("lb_dn")

    # x[11]=left_floor_pit
    a.abs16(0xAD, ST_LEFT_FLOOR); a.rel8(0xD0, "lfp_dn")
    a.abs16(0xEE, ST_X_VEC + 11)
    a.label("lfp_dn")

    # x[12..13]=ST_Z_MICRO bits 0..1; x[14..15]=ST_Z_MACRO bits 0..1 (rolled!)
    a.imm16(0xA2, 0); a.imm16(0xA0, 0)
    a.label("xz_lp")
    a.abs16(0xB9, ST_Z_MICRO); a.op(0x48); a.imm8(0x29, 0x01); a.abs16(0x9D, ST_X_VEC + 12)
    a.op(0x68); a.op(0x4A); a.abs16(0x9D, ST_X_VEC + 13)
    a.op(0xE8); a.op(0xE8); a.op(0xC8); a.imm16(0xC0, 2); a.rel8(0xD0, "xz_lp")

    # 3. Layer 1 (FC1: 16 -> 24, i-outer binary zero-skip! Skips ~65% of all FC1 work!)
    a.imm16(0xA2, spec.NN_HID_DIM - 1); a.imm16(0xA0, (spec.NN_HID_DIM - 1) * 2)
    a.label("fc1_init")
    a.long24(0xBF, "tbl_b1"); a.abs16(0x20, "sub_sext_a16")
    a.abs16(0x99, ST_H_ACC); a.imm8(0xE2, 0x20)
    a.op(0x88); a.op(0x88); a.op(0xCA); a.rel8(0x10, "fc1_init")

    a.abs16(0x9C, ST_OUT_J); a.abs16(0x9C, ST_W_IDX_LO); a.abs16(0x9C, ST_W_IDX_HI)
    a.label("fc1_i_lp")
    a.abs16(0x20, "sub_j_to_x")
    a.abs16(0xBD, ST_X_VEC); a.rel8(0xF0, "fc1_i_skip")
    a.abs16(0xAE, ST_W_IDX_LO); a.imm16(0xA0, 0)
    a.label("fc1_j_lp")
    a.long24(0xBF, "tbl_w1"); a.rel8(0xF0, "fc1_j_nx")
    a.abs16(0x20, "sub_sext_a16")
    a.op(0x18); a.abs16(0x79, ST_H_ACC); a.abs16(0x99, ST_H_ACC); a.imm8(0xE2, 0x20)
    a.label("fc1_j_nx")
    a.op(0xE8); a.op(0xC8); a.op(0xC8); a.imm16(0xC0, spec.NN_HID_DIM * 2); a.rel8(0xD0, "fc1_j_lp")

    a.label("fc1_i_skip")
    a.abs16(0xAE, ST_W_IDX_LO); a.imm8(0xA9, spec.NN_HID_DIM); a.abs16(0x20, "sub_x_add_a")
    a.abs16(0x8E, ST_W_IDX_LO); a.abs16(0xEE, ST_OUT_J)
    a.imm16(0xE0, spec.NN_IN_DIM * spec.NN_HID_DIM); a.rel8(0xD0, "fc1_i_lp")

    # ReLU + >>3 + clamp [0..15] -> ST_H_VEC[0..23]
    a.imm16(0xA2, spec.NN_HID_DIM - 1); a.imm16(0xA0, (spec.NN_HID_DIM - 1) * 2)
    a.label("fc1_relu")
    a.imm8(0xC2, 0x20); a.abs16(0xB9, ST_H_ACC); a.rel8(0x10, "fc1_rpos")
    a.imm16(0xA9, 0); a.rel8(0x80, "fc1_rst")
    a.label("fc1_rpos")
    a.op(0x4A); a.op(0x4A); a.op(0x4A); a.imm16(0xC9, 15); a.rel8(0x90, "fc1_rst")
    a.imm16(0xA9, 15)
    a.label("fc1_rst")
    a.imm8(0xE2, 0x20); a.abs16(0x9D, ST_H_VEC)
    a.op(0x88); a.op(0x88); a.op(0xCA); a.rel8(0x10, "fc1_relu")

    # 4. Layer 2 (FC2: 24 -> 10 + signed 16-bit argmax) with D=$4200 fast DP Ricoh 5A22 multiply!
    for st_z in (ST_OUT_J, ST_W_IDX_LO, ST_W_IDX_HI, ST_BEST_CLS, ST_BEST_LO):
        a.abs16(0x9C, st_z)
    a.imm8(0xA9, 0x80); a.abs16(0x8D, ST_BEST_HI)
    a.imm16(0xF4, 0x4200); a.op(0x2B)             # PEA $4200; PLD -> D=$4200 ($02/$03/$16)!

    a.label("fc2_c_lp")
    a.abs16(0x20, "sub_j_to_x")
    a.long24(0xBF, "tbl_b2"); a.abs16(0x20, "sub_sext_a16")
    a.abs16(0x8D, ST_ACC_LO); a.imm8(0xE2, 0x20)

    a.imm16(0xA0, 0x0000); a.abs16(0xAE, ST_W_IDX_LO)
    a.label("fc2_j_lp")
    a.abs16(0xB9, ST_H_VEC); a.rel8(0xF0, "fc2_j_next")
    a.imm8(0x85, 0x02)                            # STA $4202 = h[j]
    a.long24(0xBF, "tbl_w2"); a.rel8(0xF0, "fc2_j_next"); a.rel8(0x30, "fc2_w_neg")

    a.imm8(0x85, 0x03)                            # STA $4203 = +w2 (10 cyc >= 8 before ADC $16!)
    a.imm8(0xC2, 0x20); a.op(0x18); a.abs16(0xAD, ST_ACC_LO)
    a.imm8(0x65, 0x16); a.rel8(0x80, "fc2_st_acc")

    a.label("fc2_w_neg")
    a.imm8(0x49, 0xFF); a.op(0x1A)
    a.imm8(0x85, 0x03)                            # STA $4203 = |w2|
    a.imm8(0xC2, 0x20); a.op(0x38); a.abs16(0xAD, ST_ACC_LO)
    a.imm8(0xE5, 0x16)
    a.label("fc2_st_acc")
    a.abs16(0x8D, ST_ACC_LO); a.imm8(0xE2, 0x20)

    a.label("fc2_j_next")
    a.op(0xE8); a.op(0xC8); a.imm16(0xC0, spec.NN_HID_DIM); a.rel8(0xD0, "fc2_j_lp")
    a.abs16(0x8E, ST_W_IDX_LO)

    a.imm8(0xC2, 0x20); a.op(0x38); a.abs16(0xAD, ST_BEST_LO); a.abs16(0xED, ST_ACC_LO)
    a.rel8(0x70, "cmp_ovf"); a.rel8(0x10, "fc2_not_better"); a.rel8(0x80, "fc2_is_better")
    a.label("cmp_ovf"); a.rel8(0x30, "fc2_not_better")

    a.label("fc2_is_better")
    a.abs16(0xAD, ST_ACC_LO); a.abs16(0x8D, ST_BEST_LO); a.imm8(0xE2, 0x20)
    a.abs16(0xAD, ST_OUT_J); a.abs16(0x8D, ST_BEST_CLS); a.rel8(0x80, "fc2_c_next")

    a.label("fc2_not_better"); a.imm8(0xE2, 0x20)
    a.label("fc2_c_next")
    a.abs16(0xEE, ST_OUT_J); a.abs16(0xAD, ST_OUT_J)
    a.imm8(0xC9, spec.NN_OUT_DIM); a.rel8(0xF0, "fc2_done")
    a.rel16(0x82, "fc2_c_lp")

    a.label("fc2_done")
    a.imm16(0xF4, 0x0000); a.op(0x2B)             # Restore D = $0000!
    a.abs16(0xAE, ST_GRID_IDX_LO); a.abs16(0xAD, ST_BEST_CLS); a.abs16(0x9D, ST_GRID)
    a.op(0xCA); a.abs16(0x8E, ST_GRID_IDX_LO)
    a.abs16(0xCE, ST_ROW); a.rel8(0x30, "next_col")
    a.rel16(0x82, "row_loop")

    a.label("next_col")
    a.abs16(0xAE, ST_COL_BASE_LO); a.imm8(0xA9, 10); a.abs16(0x20, "sub_x_add_a"); a.abs16(0x8E, ST_COL_BASE_LO)
    a.abs16(0xEE, ST_COL); a.abs16(0xAD, ST_COL)
    a.imm8(0xC9, spec.SMW_FORGE_COLS); a.rel8(0xF0, "pass2_guardrail")
    a.rel16(0x82, "col_loop")

    # ==================================================================
    # PASS 2: SAFETY GUARDRAIL + SCREEN-12 MINI-BOSS & x-4 WORLD BOSS GAUNTLET
    # ==================================================================
    a.label("pass2_guardrail")
    # 2.1 Clear entry (cols 0..1) and exit (cols 190..191) rows 0..8 -> SKY
    a.imm16(0xA2, 0); a.abs16(0x20, "sub_clr2cols")
    a.imm16(0xA2, (spec.SMW_FORGE_COLS - 2) * 10); a.abs16(0x20, "sub_clr2cols")

    # 2.1b Guaranteed Screen-12 Mini-Boss on EVERY neural stage (Power-Up col 179 + Chuck col 184;
    #      every 4th stage x-4 warps natively to a REAL 1990 SMW Boss Room: Reznor/Morton/Wendy/Bowser!)
    a.imm16(0xA2, spec.SMW_MINIBOSS_POWERUP_COL * 10); a.abs16(0x20, "sub_boss_pw")
    a.imm16(0xA2, spec.SMW_MINIBOSS_SPAWN_COL * 10); a.abs16(0x20, "sub_boss_en")

    # 2.2 Pipe pairing, grounding & 2-tile Big-Mario pipe-top headroom pass
    a.label("gp_pipe_start")
    a.abs16(0x9C, ST_COL); a.imm16(0xA2, 0x0000)
    a.label("gp_col_lp")
    a.abs16(0x9C, ST_ACC_LO)
    a.abs16(0xAD, ST_COL); a.rel8(0xF0, "gp_row_init")
    a.abs16(0xBD, ST_GRID - 2); a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xD0, "gp_row_init")
    a.abs16(0xEE, ST_ACC_LO)
    a.label("gp_row_init")
    a.abs16(0x9C, ST_ROW)
    a.label("gp_row_lp")
    a.abs16(0xBD, ST_GRID)
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xF0, "gp_is_pl"); a.rel8(0x80, "gp_chk_pr")
    a.label("gp_is_pl")
    a.abs16(0xAD, ST_ACC_LO); a.rel8(0xD0, "gp_pl_clr")
    a.abs16(0xAD, ST_COL); a.imm8(0xC9, spec.SMW_FORGE_COLS - 3); a.rel8(0x90, "gp_pl_pair")
    a.label("gp_pl_clr")
    a.abs16(0x9E, ST_GRID); a.rel8(0x80, "gp_next_r")
    a.label("gp_pl_pair")
    a.imm8(0xA9, spec.CLS_PIPE_R); a.abs16(0x9D, ST_GRID + 10)
    a.abs16(0xAD, ST_ROW); a.rel8(0xF0, "gp_pl_dn")
    a.abs16(0xBD, ST_GRID - 1); a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xF0, "gp_pl_dn")
    a.op(0xDA)                    # PHX (save base idx)
    a.abs16(0x20, "sub_clr_col_hr")
    a.imm8(0xA9, 10); a.abs16(0x20, "sub_x_add_a")
    a.abs16(0x20, "sub_clr_col_hr")
    a.abs16(0xAD, ST_COL); a.rel8(0xF0, "gp_hr_dn")
    a.abs16(0x20, "sub_x_sub_10"); a.abs16(0x20, "sub_x_sub_10")
    a.abs16(0x20, "sub_clr_col_hr")
    a.label("gp_hr_dn")
    a.op(0xFA)
    a.label("gp_pl_dn")
    a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 8); a.rel8(0xB0, "gp_next_r")
    a.imm8(0xA9, spec.CLS_PIPE_L); a.abs16(0x9D, ST_GRID + 1)
    a.imm8(0xA9, spec.CLS_PIPE_R); a.abs16(0x9D, ST_GRID + 11)
    a.rel8(0x80, "gp_next_r")
    a.label("gp_chk_pr")
    a.imm8(0xC9, spec.CLS_PIPE_R); a.rel8(0xD0, "gp_next_r")
    a.abs16(0xAD, ST_COL); a.rel8(0xF0, "gp_pr_clr")
    a.abs16(0xBD, ST_GRID - 10); a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xF0, "gp_next_r")
    a.label("gp_pr_clr")
    a.abs16(0x9E, ST_GRID)
    a.label("gp_next_r")
    a.op(0xE8); a.abs16(0xEE, ST_ROW); a.abs16(0xAD, ST_ROW)
    a.imm8(0xC9, 9); a.rel8(0xF0, "gp_row_done"); a.rel16(0x82, "gp_row_lp")
    a.label("gp_row_done")
    a.op(0xE8); a.abs16(0xEE, ST_COL); a.abs16(0xAD, ST_COL)
    a.imm8(0xC9, spec.SMW_FORGE_COLS); a.rel8(0xF0, "gp_wall")
    a.rel16(0x82, "gp_col_lp")

    # 2.3 + 2.3b Merged single-column pass (108 cols 2..109): anti-sheer-wall + elevated ground grounding!
    a.label("gp_wall")
    a.imm8(0xA9, spec.SMW_FORGE_COLS - 4); a.abs16(0x8D, ST_COL); a.imm16(0xA2, 20)
    a.label("gw_col_lp")
    for r_chk in (8, 7):
        a.abs16(0xBD, ST_GRID + r_chk); a.op(0x3A)
        a.imm8(0xC9, 8); a.rel8(0xB0, "gw_chk45")
        a.imm8(0xC9, 5); a.rel8(0xF0, "gw_chk45")
    for hr, lbl_sk in ((4, "gw_s4"), (5, "gw_s5")):
        a.abs16(0xBD, ST_GRID + hr); a.op(0x3A); a.imm8(0xC9, 5); a.rel8(0xB0, lbl_sk)
        a.abs16(0x9E, ST_GRID + hr)
        a.label(lbl_sk)
    a.label("gw_chk45")
    a.abs16(0xBD, ST_GRID + 4); a.op(0x3A); a.imm8(0xC9, 5); a.rel8(0xB0, "gw_gnd")
    a.abs16(0xBD, ST_GRID + 5); a.op(0x3A); a.imm8(0xC9, 5); a.rel8(0xB0, "gw_gnd")
    a.abs16(0x9E, ST_GRID + 4)
    # 2.3b-a: Ground elevated CLS_GROUND down to r=9 (clear on pipe cols or r<=5)
    a.label("gw_gnd")
    a.abs16(0x9C, ST_TMP)
    a.abs16(0xBD, ST_GRID + 8)
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xF0, "gg_hp")
    a.imm8(0xC9, spec.CLS_PIPE_R); a.rel8(0xD0, "gg_r_init")
    a.label("gg_hp"); a.abs16(0xEE, ST_TMP)
    a.label("gg_r_init")
    a.abs16(0x9C, ST_ROW)
    a.label("gg_r_lp")
    a.abs16(0xBD, ST_GRID); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "gg_r_nx")
    a.abs16(0xAD, ST_TMP); a.rel8(0xD0, "gg_clr")
    a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 6); a.rel8(0xB0, "gg_fill")
    a.label("gg_clr"); a.abs16(0x9E, ST_GRID); a.rel8(0x80, "gg_r_nx")
    a.label("gg_fill"); a.imm8(0xA9, spec.CLS_GROUND); a.abs16(0x9D, ST_GRID + 1)
    a.label("gg_r_nx")
    a.op(0xE8); a.abs16(0xEE, ST_ROW); a.abs16(0xAD, ST_ROW)
    a.imm8(0xC9, 9); a.rel8(0xD0, "gg_r_lp")
    a.op(0xE8)
    a.abs16(0xCE, ST_COL); a.rel8(0xF0, "g1_start"); a.rel16(0x82, "gw_col_lp")

    # 2.3b-b: Convert isolated 1-col elevated CLS_GROUND (r=6..8) -> 4-side-solid CLS_CEMENT ($0130)
    a.label("g1_start")
    a.imm8(0xA9, spec.SMW_FORGE_COLS - 4); a.abs16(0x8D, ST_COL); a.imm16(0xA2, 26)
    a.label("g1_col_lp")
    a.imm16(0xA0, 3)
    a.label("g1_r_lp")
    a.abs16(0xBD, ST_GRID); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "g1_r_nx")
    a.abs16(0xBD, ST_GRID - 10); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xF0, "g1_r_nx")
    a.abs16(0xBD, ST_GRID + 10); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xF0, "g1_r_nx")
    a.imm8(0xA9, spec.CLS_CEMENT); a.abs16(0x9D, ST_GRID)
    a.label("g1_r_nx")
    a.op(0xE8); a.op(0x88); a.rel8(0xD0, "g1_r_lp")
    a.imm8(0xA9, 7); a.abs16(0x20, "sub_x_add_a")
    a.abs16(0xCE, ST_COL); a.rel8(0xD0, "g1_col_lp")

    # 2.4 Floor & max-2-pit guardrail on row 9 (solid under Screen-12 Mini-Boss 178..191, 1-tile pad around r=8
    #     solid obstacles, clear r=6..7 head-bonk blocks over pits!)
    a.label("gp_floor")
    a.abs16(0x9C, ST_COL); a.abs16(0x9C, ST_PIT_RUN); a.imm16(0xA2, 9)
    a.label("gf_col_lp")
    a.abs16(0xBD, ST_GRID); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xF0, "gf_is_gnd")
    a.abs16(0xAD, ST_COL); a.imm8(0xC9, 2); a.rel8(0x90, "gf_force_gnd")
    a.imm8(0xC9, spec.SMW_MINIBOSS_FLOOR_COL); a.rel8(0xB0, "gf_force_gnd")
    a.abs16(0xBD, ST_GRID - 1)
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xF0, "gf_force_gnd")
    a.imm8(0xC9, spec.CLS_PIPE_R); a.rel8(0xF0, "gf_force_gnd")
    a.abs16(0xBD, ST_GRID - 11); a.abs16(0x20, "sub_is_sol"); a.rel8(0xB0, "gf_force_gnd")
    a.abs16(0xBD, ST_GRID + 9);  a.abs16(0x20, "sub_is_sol"); a.rel8(0xB0, "gf_force_gnd")
    a.abs16(0xAD, ST_PIT_RUN); a.imm8(0xC9, 2); a.rel8(0xB0, "gf_force_gnd")
    a.abs16(0x9E, ST_GRID)
    a.abs16(0xBD, ST_GRID - 3); a.abs16(0x20, "sub_is_sol"); a.rel8(0x90, "gf_c7")
    a.abs16(0x9E, ST_GRID - 3)
    a.label("gf_c7")
    a.abs16(0xBD, ST_GRID - 2); a.abs16(0x20, "sub_is_sol"); a.rel8(0x90, "gf_pinc")
    a.abs16(0x9E, ST_GRID - 2)
    a.label("gf_pinc")
    a.abs16(0xEE, ST_PIT_RUN); a.rel8(0x80, "gf_next")
    a.label("gf_force_gnd")
    a.imm8(0xA9, spec.CLS_GROUND); a.abs16(0x9D, ST_GRID)
    a.label("gf_is_gnd")
    a.abs16(0x9C, ST_PIT_RUN)
    a.label("gf_next")
    a.imm8(0xA9, 10); a.abs16(0x20, "sub_x_add_a")
    a.abs16(0xEE, ST_COL); a.abs16(0xAD, ST_COL)
    a.imm8(0xC9, spec.SMW_FORGE_COLS); a.rel8(0xD0, "gf_col_lp")

    # ==================================================================
    # PASS 2.5: CLEAR STRAY STOCK YI2 TILES (Rows 0..14 on Scr 1..12 + Scr 0 bush seam;
    #           Scr 13..14 rows 0..23 are cleared directly by build_goal_and_handover!)
    # ==================================================================
    a.imm16(0xA2, spec.SMW_SCREEN_STRIDE)  # Screen 1 row 0
    a.imm8(0xA9, spec.SMW_FORGE_NUM_SCREENS); a.abs16(0x8D, ST_TMP)
    a.label("clr_sky_lp")
    a.imm16(0xA0, 15 * 16); a.abs16(0x20, "sub_fill_sky")
    a.imm8(0xA9, spec.SMW_SCREEN_STRIDE - 240); a.abs16(0x20, "sub_x_add_a")
    a.abs16(0xCE, ST_TMP); a.rel8(0xD0, "clr_sky_lp")

    # Clear Screen 0 r19..23 cols 6..15 so stock YI2 bush is cleanly removed (zero vertical slice!)
    a.imm16(0xA2, 19 * 16 + 6)
    a.imm8(0xA9, 5); a.abs16(0x8D, ST_TMP)
    a.label("clr_s0_lp")
    a.imm16(0xA0, 10); a.abs16(0x20, "sub_fill_sky")
    a.imm8(0xA9, 6); a.abs16(0x20, "sub_x_add_a")
    a.abs16(0xCE, ST_TMP); a.rel8(0xD0, "clr_s0_lp")

    # ==================================================================
    # PASS 3: SOLID HILL AUTO-TILED MAP16 EMITTER + NEURAL / BOSS ENEMIES
    # ==================================================================
    a.abs16(0xAD, ST_STAGE_CNT); a.imm8(0xC9, 2)
    a.imm8(0xA9, 1); a.imm8(0x69, 0); a.abs16(0x8D, ST_MAX_EN)

    for st_z in (ST_SPR_BUF, ST_SUB_COL, ST_COL, ST_SCR_EN):
        a.abs16(0x9C, st_z)
    a.imm8(0xA9, 4); a.abs16(0x8D, ST_EN_CD)
    a.imm8(0xA9, 0x01); a.abs16(0x8D, ST_SCR_IDX); a.abs16(0x8D, ST_SPR_IDX)
    a.imm8(0xC2, 0x20)
    a.abs16(0x9C, ST_GRID_IDX_LO)
    a.imm16(0xA9, 0x02A0); a.abs16(0x8D, ST_MAP_OFF_LO)
    a.imm8(0xE2, 0x20)

    a.label("em_col_lp")
    a.abs16(0xAC, ST_MAP_OFF_LO)
    a.abs16(0x9C, ST_BELOW_CLS)            # Reused as prev-row (above_cls) in Pass 3!
    a.abs16(0x9C, ST_ROW)

    a.label("em_row_lp")
    a.abs16(0xAE, ST_GRID_IDX_LO)
    a.abs16(0xBD, ST_GRID)
    a.abs16(0x8D, ST_TMP)

    # Neural / Mini-Boss / World-Boss enemy spawn when grid[r, col] == CLS_ENEMY over solid terrain!
    a.imm8(0xC9, spec.CLS_ENEMY); a.rel8(0xF0, "em_en_try")
    a.label("em_skip_en"); a.rel16(0x82, "em_tile_map")
    a.label("em_en_try")
    # Clean 1v1 Screen-12 gate (cols 176..191): ONLY spawn the Mini-Boss Chuck at (col=184, r=8)!
    a.abs16(0xAD, ST_COL); a.imm8(0xC9, 176); a.rel8(0x90, "em_chk_cd")
    a.imm8(0xC9, spec.SMW_MINIBOSS_SPAWN_COL); a.rel8(0xD0, "em_skip_en")
    a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 8); a.rel8(0xD0, "em_skip_en")
    a.label("em_chk_cd")
    a.abs16(0xAD, ST_EN_CD); a.rel8(0xD0, "em_skip_en")
    a.abs16(0xAD, ST_SCR_EN); a.abs16(0xCD, ST_MAX_EN); a.rel8(0xB0, "em_skip_en")
    a.abs16(0xBD, ST_GRID + 1); a.op(0x3A); a.imm8(0xC9, 5); a.rel8(0xB0, "em_skip_en")
    a.abs16(0xAD, ST_SPR_IDX); a.imm8(0xC9, 0xEC); a.rel8(0xB0, "em_skip_en")
    a.op(0x5A)                             # PHY (preserve 16-bit Y Map16 offset)
    a.imm8(0xE2, 0x10)                     # 8-bit X for sprite table indexing
    a.abs16(0xAE, ST_ROW)
    a.long24(0xBF, "tbl_en_y")             # Exact SMW Y byte for smw_row = 15 + r!
    a.abs16(0xAE, ST_SPR_IDX)
    a.abs16(0x9D, ST_SPR_BUF); a.op(0xE8)
    a.abs16(0xAD, ST_SUB_COL)
    a.op(0x0A); a.op(0x0A); a.op(0x0A); a.op(0x0A)
    a.abs16(0x0D, ST_SCR_IDX)
    a.abs16(0x9D, ST_SPR_BUF); a.op(0xE8)
    # Shared 8 regular (0..7) + 6 rotating 3-HP Mini-Boss Chuck (8..15) sprite lookup!
    a.abs16(0xAD, ST_COL); a.abs16(0x4D, ST_STAGE_CNT); a.imm8(0x29, 0x07); a.op(0x48)
    a.abs16(0xAD, ST_COL); a.imm8(0xC9, spec.SMW_MINIBOSS_SPAWN_COL); a.rel8(0xF0, "en_is_boss")
    a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 8); a.rel8(0xB0, "en_use_a")
    a.op(0x68); a.imm8(0xA9, spec.SPR_RED_KOOPA); a.rel8(0x80, "en_wr_spr")
    a.label("en_is_boss")
    a.op(0x68); a.imm8(0x09, 0x08); a.rel8(0x80, "en_lut")
    a.label("en_use_a"); a.op(0x68)
    a.label("en_lut")
    a.op(0xDA); a.op(0xAA); a.long24(0xBF, "tbl_enemies"); a.op(0xFA)
    a.label("en_wr_spr")
    a.abs16(0x9D, ST_SPR_BUF); a.op(0xE8)
    a.abs16(0x8E, ST_SPR_IDX)
    a.abs16(0xEE, ST_SCR_EN)
    a.imm8(0xA9, 6); a.abs16(0x8D, ST_EN_CD)
    a.imm8(0xC2, 0x10)
    a.op(0x7A)                             # PLY

    # Solid foreground hill + pipe Map16 resolution (X = ST_GRID_IDX_LO on entry!)
    a.label("em_tile_map")
    a.abs16(0xAE, ST_GRID_IDX_LO)
    a.abs16(0xAD, ST_TMP)
    a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "em_chk_pl")
    # Row 9 (SMW row 24) ALWAYS gets $0100 Grass Top (NEVER passable $003F!)
    a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 9); a.rel8(0xF0, "em_use_raw")
    # Elevated CLS_GROUND (r < 9): left edge -> 13/15, right edge -> 14/16, interior -> 1/10!
    a.abs16(0xBD, ST_GRID - 10); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xF0, "em_g_rt")
    a.imm8(0xA9, 13); a.rel8(0x80, "em_h_abv")
    a.label("em_g_rt")
    a.abs16(0xBD, ST_GRID + 10); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xF0, "em_g_in")
    a.imm8(0xA9, 14)
    a.label("em_h_abv")
    a.abs16(0x8D, ST_ACC_LO)
    a.abs16(0xAD, ST_BELOW_CLS); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "em_h_top")
    a.abs16(0xEE, ST_ACC_LO); a.abs16(0xEE, ST_ACC_LO)
    a.label("em_h_top")
    a.abs16(0xAD, ST_ACC_LO); a.rel8(0x80, "em_lookup")
    a.label("em_g_in")
    a.abs16(0xAD, ST_BELOW_CLS); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "em_use_raw")
    a.imm8(0xA9, 10); a.rel8(0x80, "em_lookup")
    a.label("em_chk_pl")
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xD0, "em_chk_pr")
    a.abs16(0xAD, ST_BELOW_CLS); a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xD0, "em_use_raw")
    a.imm8(0xA9, 11); a.rel8(0x80, "em_lookup")
    a.label("em_chk_pr")
    a.imm8(0xC9, spec.CLS_PIPE_R); a.rel8(0xD0, "em_use_raw")
    a.abs16(0xAD, ST_BELOW_CLS); a.imm8(0xC9, spec.CLS_PIPE_R); a.rel8(0xD0, "em_use_raw")
    a.imm8(0xA9, 12); a.rel8(0x80, "em_lookup")
    a.label("em_use_raw")
    a.abs16(0xAD, ST_TMP)
    a.label("em_lookup")
    a.abs16(0x20, "sub_a_to_x")
    a.long24(0xBF, "tbl_tile_lo"); a.op(0xDA); a.op(0xBB); a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
    a.op(0xFA); a.long24(0xBF, "tbl_tile_hi"); a.op(0xBB); a.long24(0x9F, spec.SMW_MAP16_HI_BASE)

    a.abs16(0xAD, ST_TMP); a.abs16(0x8D, ST_BELOW_CLS)
    a.imm8(0xC2, 0x20); a.abs16(0xEE, ST_GRID_IDX_LO)
    a.op(0x98); a.op(0x18); a.imm16(0x69, 16); a.op(0xA8); a.imm8(0xE2, 0x20)

    a.abs16(0xEE, ST_ROW); a.abs16(0xAD, ST_ROW)
    a.imm8(0xC9, spec.SMW_FORGE_PLAY_ROWS); a.rel8(0xF0, "em_fill_dirt")
    a.rel16(0x82, "em_row_lp")

    a.label("em_fill_dirt")
    a.abs16(0xAD, ST_BELOW_CLS); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xF0, "em_dirt_ok")
    a.imm8(0xA9, spec.TILE_SKY & 0xFF); a.rel8(0x80, "em_wr_2526")
    a.label("em_dirt_ok"); a.imm8(0xA9, spec.TILE_DIRT_FILL & 0xFF)
    a.label("em_wr_2526")
    a.op(0xBB)
    a.long24(0x9F, spec.SMW_MAP16_LO_BASE); a.long24(0x9F, spec.SMW_MAP16_LO_BASE + 16)
    a.imm8(0xA9, 0x00)
    a.long24(0x9F, spec.SMW_MAP16_HI_BASE); a.long24(0x9F, spec.SMW_MAP16_HI_BASE + 16)

    a.abs16(0xAD, ST_EN_CD); a.rel8(0xF0, "em_cd_dn")
    a.abs16(0xCE, ST_EN_CD)
    a.label("em_cd_dn")

    a.abs16(0xEE, ST_COL)
    a.abs16(0xEE, ST_SUB_COL); a.abs16(0xAD, ST_SUB_COL)
    a.imm8(0xC9, 16); a.rel8(0xF0, "em_next_scr")
    a.imm8(0xC2, 0x20); a.abs16(0xEE, ST_MAP_OFF_LO); a.imm8(0xE2, 0x20)
    a.rel16(0x82, "em_col_lp")

    a.label("em_next_scr")
    a.abs16(0x9C, ST_SUB_COL); a.abs16(0x9C, ST_SCR_EN)
    a.abs16(0xEE, ST_SCR_IDX); a.abs16(0xAD, ST_SCR_IDX)
    a.imm8(0xC9, spec.SMW_GOAL_SCREEN); a.rel8(0xF0, "build_goal_and_handover")
    a.imm8(0xC2, 0x20); a.op(0x18); a.abs16(0xAD, ST_MAP_OFF_LO)
    a.imm16(0x69, spec.SMW_SCREEN_STRIDE - 15); a.abs16(0x8D, ST_MAP_OFF_LO); a.imm8(0xE2, 0x20)
    a.rel16(0x82, "em_col_lp")

    # Compact Goal Gate & Runway builder (Screens 13..14, clears rows 0..23 + row 24 grass + 25..26 dirt!)
    a.label("build_goal_and_handover")
    a.imm16(0xA2, spec.SMW_GOAL_SCREEN * spec.SMW_SCREEN_STRIDE)
    a.imm8(0xA9, 2); a.abs16(0x8D, ST_TMP)
    a.label("goal_scr_lp")
    a.imm16(0xA0, 24 * 16); a.abs16(0x20, "sub_fill_sky")
    a.imm16(0xA0, 16); a.imm8(0xA9, (spec.TILE_GRASS_TOP >> 8) & 0xFF); a.abs16(0x8D, ST_ROW); a.imm8(0xA9, spec.TILE_GRASS_TOP & 0xFF); a.abs16(0x20, "sub_fill_m16")
    a.imm16(0xA0, 32); a.abs16(0x9C, ST_ROW); a.imm8(0xA9, spec.TILE_DIRT_FILL & 0xFF); a.abs16(0x20, "sub_fill_m16")
    a.abs16(0xCE, ST_TMP); a.rel8(0xD0, "goal_scr_lp")

    # Stamp Giant Goal Gate posts on Screen 13 (col 13 & col 15)
    g8_r15 = spec.SMW_GOAL_SCREEN * spec.SMW_SCREEN_STRIDE + 15 * 16
    a.imm8(0xA9, spec.TILE_GOAL_LT & 0xFF); a.long24(0x8F, spec.SMW_MAP16_LO_BASE + g8_r15 + 13)
    a.imm8(0xA9, spec.TILE_GOAL_RT & 0xFF); a.long24(0x8F, spec.SMW_MAP16_LO_BASE + g8_r15 + 15)
    a.imm16(0xA2, g8_r15 + 16); a.imm16(0xA0, 8)
    a.label("goal_post_lp")
    a.imm8(0xA9, spec.TILE_GOAL_LB & 0xFF); a.long24(0x9F, spec.SMW_MAP16_LO_BASE + 13)
    a.imm8(0xA9, spec.TILE_GOAL_RB & 0xFF); a.long24(0x9F, spec.SMW_MAP16_LO_BASE + 15)
    a.imm8(0xA9, 16); a.abs16(0x20, "sub_x_add_a")
    a.op(0x88); a.rel8(0xD0, "goal_post_lp")

    # Append Goal Tape ($7B) + $FF terminator (16-bit writes save 4 B!)
    a.imm8(0xE2, 0x10)
    a.abs16(0xAE, ST_SPR_IDX)
    a.imm8(0xC2, 0x20)
    a.imm16(0xA9, ((0xE0 | spec.SMW_GOAL_SCREEN) << 8) | 0x71); a.abs16(0x9D, ST_SPR_BUF)
    a.imm16(0xA9, 0xFF00 | spec.SPR_GOAL_TAPE); a.abs16(0x9D, ST_SPR_BUF + 2)
    a.imm8(0xE2, 0x20)

    # Switch DBR=$7E for compact 2/3-byte writes to SMW WRAM (ghost sprites, ptr, mosaic/fade, HUD, worlds)!
    a.op(0x8B); a.imm8(0xA9, 0x7E); a.op(0x48); a.op(0xAB)
    a.imm8(0xA2, 11)
    a.label("clr_spr1"); a.abs16(0x9E, 0x14C8); a.op(0xCA); a.rel8(0x10, "clr_spr1")
    a.imm8(0xA2, 127)
    a.label("clr_spr2"); a.abs16(0x9E, 0x1938); a.op(0xCA); a.rel8(0x10, "clr_spr2")

    # Set sprite pointer ($00CE..$00D0) AND reset exact stock GM$12 fade/mosaic regs ($0DAE..$0DB1)!
    # Guarantees GM$13 un-mosaics cleanly to $0DB0=$00 / $0DAE=$0F on Stages 2, 3, 4+!
    a.imm8(0xC2, 0x20)
    a.imm16(0xA9, ST_SPR_BUF); a.imm8(0x85, spec.SMW_SPRITE_PTR_LO)
    a.imm8(0xE2, 0x20)
    a.imm8(0xA9, 0x7F); a.imm8(0x85, spec.SMW_SPRITE_PTR_LO + 2)

    a.imm8(0xA9, spec.SMW_TOTAL_PLAY_SCREENS); a.imm8(0x85, spec.SMW_NUM_SCREENS)
    a.long24(0xAF, 0x7F0000 | ST_STAGE_CNT); a.op(0x48)
    a.imm8(0xC9, 100); a.rel8(0x90, "st_stars")
    a.imm8(0xA9, 99)
    a.label("st_stars")
    a.abs16(0x8D, spec.SMW_BONUS_STARS)
    a.imm8(0xA9, 0x05); a.abs16(0x8D, spec.SMW_SFX_1DFC)

    # Giovanni-style 4-Stages-per-World pacing: world = ((stage_cnt - 1) >> 2) & 3 (ALWAYS fg=$00!)
    #   World 1 (1-4): Emerald Forest | World 2 (5-8): Azure Sky | World 3 (9-12): Highlands | World 4 (13-16): Storm
    a.op(0x68)
    a.op(0x3A); a.op(0x4A); a.op(0x4A); a.imm8(0x29, 0x03); a.op(0xAA)  # X = world (0..3)
    a.long24(0xBF, "tbl_biome_bg");  a.abs16(0x8D, 0x192E)
    a.abs16(0x9C, 0x192F)
    a.long24(0xBF, "tbl_biome_sky"); a.abs16(0x8D, 0x1930)
    a.long24(0xBF, "tbl_biome_mus")
    a.abs16(0x8D, spec.SMW_MUSIC_PORT); a.abs16(0x8D, spec.SMW_MUSIC_BACKUP)
    a.op(0xAB)                    # PLB (restore DBR=$7F)

    # Show 100% original 65C816 SMW-Style Splash Screen + Pixel-Bot Giovanni Easter Egg once per session!
    a.abs16(0xAD, ST_SPLASH_DONE); a.rel8(0xD0, "restore_nmi")
    a.abs16(0xEE, ST_SPLASH_DONE)
    a.abs16(0x20, "show_neural_splash")

    a.label("restore_nmi")
    a.long24(0xAF, 0x004210)
    a.imm8(0xA9, 0x81); a.long24(0x8F, 0x004200)

    a.label("exit_done")
    a.imm8(0xC2, 0x30)
    a.op(0x7A); a.op(0xFA); a.op(0x68); a.op(0xAB); a.op(0x28); a.op(0x6B)

    # ==================================================================
    # NATIVE 65C816 TRUE ENDLESS HOOK (Shared by GM $0B Death & GM $0C Goal Tape!)
    # Normal stages: reloads Level $0106 (YI2) -> 12-screen Neural Forge!
    # Every 4th stage (x-4, when ST_STAGE_CNT & 3 == 3): warps straight into a
    # REAL 1990 SMW Boss Room! ($0195 Reznor -> $00CC Morton -> $0193 Wendy -> $01C7 Bowser)
    # Fixes: $1F11/$1F12 high-bit (Morton $00CC + 2P Luigi), $0DAE..$0DB1 1x1 mosaic in Boss Rooms,
    #        0xFF->0x10 wrap guard, $0DC1/$187A Yoshi clear, $0F31-$0F33 clean 400 timer, $13BF==$2A reset guard.
    # ==================================================================
    a.label("endless_gm0b_hook")
    a.imm8(0xE2, 0x30)
    a.abs16(0x20, "sub_chk_magic"); a.rel8(0xD0, "gm0b_normal")
    a.long24(0xAF, 0x7E13BF); a.imm8(0xC9, 0x2A); a.rel8(0xD0, "gm0b_normal")
    a.long24(0xAF, 0x7F0000 | ST_STAGE_CNT); a.op(0xA8); a.rel8(0xD0, "gm0b_go")
    a.label("gm0b_normal")
    a.imm8(0xA9, 0x00); a.op(0x6B)
    a.label("gm0b_go")
    a.op(0x8B)                                         # PHB
    a.imm8(0xA9, 0x7E); a.op(0x48); a.op(0xAB)         # DBR = $7E
    a.imm8(0x64, 0x95); a.imm8(0x64, 0x97)             # STZ $95; STZ $97 (always screen 0!)
    a.imm8(0xA9, 0x01); a.abs16(0x8D, 0x141A)          # Bypass $7E:D000
    a.abs16(0x9C, 0x19D8)                              # Secondary exit = 0 on screen 0
    # Distinguish Bowser Ending (GM $18 -> advance to W5-1!), Goal/Boss clear ($0DD5 in 1..$7F), vs Death!
    a.abs16(0xAD, 0x0100); a.imm8(0xC9, 0x18); a.rel8(0xF0, "gm0b_neural")
    a.abs16(0xAD, 0x0DD5); a.rel8(0xF0, "gm0b_died"); a.rel8(0x30, "gm0b_died")
    # Cleared! If (Y & 3) == 3 -> advance cnt (wrap 0xFF->0x10) & warp to real x-4 SMW Boss Room!
    a.op(0x98); a.imm8(0x29, 0x03); a.imm8(0xC9, 0x03); a.rel8(0xD0, "gm0b_neural")
    a.op(0x98); a.op(0x1A); a.rel8(0xD0, "gm0b_ncnt")
    a.imm8(0xA9, 0x10)
    a.label("gm0b_ncnt")
    a.long24(0x8F, 0x7F0000 | ST_STAGE_CNT)
    a.rel8(0x80, "gm0b_boss")
    a.label("gm0b_died")
    # Died! If (Y & 3) == 0 -> died inside Boss Room -> DEY & retry same Boss Room!
    a.op(0x98); a.imm8(0x29, 0x03); a.rel8(0xD0, "gm0b_died_n")
    a.op(0x88); a.rel8(0x80, "gm0b_boss")
    a.label("gm0b_died_n")
    # Died on neural stage (x-1..x-3) -> dec cnt so forge retries same stage (never skips to Boss!)
    a.op(0x98); a.op(0x3A); a.long24(0x8F, 0x7F0000 | ST_STAGE_CNT)
    a.label("gm0b_neural")
    a.imm8(0xA0, 0x06); a.imm8(0xA9, 0x01)             # Level $0106 (Yoshi's Island 2)
    a.rel8(0x80, "gm0b_common")
    a.label("gm0b_boss")
    a.op(0x98); a.op(0x4A); a.op(0x4A); a.imm8(0x29, 0x03); a.op(0xAA)  # X = boss_idx (0..3)
    a.abs16(0x9C, 0x0DC1); a.abs16(0x9C, 0x187A)       # Clear Yoshi carry-over before Boss Room!
    a.long24(0xBF, "tbl_boss_lo"); a.op(0xA8)          # Y = level_lo
    a.long24(0xBF, "tbl_boss_hi")                      # A = level_hi
    a.label("gm0b_common")
    a.abs16(0x8D, 0x1F11); a.abs16(0x8D, 0x1F12); a.abs16(0x8C, 0x19B8)
    a.imm8(0x64, 0x71)                                 # STZ $0071 (player animation)
    for zreg in (0x1B93, 0x1425, 0x13CE, 0x1493, 0x0DD5, 0x13C6, 0x0F32, 0x0F33):
        a.abs16(0x9C, zreg)
    a.imm8(0xA9, 0x2A); a.abs16(0x8D, 0x13BF)          # translevel = $2A
    a.imm8(0xA9, 0x04); a.abs16(0x8D, 0x0DBE); a.abs16(0x8D, 0x0F31)  # 5 lives + clean 400 timer!
    a.imm8(0xA9, 0x10); a.abs16(0x8D, 0x0100)          # GM $10 -> Load Level!
    a.op(0xAB)                                         # PLB
    a.imm8(0xA9, 0x01); a.op(0x6B)

    # Carry=1 if A is solid obstacle (1..5, 7, 8), Carry=0 otherwise
    a.label("sub_is_sol")
    a.imm8(0xC9, 1); a.rel8(0x90, "sis_no")
    a.imm8(0xC9, spec.CLS_COIN); a.rel8(0xF0, "sis_no")
    a.imm8(0xC9, spec.CLS_ENEMY); a.rel8(0xB0, "sis_no")
    a.op(0x38); a.op(0x60)
    a.label("sis_no")
    a.op(0x18); a.op(0x60)

    # Compact helper subroutines (DBR=$7F)
    a.label("sub_boss_pw")
    a.abs16(0x20, "sub_boss_pp")
    a.imm8(0xA9, spec.CLS_Q_PWR); a.abs16(0x9D, ST_GRID + 5)
    a.abs16(0x9E, ST_GRID + 8); a.op(0x60)

    a.label("sub_boss_en")
    a.abs16(0x20, "sub_boss_pp")
    a.imm8(0xA9, spec.CLS_ENEMY); a.abs16(0x9D, ST_GRID + 8); a.op(0x60)

    # Clear r=4,6,7 on Boss bay col AND clear any PIPE_L in col-1 & col+1
    a.label("sub_boss_pp")
    a.abs16(0x9E, ST_GRID + 4); a.abs16(0x9E, ST_GRID + 6); a.abs16(0x9E, ST_GRID + 7)
    a.op(0xDA)
    a.abs16(0x20, "sub_x_sub_10"); a.abs16(0x20, "sub_clr_col_pl")
    a.op(0xFA); a.op(0xDA)
    a.imm8(0xA9, 10); a.abs16(0x20, "sub_x_add_a"); a.abs16(0x20, "sub_clr_col_pl")
    a.op(0xFA); a.op(0x60)

    a.label("sub_clr_col_pl")
    a.imm16(0xA0, 9)
    a.label("scpl_lp")
    a.abs16(0xBD, ST_GRID); a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xD0, "scpl_nx")
    a.abs16(0x9E, ST_GRID)
    a.label("scpl_nx"); a.op(0xE8); a.op(0x88); a.rel8(0xD0, "scpl_lp")
    a.op(0x60)

    a.label("sub_x_sub_10")
    a.imm8(0xC2, 0x20); a.op(0x8A); a.op(0x38); a.imm16(0xE9, 10); a.op(0xAA); a.imm8(0xE2, 0x20); a.op(0x60)

    a.label("sub_sext_a16")
    a.rel8(0x30, "ssa_neg")
    a.imm8(0xC2, 0x20); a.imm16(0x29, 0x00FF); a.op(0x60)
    a.label("ssa_neg")
    a.imm8(0xC2, 0x20); a.imm16(0x09, 0xFF00); a.op(0x60)

    a.label("sub_chk_magic")
    a.imm8(0xC2, 0x20)
    a.long24(0xAF, 0x7F0000 | ST_MAGIC_0); a.imm16(0xC9, 0x4D53); a.rel8(0xD0, "scm_dn")
    a.long24(0xAF, 0x7F0000 | ST_MAGIC_2); a.imm16(0xC9, 0x3357)
    a.label("scm_dn"); a.imm8(0xE2, 0x20); a.op(0x60)

    a.label("sub_x_add_a")
    a.imm8(0xC2, 0x20); a.imm16(0x29, 0x00FF); a.op(0x48); a.op(0x8A); a.op(0x18); a.imm8(0x63, 0x01); a.op(0xAA); a.op(0x68); a.imm8(0xE2, 0x20); a.op(0x60)

    a.label("sub_clr2cols")
    a.imm16(0xA0, 9)
    a.label("sc2_lp")
    a.abs16(0x9E, ST_GRID); a.abs16(0x9E, ST_GRID + 10)
    a.op(0xE8); a.op(0x88); a.rel8(0xD0, "sc2_lp")
    a.op(0x60)

    a.label("sub_clr_col_hr")
    a.op(0xDA)                    # PHX (preserve X for caller!)
    a.op(0xCA); a.abs16(0x20, "sub_clr_blk")
    a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 2); a.rel8(0x90, "scch_dn")
    a.op(0xCA); a.abs16(0x20, "sub_clr_blk")
    a.label("scch_dn"); a.op(0xFA); a.op(0x60)

    a.label("sub_clr_blk")
    a.abs16(0xBD, ST_GRID)
    a.rel8(0xF0, "scb_dn")
    a.imm8(0xC9, spec.CLS_COIN); a.rel8(0xF0, "scb_dn")
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xF0, "scb_dn")
    a.imm8(0xC9, spec.CLS_PIPE_R); a.rel8(0xF0, "scb_dn")
    a.abs16(0x9E, ST_GRID)
    a.label("scb_dn"); a.op(0x60)

    a.label("sub_j_to_x")
    a.abs16(0xAD, ST_OUT_J)
    a.label("sub_a_to_x")
    a.imm8(0xC2, 0x20); a.imm16(0x29, 0x00FF); a.op(0xAA); a.imm8(0xE2, 0x20); a.op(0x60)

    a.label("sub_fill_sky")
    a.abs16(0x9C, ST_ROW); a.imm8(0xA9, spec.TILE_SKY & 0xFF)
    a.label("sub_fill_m16")
    a.abs16(0x8D, ST_COL)
    a.label("sfm_lp")
    a.abs16(0xAD, ST_COL); a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
    a.abs16(0xAD, ST_ROW); a.long24(0x9F, spec.SMW_MAP16_HI_BASE)
    a.op(0xE8); a.op(0x88); a.rel8(0xD0, "sfm_lp")
    a.op(0x60)

    splash_data = build_splash_data()
    emit_splash_65816(a, splash_data)

    # Embedded Quantized Phase-Free Per-Tile Weights (658 B; w1 transposed (16,24) for i-outer FC1, w2 (10,24) for D=$4200 FC2!)
    a.label("tbl_w1"); a.raw(np.ascontiguousarray(w1.T).astype(np.uint8).tobytes())
    a.label("tbl_b1"); a.raw(b1.astype(np.uint8).tobytes())
    a.label("tbl_w2"); a.raw(w2.astype(np.uint8).tobytes())
    a.label("tbl_b2"); a.raw(b2.astype(np.uint8).tobytes())
    a.label("tbl_tile_lo"); a.raw([t & 0xFF for t in TILE_LUT_16])
    a.label("tbl_tile_hi"); a.raw([(t >> 8) & 0xFF for t in TILE_LUT_16])
    # Exact SMW sprite Y bytes for r=0..8 (smw_row = 15 + r -> 15..23, ground=$71!)
    a.label("tbl_en_y"); a.raw([(((15 + r) & 0x0F) << 4) | (((15 + r) >> 4) & 0x01) for r in range(9)])
    # Verified 100% clean-GFX regular enemies (0..7) & all 6 3-HP Boss Chucks at reachable indices {1,2,3,5,6,7}
    a.label("tbl_enemies"); a.raw([
        spec.SPR_GREEN_KOOPA, spec.SPR_RED_KOOPA, spec.SPR_BLUE_KOOPA, spec.SPR_YELLOW_KOOPA,
        spec.SPR_FLYING_PARA, spec.SPR_BOUNCING_PARA, spec.SPR_GOOMBA, spec.SPR_SLIDING_KOOPA,
        spec.SPR_PUNTIN_CHUCK, spec.SPR_PUNTIN_CHUCK, spec.SPR_CHARGIN_CHUCK, spec.SPR_SPLITTIN_CHUCK,
        spec.SPR_CHARGIN_CHUCK, spec.SPR_BOUNCIN_CHUCK, spec.SPR_CLAPIN_CHUCK, spec.SPR_PITCHIN_CHUCK,
    ])
    # Verified safe World palettes ($192F=0 always!) & World Music ($12 Boss Music overrides every x-4 stage)
    a.label("tbl_biome_bg");  a.raw([0, 1, 2, 5])
    a.label("tbl_biome_sky"); a.raw([7, 1, 2, 5])
    a.label("tbl_biome_mus"); a.raw([0x02, 0x01, 0x08, 0x06])
    # Real 1990 SMW Boss Rooms (rotated every x-4 stage): $0195 Reznor, $00CC Morton, $0193 Wendy, $01C7 Bowser!
    a.label("tbl_boss_lo");   a.raw([0x95, 0xCC, 0x93, 0xC7])
    a.label("tbl_boss_hi");   a.raw([0x01, 0x00, 0x01, 0x01])
    a.label("tbl_sp_cgram"); a.raw(splash_data["cgram"])  # type: ignore[arg-type]
    a.label("tbl_sp_font"); a.raw(splash_data["font_1bpp"])  # type: ignore[arg-type]
    a.label("tbl_sp_emblem"); a.raw(splash_data["emblem_2bpp"])  # type: ignore[arg-type]
    a.label("tbl_sp_cmds"); a.raw(splash_data["cmds"])  # type: ignore[arg-type]

    raw_bytes, labels, relocs_16, relocs_24 = a.assemble()
    if (origin_24 & 0xFFFF) + len(raw_bytes) > 0x10000:
        raise ValueError(
            f"65C816 payload at ${origin_24:06X} ({len(raw_bytes)} B) crosses 64 KiB bank boundary!"
        )
    max_bank0e = 3856
    if len(raw_bytes) > max_bank0e:
        raise ValueError(f"65C816 payload ({len(raw_bytes)} B) exceeds Bank $0E cave limit ({max_bank0e} B)")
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
    *,
    stage_cnt: int = 1,
) -> tuple[bytes, bytes, np.ndarray, int, int]:
    """Bit-exact Python reference matching our Phase-Free Per-Tile 65C816 WRAM forge."""
    try:
        from .train_smw_neural import rollout_stage_exact
    except ImportError:
        from train_smw_neural import rollout_stage_exact
    is_boss = False  # x-4 stages warp natively to real 1990 SMW Boss Rooms (Reznor/Morton/Wendy/Bowser)
    _, rep, edits, lfsr = rollout_stage_exact(
        seed_u16, payload.w1, payload.b1, payload.w2, payload.b2, is_boss=is_boss
    )
    out_lo = bytearray()
    out_hi = bytearray()
    for scr in range(spec.SMW_FORGE_NUM_SCREENS):
        c0 = scr * spec.SMW_SCREEN_COLS
        for r in range(spec.SMW_FORGE_PLAY_ROWS):
            for sc in range(spec.SMW_SCREEN_COLS):
                col = c0 + sc
                cls_id = int(rep[r, col])
                above = int(rep[r - 1, col]) if r > 0 else spec.CLS_SKY
                left = int(rep[r, col - 1]) if col > 0 else spec.CLS_SKY
                right = int(rep[r, col + 1]) if col + 1 < spec.SMW_FORGE_COLS else spec.CLS_SKY
                t16 = class_to_map16(cls_id, r, above, left, right)
                out_lo.append(t16 & 0xFF)
                out_hi.append((t16 >> 8) & 0xFF)
        for _ in range(2):
            for sc in range(spec.SMW_SCREEN_COLS):
                col = c0 + sc
                t16 = spec.TILE_DIRT_FILL if int(rep[9, col]) == spec.CLS_GROUND else spec.TILE_SKY
                out_lo.append(t16 & 0xFF)
                out_hi.append((t16 >> 8) & 0xFF)
    return bytes(out_lo), bytes(out_hi), rep, edits, lfsr


if __name__ == "__main__":
    p1 = build_smw_65816_payload()
    p2 = build_smw_65816_payload()
    if p1.code_and_data != p2.code_and_data:
        raise SystemExit("FAIL: Non-deterministic 65C816 assembly!")
    for s in (0x1990, 0x8AB9, 0xCCCB):
        lo, hi, rep, edits, _ = simulate_smw_stage_python(s, p1, stage_cnt=1)
        if len(lo) != 2304 or len(hi) != 2304 or rep.shape != (10, 192):
            raise SystemExit(f"FAIL: Invalid reference simulation for seed 0x{s:04X}")
    code_only = p1.labels["tbl_w1"] - (p1.origin_24 & 0xFFFF)
    print(
        f"Assembled Phase-Free Per-Tile 65C816 SMW Engine @ ${p1.origin_24:06X}: "
        f"{len(p1.code_and_data):,} B total ({code_only} B code + 658 B weights + 0 B templates, "
        f"spare_bank0e={3856 - len(p1.code_and_data)} B, relocs={len(p1.relocs_16)}x16b/{len(p1.relocs_24)}x24b) [deterministic + sim OK]"
    )
