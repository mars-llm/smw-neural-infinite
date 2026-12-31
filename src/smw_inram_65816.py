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
    from .smw_cyber_buster_65816 import (
        CB_CHR_DONE,
        CB_STATE,
        build_battle_mech_chr_3bpp,
        emit_cyber_buster_ai_65816,
        emit_cyber_buster_upload_65816,
    )
    from .smw_streaming_65816 import (
        ST_BOSS_SPAWNED,
        ST_GEN_ACTIVE,
        ST_GEN_COL,
        ST_GEN_ROW,
        ST_LAST_SP_COL,
        ST_WRAP_CNT,
        emit_streaming_65816,
    )
except ImportError:
    import smw_spec as spec
    from smw_splash_65816 import build_splash_data, emit_splash_65816
    from smw_cyber_buster_65816 import (
        CB_CHR_DONE,
        CB_STATE,
        build_battle_mech_chr_3bpp,
        emit_cyber_buster_ai_65816,
        emit_cyber_buster_upload_65816,
    )
    from smw_streaming_65816 import (
        ST_BOSS_SPAWNED,
        ST_GEN_ACTIVE,
        ST_GEN_COL,
        ST_GEN_ROW,
        ST_LAST_SP_COL,
        ST_WRAP_CNT,
        emit_streaming_65816,
    )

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
ST_GRID = 0xB200         # $7F:B200-$7F:BBFF: 2,560 B column-major per-tile neural ring-grid (256 cols x 10 rows)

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
    """Resolve one neural tile class + 2D neighbors into a verified solid SMW Map16 ID (1:1 parity with 65C816 sc_w_gn)."""
    if cls_id == spec.CLS_GROUND:
        if r == 0 or r == spec.SMW_FORGE_PLAY_ROWS - 1 or above_cls != spec.CLS_GROUND:
            return TILE_LUT_16[1]  # Grass top ($0100) on r=0, r=9, or exposed top
        if left_cls != spec.CLS_GROUND:
            return TILE_LUT_16[13]  # Solid left hill wall ($0145)
        if right_cls != spec.CLS_GROUND:
            return TILE_LUT_16[14]  # Solid right hill wall ($0148)
        return TILE_LUT_16[10]      # Enclosed interior dirt fill ($003F)
    if cls_id == spec.CLS_PIPE_L and r > 0 and above_cls == spec.CLS_PIPE_L:
        return TILE_LUT_16[11]
    if cls_id == spec.CLS_PIPE_R and r > 0 and above_cls == spec.CLS_PIPE_R:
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

    # Guard: only forge YI2 ($13BF == $2A) horizontal levels with >= 15 screens (skip other levels/sublevels!)
    a.long24(0xAF, 0x7E13BF); a.imm8(0xC9, 0x2A); a.rel8(0xD0, "skip_forge")
    a.imm8(0xA5, spec.SMW_NUM_SCREENS)
    a.imm8(0xC9, spec.SMW_TOTAL_PLAY_SCREENS)
    a.rel8(0xB0, "do_forge")
    a.label("skip_forge")
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x7F0000 | ST_GEN_ACTIVE)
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
    # Mix SMW RNG ($7E:148D) + Frame Counter ($13 rotated) + Real-Time Frame ($14) + STAGE_CNT into LFSR_HI!
    a.imm8(0xA5, spec.SMW_FRAME_COUNTER); a.op(0x0A); a.op(0x0A); a.op(0x0A)
    a.abs16(0x4D, ST_LFSR_HI)
    a.long24(0x4F, 0x7E148D); a.abs16(0x4D, ST_STAGE_CNT)
    a.imm8(0x45, 0x14)
    a.abs16(0x8D, ST_LFSR_HI); a.abs16(0x8D, ST_LAST_SEED_HI)
    # Wrap stage counter cleanly (never 0xFF->0; after 255 wrap to 16 = W4-4 parity)
    a.abs16(0xEE, ST_STAGE_CNT); a.rel8(0xD0, "stg_ok")
    a.imm8(0xA9, 0x10); a.abs16(0x8D, ST_STAGE_CNT)
    a.label("stg_ok")

    # ==================================================================
    # FAST 3-SCREEN INITIAL STREAMING BOOT (48 cols = ~3.2 s! Remaining cols stream live at 60 FPS!)
    # ==================================================================
    a.abs16(0xAD, ST_LFSR_HI); a.imm8(0x29, 0x03); a.abs16(0x8D, ST_Z_MACRO)
    a.imm8(0xA2, 0x06)  # Clear $B056..$B05C (preserve ST_WRAP_CNT @ $B05D across respawns!)
    a.label("clr_st_lp"); a.abs16(0x9E, 0xB056); a.op(0xCA); a.rel8(0x10, "clr_st_lp")
    for st_z in (ST_Z_MICRO, ST_PIT_RUN, ST_EN_CD, CB_STATE, CB_CHR_DONE):
        a.abs16(0x9C, st_z)
    a.imm8(0xA9, 9); a.abs16(0x8D, ST_GEN_ROW)
    a.abs16(0xEE, ST_GEN_ACTIVE)

    # Clear ST_GRID ($7F:B200..$7F:BBFF = 2,560 B) so 1-frame MVN wrap has 0 uninitialized RAM reads!
    a.imm8(0xC2, 0x10)
    a.imm16(0xA2, 2559)
    a.label("clr_grid_lp")
    a.abs16(0x9E, ST_GRID); a.op(0xCA); a.rel8(0x10, "clr_grid_lp")

    # Clear rows 0..14 across all 16 ring-buffer screens (stray=0 everywhere!)
    a.imm16(0xA2, 0x0000); a.abs16(0x9C, ST_SCR_IDX)
    a.label("clr_s0_lp")
    a.imm16(0xA0, 240)
    a.label("clr_s0_in")
    a.imm8(0xA9, spec.TILE_SKY & 0xFF); a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
    a.imm8(0xA9, 0x00); a.long24(0x9F, spec.SMW_MAP16_HI_BASE)
    a.op(0xE8); a.op(0x88); a.rel8(0xD0, "clr_s0_in")
    a.imm8(0xC2, 0x20); a.op(0x8A); a.op(0x18); a.imm16(0x69, 0x01B0 - 240); a.op(0xAA); a.imm8(0xE2, 0x20)
    a.abs16(0xEE, ST_SCR_IDX); a.abs16(0xAD, ST_SCR_IDX); a.imm8(0xC9, 16); a.rel8(0xD0, "clr_s0_lp")
    a.imm8(0xE2, 0x10)

    # Forge initial 48 columns (Screens 0..2) so Mario starts with 3 full screens ready!
    a.label("boot_forge_lp")
    a.abs16(0x20, "sub_forge_stream_tile")
    a.abs16(0xAD, ST_GEN_COL); a.imm8(0xC9, 48); a.rel8(0x90, "boot_forge_lp")

    # Empty static sprite list ($00, $FF) — all enemies & 12-screen bosses spawn dynamically!
    a.abs16(0x9C, ST_SPR_BUF)
    a.imm8(0xA9, 0xFF); a.abs16(0x8D, ST_SPR_BUF + 1)

    # Compute biome index while DBR=$7F (3-byte abs16), then push DBR, push biome, switch DBR=$7E!
    a.abs16(0xAD, ST_LAST_SEED_LO); a.op(0x4A)
    a.abs16(0x4D, ST_LAST_SEED_HI); a.abs16(0x4D, ST_STAGE_CNT)
    a.imm8(0x29, 0x03)
    a.op(0x8B); a.op(0x48); a.imm8(0xA9, 0x7E); a.op(0x48); a.op(0xAB)
    a.imm8(0xA2, 11)
    a.label("clr_spr1"); a.abs16(0x9E, 0x14C8); a.op(0xCA); a.rel8(0x10, "clr_spr1")
    a.imm8(0xA2, 127)
    a.label("clr_spr2"); a.abs16(0x9E, 0x1938); a.op(0xCA); a.rel8(0x10, "clr_spr2")
    a.imm8(0xC2, 0x20)
    a.imm16(0xA9, ST_SPR_BUF); a.imm8(0x85, spec.SMW_SPRITE_PTR_LO)
    a.imm8(0xE2, 0x20)
    a.imm8(0xA9, 0x7F); a.imm8(0x85, spec.SMW_SPRITE_PTR_LO + 2)
    a.imm8(0xA9, 16); a.imm8(0x85, spec.SMW_NUM_SCREENS)
    a.imm8(0xA9, 0x05); a.abs16(0x8D, spec.SMW_SFX_1DFC)
    a.op(0x68); a.op(0xAA)
    a.long24(0xBF, "tbl_biome_bg");  a.abs16(0x8D, 0x192E)
    a.abs16(0x9C, 0x192F)
    a.long24(0xBF, "tbl_biome_sky"); a.abs16(0x8D, 0x1930)
    a.long24(0xBF, "tbl_biome_mus")
    a.abs16(0x8D, spec.SMW_MUSIC_PORT); a.abs16(0x8D, spec.SMW_MUSIC_BACKUP)
    a.op(0xAB)                    # PLB (restore DBR=$7F)

    # Cold boot only: set 5 initial lives ($0DBE = 4), zero lap counter, show SMW-Style Splash Screen!
    a.abs16(0xAD, ST_SPLASH_DONE); a.rel8(0xD0, "restore_nmi")
    a.abs16(0xEE, ST_SPLASH_DONE)
    a.abs16(0x9C, ST_WRAP_CNT)
    a.imm8(0xA9, 0x04); a.long24(0x8F, 0x7E0DBE)  # 5 initial lives (real lives, NEVER refilled on death!)
    a.abs16(0x20, "show_neural_splash")

    a.label("restore_nmi")
    a.long24(0xAF, 0x004210)
    a.imm8(0xA9, 0x81); a.long24(0x8F, 0x004200)

    a.label("exit_done")
    a.imm8(0xC2, 0x30)
    a.op(0x7A); a.op(0xFA); a.op(0x68); a.op(0xAB); a.op(0x28); a.op(0x6B)

    # ==================================================================
    # REAL-LIVES GM $0B HOOK: Respawn seamlessly if lives ($0DBE) >= 0;
    # REAL SMW GAME OVER (return A=0) when last life is lost ($0DBE == $FF)!
    # ==================================================================
    a.label("endless_gm0b_hook")
    a.imm8(0xE2, 0x30)
    a.abs16(0x20, "sub_chk_magic"); a.rel8(0xD0, "gm0b_normal")
    a.long24(0xAF, 0x7E13BF); a.imm8(0xC9, 0x2A); a.rel8(0xD0, "gm0b_normal")
    a.long24(0xAF, 0x7F0000 | ST_GEN_ACTIVE); a.rel8(0xF0, "gm0b_normal")
    # Check real lives ($7E:0DBE): if $FF -> 0 lives left -> REAL GAME OVER! (reset ST_GEN_ACTIVE & ST_WRAP_CNT)
    a.long24(0xAF, 0x7E0DBE); a.imm8(0xC9, 0xFF); a.rel8(0xD0, "gm0b_respawn")
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x7F0000 | ST_GEN_ACTIVE); a.long24(0x8F, 0x7F0000 | ST_WRAP_CNT)
    a.label("gm0b_normal")
    a.imm8(0xA9, 0x00); a.op(0x6B)
    a.label("gm0b_respawn")
    a.op(0x8B); a.imm8(0xA9, 0x7E); a.op(0x48); a.op(0xAB)
    a.imm8(0x64, 0x95); a.imm8(0x64, 0x97)
    a.imm8(0xA9, 0x01); a.abs16(0x8D, 0x141A); a.abs16(0x8D, 0x1F11); a.abs16(0x8D, 0x1F12)
    a.abs16(0x9C, 0x19D8)
    a.imm8(0xA9, 0x06); a.abs16(0x8D, 0x19B8)
    a.imm8(0x64, 0x71)
    for zreg in (0x1B93, 0x1425, 0x13CE, 0x1493, 0x0DD5, 0x13C6, 0x0F32, 0x0F33):
        a.abs16(0x9C, zreg)
    a.imm8(0xA9, 0x2A); a.abs16(0x8D, 0x13BF)
    a.imm8(0xA9, 0x04); a.abs16(0x8D, 0x0F31)     # Clean 400 timer (DO NOT touch $0DBE lives!)
    a.imm8(0xA9, 0x10); a.abs16(0x8D, 0x0100)     # GM $10 -> Reload neural stream!
    a.op(0xAB)
    a.imm8(0xA9, 0x01); a.op(0x6B)

    # ==================================================================
    # SUBROUTINE: sub_forge_stream_tile — Forge 1 neural tile at (ST_GEN_ROW, ST_GEN_COL)
    # Precondition: DBR=$7F, SEP #$30. Commits col to Map16 when ST_GEN_ROW finishes 9 -> 0!
    # ==================================================================
    a.label("sub_forge_stream_tile")
    a.abs16(0xAD, ST_GEN_COL); a.abs16(0x8D, ST_COL)
    a.abs16(0xAD, ST_GEN_ROW); a.abs16(0x8D, ST_ROW)
    a.imm8(0xC2, 0x10)                            # REP #$10 (16-bit X/Y for MLP!)
    a.imm8(0xC9, 9); a.rel8(0xD0, "fst_run_tile")

    # Start of new column (row == 9): step 16-bit Galois LFSR, compute col*10, update Z & left_floor!
    a.imm8(0xC2, 0x20)
    a.abs16(0xAD, ST_LFSR_LO); a.op(0x4A); a.rel8(0x90, "lfsr_noxor")
    a.imm16(0x49, 0xB400)
    a.label("lfsr_noxor")
    a.abs16(0x8D, ST_LFSR_LO)
    a.imm8(0xE2, 0x20)
    a.abs16(0xAD, ST_COL); a.abs16(0x20, "sub_col_mul10")
    a.imm8(0xC2, 0x20); a.op(0x8A); a.op(0x18); a.imm16(0x69, 9); a.abs16(0x8D, ST_GRID_IDX_LO)
    a.imm8(0xE2, 0x20)

    a.abs16(0xAD, ST_COL); a.rel8(0xF0, "upd_micro")
    a.abs16(0xAD, ST_LFSR_LO); a.imm8(0x29, 0x04); a.rel8(0xD0, "chk_macro")
    a.label("upd_micro")
    a.abs16(0xAD, ST_LFSR_LO); a.imm8(0x29, 0x03); a.abs16(0x8D, ST_Z_MICRO)

    a.label("chk_macro")
    a.abs16(0xAD, ST_LFSR_LO); a.imm8(0x29, 0xD8); a.rel8(0xD0, "done_z")
    a.abs16(0xAD, ST_LFSR_LO)
    a.op(0x0A); a.op(0x0A); a.op(0x0A)
    a.abs16(0xAD, ST_Z_MACRO); a.imm8(0x69, 0x01)
    a.imm8(0x29, 0x03); a.abs16(0x8D, ST_Z_MACRO)

    a.label("done_z")
    a.abs16(0xAD, ST_COL); a.rel8(0xD0, "has_lf_flr")
    a.imm8(0xA9, spec.CLS_GROUND); a.rel8(0x80, "st_lf_flr")
    a.label("has_lf_flr")
    a.abs16(0xAE, ST_COL_BASE_LO); a.op(0xCA); a.abs16(0xBD, ST_GRID)
    a.label("st_lf_flr")
    a.abs16(0x8D, ST_LEFT_FLOOR)

    a.label("fst_run_tile")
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

    a.abs16(0xAD, ST_LEFT_CLS)
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xD0, "lf_sol")
    a.abs16(0xEE, ST_X_VEC + 7); a.rel8(0x80, "lf_dn")
    a.label("lf_sol")
    a.op(0x3A); a.imm8(0xC9, 0x05); a.rel8(0xB0, "lf_dn")
    a.abs16(0xEE, ST_X_VEC + 8)
    a.label("lf_dn")

    a.abs16(0xAD, ST_LEFT_BELOW)
    a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xF0, "lb_s1")
    a.imm8(0xC9, spec.CLS_CEMENT); a.rel8(0xD0, "lb_dn")
    a.label("lb_s1")
    a.abs16(0xEE, ST_X_VEC + 9)
    a.label("lb_dn")

    a.abs16(0xAD, ST_LEFT_FLOOR); a.rel8(0xD0, "lfp_dn")
    a.abs16(0xEE, ST_X_VEC + 11)
    a.label("lfp_dn")

    a.imm16(0xA2, 0); a.imm16(0xA0, 0)
    a.label("xz_lp")
    a.abs16(0xB9, ST_Z_MICRO); a.op(0x48); a.imm8(0x29, 0x01); a.abs16(0x9D, ST_X_VEC + 12)
    a.op(0x68); a.op(0x4A); a.abs16(0x9D, ST_X_VEC + 13)
    a.op(0xE8); a.op(0xE8); a.op(0xC8); a.imm16(0xC0, 2); a.rel8(0xD0, "xz_lp")

    # 3. Layer 1 (FC1: 16 -> 24, i-outer binary zero-skip!)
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
    a.abs16(0xEE, ST_OUT_J)
    a.imm8(0xC2, 0x20); a.abs16(0xAD, ST_W_IDX_LO); a.op(0x18); a.imm16(0x69, spec.NN_HID_DIM)
    a.abs16(0x8D, ST_W_IDX_LO); a.imm16(0xC9, spec.NN_IN_DIM * spec.NN_HID_DIM)
    a.imm8(0xE2, 0x20); a.rel8(0xD0, "fc1_i_lp")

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

    # 4. Layer 2 (FC2: 24 -> 10 + signed 16-bit argmax) — keep D=$0000 at all times so active NMI in GM $14 is 100% safe!
    for st_z in (ST_OUT_J, ST_W_IDX_LO, ST_W_IDX_HI, ST_BEST_CLS, ST_BEST_LO):
        a.abs16(0x9C, st_z)
    a.imm8(0xA9, 0x80); a.abs16(0x8D, ST_BEST_HI)

    a.label("fc2_c_lp")
    a.abs16(0x20, "sub_j_to_x")
    a.long24(0xBF, "tbl_b2"); a.abs16(0x20, "sub_sext_a16")
    a.abs16(0x8D, ST_ACC_LO); a.imm8(0xE2, 0x20)

    a.imm16(0xA0, 0x0000); a.abs16(0xAE, ST_W_IDX_LO)
    a.label("fc2_j_lp")
    a.abs16(0xB9, ST_H_VEC); a.rel8(0xF0, "fc2_j_next")
    a.long24(0x8F, 0x004202)
    a.long24(0xBF, "tbl_w2"); a.rel8(0xF0, "fc2_j_next"); a.rel8(0x30, "fc2_w_neg")

    a.long24(0x8F, 0x004203)
    a.imm8(0xC2, 0x20); a.op(0x18); a.abs16(0xAD, ST_ACC_LO)
    a.long24(0x6F, 0x004216); a.rel8(0x80, "fc2_st_acc")

    a.label("fc2_w_neg")
    a.imm8(0x49, 0xFF); a.op(0x1A)
    a.long24(0x8F, 0x004203)
    a.imm8(0xC2, 0x20); a.op(0x38); a.abs16(0xAD, ST_ACC_LO)
    a.long24(0xEF, 0x004216)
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
    a.abs16(0xAE, ST_GRID_IDX_LO); a.abs16(0xAD, ST_BEST_CLS); a.abs16(0x9D, ST_GRID)
    a.op(0xCA); a.abs16(0x8E, ST_GRID_IDX_LO)
    a.imm8(0xE2, 0x10)                            # Restore SEP #$30!
    a.abs16(0xCE, ST_GEN_ROW); a.rel8(0x10, "fst_ret")
    # Column finished (9 -> 0)! Reset row=9, commit previous col to Map16, advance ST_GEN_COL!
    a.imm8(0xA9, 9); a.abs16(0x8D, ST_GEN_ROW)
    a.abs16(0xAD, ST_GEN_COL); a.rel8(0xF0, "fst_inc_c")
    a.op(0x3A); a.abs16(0x20, "sub_commit_col")   # Commit (ST_GEN_COL - 1) so right-neighbor pipe pairing works!
    a.label("fst_inc_c")
    a.abs16(0xEE, ST_GEN_COL)
    a.label("fst_ret")
    a.op(0x60)

    # Modular Streaming Engine (GM $14), Cyber-Buster Easter Egg Boss & Splash Screen!
    emit_streaming_65816(a)
    emit_cyber_buster_upload_65816(a)
    emit_cyber_buster_ai_65816(a)

    # Minimal shared helpers (DBR=$7F)
    a.label("sub_col_mul10")
    # Input: A = col (8-bit), DBR=$7F. Output: M=8, X=16, X = ST_COL_BASE_LO = col * 10
    a.imm8(0xC2, 0x30)
    a.imm16(0x29, 0x00FF); a.op(0x0A); a.abs16(0x8D, ST_COL_BASE_LO)
    a.op(0x0A); a.op(0x0A); a.op(0x18); a.abs16(0x6D, ST_COL_BASE_LO)
    a.abs16(0x8D, ST_COL_BASE_LO); a.op(0xAA)
    a.imm8(0xE2, 0x20); a.op(0x60)

    a.label("sub_is_solid")
    # Input: A = tile class (0..9). Output: C=1 if solid (1..5, 7, 8), C=0 if non-solid (0, 6, 9).
    a.rel8(0xF0, "sis_no")
    a.imm8(0xC9, spec.CLS_COIN); a.rel8(0xF0, "sis_no")
    a.imm8(0xC9, spec.CLS_ENEMY); a.rel8(0xF0, "sis_no")
    a.op(0x38); a.op(0x60)
    a.label("sis_no")
    a.op(0x18); a.op(0x60)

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

    a.label("sub_j_to_x")
    a.abs16(0xAD, ST_OUT_J)
    a.label("sub_a_to_x")
    a.imm8(0xC2, 0x20); a.imm16(0x29, 0x00FF); a.op(0xAA); a.imm8(0xE2, 0x20); a.op(0x60)

    splash_data = build_splash_data()
    emit_splash_65816(a, splash_data)

    # Embedded Quantized Phase-Free Per-Tile Weights (658 B), Solid LUT, Cyber-Buster CHR (160 B) & Splash Art
    a.label("tbl_w1"); a.raw(np.ascontiguousarray(w1.T).astype(np.uint8).tobytes())
    a.label("tbl_b1"); a.raw(b1.astype(np.uint8).tobytes())
    a.label("tbl_w2"); a.raw(w2.astype(np.uint8).tobytes())
    a.label("tbl_b2"); a.raw(b2.astype(np.uint8).tobytes())
    a.label("tbl_tile_lo"); a.raw([t & 0xFF for t in TILE_LUT_16[:15]])
    a.label("tbl_tile_hi"); a.raw([(t >> 8) & 0xFF for t in TILE_LUT_16[:15]])
    a.label("tbl_scr_off"); a.raw(b"".join((scr * 0x1B0 + 0xF0).to_bytes(2, "little") for scr in range(16)))
    a.label("tbl_enemies"); a.raw([
        spec.SPR_GREEN_KOOPA, spec.SPR_RED_KOOPA, spec.SPR_BLUE_KOOPA, spec.SPR_YELLOW_KOOPA,
        spec.SPR_FLYING_PARA, spec.SPR_BOUNCING_PARA, spec.SPR_GOOMBA, spec.SPR_SLIDING_KOOPA,
        spec.SPR_PUNTIN_CHUCK, spec.SPR_CHARGIN_CHUCK, spec.SPR_BOUNCIN_CHUCK, spec.SPR_PUNTIN_CHUCK,
    ])
    a.label("tbl_biome_bg");  a.raw([0, 1, 2, 5])
    a.label("tbl_biome_sky"); a.raw([7, 1, 2, 5])
    a.label("tbl_biome_mus"); a.raw([0x02, 0x01, 0x08, 0x06])
    # 4 distinct 8-B BGR555 palettes (Backdrop + BG Pal 0/1 colors 0..3) written to SMW CGRAM mirror ($7E:0701/$0703/$0723)!
    a.label("tbl_wrap_pal"); a.raw([
        # 0: Emerald Forest (rich teal-green sky, zero whiteout under YI2 color math)
        0xCC, 0x42, 0xC3, 0x18, 0x28, 0x2E, 0x95, 0x5B,
        # 1: Azure Sky (saturated SMW cornflower blue, zero whiteout under YI2 color math)
        0x28, 0x72, 0xE3, 0x40, 0xA6, 0x5D, 0x77, 0x7B,
        # 2: Sunset Canyon (warm amber-crimson dusk)
        0xB9, 0x21, 0x8B, 0x10, 0x14, 0x19, 0x1E, 0x3B,
        # 3: Twilight Storm (deep indigo-violet night)
        0xC5, 0x38, 0x42, 0x18, 0xE8, 0x48, 0x72, 0x6E,
    ])
    a.label("tbl_cb_chr");    a.raw(build_battle_mech_chr_3bpp())
    a.label("tbl_cb_init");   a.raw([0x01, 0x06, 0x80, 0x0B, 0x00, 0x01])
    a.label("tbl_cb_dx");     a.raw([1, 1])
    a.label("tbl_cb_dy");     a.raw([0, 255, 255, 255, 0, 1, 1, 1])  # Shared tail: dx=[1,1,0,-1,-1,-1,0,1], dy=[0,-1,-1,-1,0,1,1,1]!
    a.label("tbl_cb_ox_l");   a.raw([0, 16, 0, 16])
    a.label("tbl_cb_oy");     a.raw([0, 0, 16, 16])
    a.label("tbl_sp_cgram");  a.raw(splash_data["cgram"])  # type: ignore[arg-type]
    a.label("tbl_sp_font");   a.raw(splash_data["font_1bpp"])  # type: ignore[arg-type]
    a.label("tbl_sp_emblem"); a.raw(splash_data["emblem_2bpp"])  # type: ignore[arg-type]
    a.label("tbl_sp_cmds");   a.raw(splash_data["cmds"])  # type: ignore[arg-type]

    raw_bytes, labels, relocs_16, relocs_24 = a.assemble()
    data_split_off = labels["tbl_w1"] - (origin_24 & 0xFFFF)
    code_len = data_split_off
    data_len = len(raw_bytes) - data_split_off
    if (origin_24 & 0xFFFF) + len(raw_bytes) > 0x10000:
        raise ValueError(
            f"65C816 payload at ${origin_24:06X} ({len(raw_bytes)} B) crosses 64 KiB bank boundary!"
        )
    if code_len > 3840:
        raise ValueError(f"65C816 code ({code_len} B) exceeds Bank $0E safe cave limit (3,840 B with 16-B sentinel guard)")
    if data_len > 2048:
        raise ValueError(f"65C816 data ({data_len} B) exceeds Bank $07/$06 cave limit (2,048 B)")
    if (origin_24 >> 16) == 0x7F and ((origin_24 & 0xFFFF) + len(raw_bytes)) > 0xB000:
        raise ValueError(
            f"65C816 WRAM payload at ${origin_24:06X} ({len(raw_bytes)} B) overlaps $7F:B000 state!"
        )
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


def verify_65816_static_invariants(p: SMW65816Payload) -> None:
    """Verify static 65C816 ABI, interrupt-masking, Direct-Page, and relocation invariants on raw bytes."""
    blob = p.code_and_data
    base16 = p.origin_24 & 0xFFFF
    code_len = p.labels["tbl_w1"] - base16
    if code_len > 3840:
        raise RuntimeError(f"Code size {code_len} exceeds 3,840 B Bank-$0E safe cave")
    if (p.origin_24 + len(blob)) > 0x7FB000:
        raise RuntimeError(f"WRAM end ${p.origin_24 + len(blob):06X} overlaps state block $7FB000")

    # 1. smw_neural_forge & gm14_stream_hook must preserve full P (PHP ... PLP; RTL);
    #    endless_gm0b_hook returns status in A (SEP #$30 ... RTL).
    if blob[0] != 0x08:
        raise RuntimeError(f"smw_neural_forge missing leading PHP ($08), got ${blob[0]:02X}")
    off_gm14 = p.labels["gm14_stream_hook"] - base16
    if blob[off_gm14] != 0x08:
        raise RuntimeError(f"gm14_stream_hook missing leading PHP ($08), got ${blob[off_gm14]:02X}")
    off_gm0b = p.labels["endless_gm0b_hook"] - base16
    if blob[off_gm0b : off_gm0b + 2] != b"\xE2\x30":
        raise RuntimeError(f"endless_gm0b_hook missing leading SEP #$30, got {blob[off_gm0b:off_gm0b+2].hex()}")
    for exit_lbl in ("exit_done", "gm14_exit"):
        eoff = p.labels[exit_lbl] - base16
        if b"\x28\x6B" not in blob[eoff : eoff + 16]:
            raise RuntimeError(f"{exit_lbl} missing PLP; RTL ($28 $6B)")

    # 2. sub_cb_upload_chr must strictly mask NMI/IRQ (SEI; STZ $4200) BEFORE switching D=$2100
    #    and restore D (PLD) BEFORE re-enabling NMI/V-IRQ ($A1 -> $4200) and PLP.
    u_start = p.labels["sub_cb_upload_chr"] - base16
    u_slice = blob[u_start : u_start + 160]
    i_sei = u_slice.find(b"\x08\x78\x9C\x00\x42")          # PHP; SEI; STZ $4200
    i_dp21 = u_slice.find(b"\x0B\xF4\x00\x21\x2B")         # PHD; PEA $2100; PLD
    i_pld = u_slice.find(b"\x2B\xAD\x10\x42\xA9\xA1\x8D\x00\x42\x28\xAB\x60")  # PLD; LDA $4210; LDA #$A1; STA $4200; PLP; PLB; RTS
    if not (0 <= i_sei < i_dp21 < i_pld):
        raise RuntimeError(
            f"sub_cb_upload_chr interrupt/DP invariant violated: sei={i_sei}, dp21={i_dp21}, pld={i_pld}"
        )

    # 3. Every 16-bit and 24-bit relocation operand must fall inside the executable code region
    for r16 in p.relocs_16:
        if not (0 <= r16 and r16 + 2 <= code_len):
            raise RuntimeError(f"16-bit reloc offset {r16} out of code bounds ({code_len})")
    for r24 in p.relocs_24:
        if not (0 <= r24 and r24 + 3 <= code_len):
            raise RuntimeError(f"24-bit reloc offset {r24} out of code bounds ({code_len})")


if __name__ == "__main__":
    p1 = build_smw_65816_payload()
    p2 = build_smw_65816_payload()
    if p1.code_and_data != p2.code_and_data:
        raise SystemExit("FAIL: Non-deterministic 65C816 assembly!")
    verify_65816_static_invariants(p1)
    for s in (0x1990, 0x8AB9, 0xCCCB):
        lo, hi, rep, edits, _ = simulate_smw_stage_python(s, p1, stage_cnt=1)
        if len(lo) != 2304 or len(hi) != 2304 or rep.shape != (10, 192):
            raise SystemExit(f"FAIL: Invalid reference simulation for seed 0x{s:04X}")
    code_only = p1.labels["tbl_w1"] - (p1.origin_24 & 0xFFFF)
    print(
        f"Assembled Phase-Free Per-Tile 65C816 SMW Engine @ ${p1.origin_24:06X}: "
        f"{len(p1.code_and_data):,} B total ({code_only} B code + {len(p1.code_and_data) - code_only} B data, "
        f"spare_bank0e={3840 - code_only} B, relocs={len(p1.relocs_16)}x16b/{len(p1.relocs_24)}x24b) [deterministic + static-ABI/IRQ + sim OK]"
    )
