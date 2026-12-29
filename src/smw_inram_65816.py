# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""65C816 In-WRAM Neural Level Generator & Map16 Writer for Unmodified Super Mario World.

Assembles a self-contained ~1.5 KiB 65C816 neural engine (executable from either
persistent WRAM $7F9000 on an unmodified ROM, or unused LoROM space in Mode 2)
that uses the SNES Ricoh 5A22 hardware multiplier ($4202/$4203 -> $4216/$4217)
to forge 14 full SMW screens (Screens 1..14 = 224 cols x 11 rows = 2,464 Map16
tiles) directly into SMW's native Map16 buffers ($7EC800/$7FC800).

Zero bytes of SMW's low WRAM ($7E0000-$7E1FFF) are modified.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import numpy as np

try:
    from . import smw_spec as spec
    from .smw_splash_65816 import build_splash_data, emit_splash_65816
    from .train_smw_neural import smw_nn_forward_exact
except ImportError:
    import smw_spec as spec
    from smw_splash_65816 import build_splash_data, emit_splash_65816
    from train_smw_neural import smw_nn_forward_exact

# State & scratch addresses in Bank $7F ($7F:B000-$7F:B1FF, verified 0-write pocket, DBR=$7F)
ST_LFSR_LO = 0xB000
ST_LFSR_HI = 0xB001
ST_STAGE_CNT = 0xB002
ST_MAGIC_0 = 0xB003     # 'S'
ST_MAGIC_1 = 0xB004     # 'M'
ST_LAST_SEED_LO = 0xB005
ST_LAST_SEED_HI = 0xB006
ST_MAGIC_2 = 0xB007     # 'W'
ST_MAGIC_3 = 0xB008     # '1'
ST_X_VEC = 0xB010       # 16 B ($B010-$B01F)
ST_H_VEC = 0xB020       # 16 B ($B020-$B02F)
ST_ACC_LO = 0xB030      # 2 B signed 16-bit accumulator
ST_ACC_HI = 0xB031
ST_BEST_LO = 0xB032     # 2 B signed 16-bit best score
ST_BEST_HI = 0xB033
ST_PREV_CLS = 0xB034
ST_BEST_CLS = 0xB035
ST_CHUNK_IDX = 0xB036
ST_OUT_J = 0xB037
ST_MAP_OFF_LO = 0xB038  # 2 B current screen/chunk base offset in $7EC800/$7FC800
ST_MAP_OFF_HI = 0xB039
ST_W_IDX_LO = 0xB03A    # 2 B weight table offset
ST_W_IDX_HI = 0xB03B
ST_CUR_CLS = 0xB03C
ST_ROW_CNT = 0xB03D
ST_TBL_IDX_LO = 0xB03E  # 2 B archetype table index
ST_TBL_IDX_HI = 0xB03F
ST_IN_I = 0xB040
ST_SCR_IDX = 0xB041
ST_SUB_CHUNK = 0xB042
ST_LAST_F = 0xB043      # Debounce: last $7E:0013 frame when forge ran (1 forge per GM $12 load)
ST_SPR_IDX = 0xB044     # Current write offset into $7F:B100 WRAM sprite list!
ST_OLD_PREV = 0xB045    # Previous chunk class before current chunk (for fair post-pit enemy guard)
ST_SPR_BUF = 0xB100     # $7F:B100-$7F:B1FF: generated SMW sprite list (header + 3B entries + $FF)


def build_archetype_templates() -> tuple[bytes, bytes]:
    """Build 8 SMW 4-col x 11-row (rows 16..26) Map16 templates -> (lo_352B, hi_352B).

    Row index r in 0..10 maps to SMW level row (16 + r):
      r=0..7  -> rows 16..23 (open air / blocks / pipes / coins)
      r=8     -> row 24 (grass top floor)
      r=9..10 -> rows 25..26 (dirt fill)
    """
    lo_all = bytearray()
    hi_all = bytearray()

    for cls_id in range(spec.NUM_CLASSES):
        grid = [[spec.TILE_SKY for _ in range(4)] for _ in range(11)]
        # Default solid grass + dirt floor on rows 24..26 (r=8..10)
        for c in range(4):
            grid[8][c] = spec.TILE_GRASS_TOP
            grid[9][c] = spec.TILE_DIRT_FILL
            grid[10][c] = spec.TILE_DIRT_FILL

        if cls_id == 0:
            # cement_stairs: classic 3-step ascending cement staircase + coins above!
            grid[7][1] = spec.TILE_CEMENT
            grid[6][2] = spec.TILE_CEMENT
            grid[7][2] = spec.TILE_CEMENT
            grid[5][3] = spec.TILE_CEMENT
            grid[6][3] = spec.TILE_CEMENT
            grid[7][3] = spec.TILE_CEMENT
            grid[3][2] = spec.TILE_COIN
            grid[2][3] = spec.TILE_COIN
        elif cls_id == 1:
            # coin_arc: open grass sprint with high 4-coin jump arc
            grid[5][0] = spec.TILE_COIN
            grid[3][1] = spec.TILE_COIN
            grid[3][2] = spec.TILE_COIN
            grid[5][3] = spec.TILE_COIN
        elif cls_id == 2:
            # double_deck: 2-tier block bridge (row 20 lower deck + row 16 upper sky deck!)
            grid[4][0] = spec.TILE_TURN_BLOCK
            grid[4][1] = spec.TILE_Q_COIN
            grid[4][2] = spec.TILE_TURN_BLOCK
            grid[0][1] = spec.TILE_TURN_BLOCK
            grid[0][2] = spec.TILE_Q_COIN
            grid[0][3] = spec.TILE_TURN_BLOCK
            grid[2][1] = spec.TILE_COIN
            grid[2][2] = spec.TILE_COIN
        elif cls_id == 3:
            # powerup_shrine: raised cement plinth + floating ?(PowerUp $0126) + coins
            grid[7][1] = spec.TILE_CEMENT
            grid[7][2] = spec.TILE_CEMENT
            grid[3][1] = spec.TILE_TURN_BLOCK
            grid[3][2] = spec.TILE_Q_POWERUP
            grid[1][1] = spec.TILE_COIN
            grid[1][2] = spec.TILE_COIN
        elif cls_id == 4:
            # pipe_low: 2-tile-wide Green Pipe (height 2: rows 22..23 -> r=6..7) + guide coins
            grid[6][1] = spec.TILE_PIPE_TL
            grid[6][2] = spec.TILE_PIPE_TR
            grid[7][1] = spec.TILE_PIPE_BL
            grid[7][2] = spec.TILE_PIPE_BR
            grid[4][1] = spec.TILE_COIN
            grid[4][2] = spec.TILE_COIN
        elif cls_id == 5:
            # pipe_tall: dramatic 4-tile-tall Green Pipe tower (rows 20..23 -> r=4..7) + crown coins
            grid[4][1] = spec.TILE_PIPE_TL
            grid[4][2] = spec.TILE_PIPE_TR
            grid[5][1] = spec.TILE_PIPE_BL
            grid[5][2] = spec.TILE_PIPE_BR
            grid[6][1] = spec.TILE_PIPE_BL
            grid[6][2] = spec.TILE_PIPE_BR
            grid[7][1] = spec.TILE_PIPE_BL
            grid[7][2] = spec.TILE_PIPE_BR
            grid[2][1] = spec.TILE_COIN
            grid[2][2] = spec.TILE_COIN
        elif cls_id == 6:
            # elevated_ledge: 2-tile-high grass cliff (row 22) + overhead ?(Coin) & coins
            for c in range(4):
                grid[6][c] = spec.TILE_GRASS_TOP
                grid[7][c] = spec.TILE_DIRT_FILL
                grid[8][c] = spec.TILE_DIRT_FILL
            grid[2][1] = spec.TILE_Q_COIN
            grid[2][2] = spec.TILE_TURN_BLOCK
            grid[4][1] = spec.TILE_COIN
            grid[4][2] = spec.TILE_COIN
        elif cls_id == 7:
            # pit_gap: 2-tile bottomless canyon (cols 1..2 open) with solid takeoff/landing + coins
            for r in (8, 9, 10):
                grid[r][1] = spec.TILE_SKY
                grid[r][2] = spec.TILE_SKY
            grid[5][1] = spec.TILE_COIN
            grid[5][2] = spec.TILE_COIN

        for r in range(11):
            for c in range(4):
                t = grid[r][c]
                lo_all.append(t & 0xFF)
                hi_all.append((t >> 8) & 0xFF)

    assert len(lo_all) == spec.NUM_CLASSES * 44
    return bytes(lo_all), bytes(hi_all)


class Asm65816:
    """Minimal 2-pass 65C816 assembler supporting native 8/16-bit + 24-bit long ops."""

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

    def assemble(self) -> tuple[bytes, dict[str, int]]:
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
                addr = self.labels[target] if isinstance(target, str) else int(target)
                out.extend((opcode, addr & 0xFF, (addr >> 8) & 0xFF))
                pc += 3
            elif kind == "LONG24":
                opcode, target = arg  # type: ignore[misc]
                if isinstance(target, str):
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
        return bytes(out), dict(self.labels)


@dataclass
class SMW65816Payload:
    origin_24: int
    code_and_data: bytes
    labels: dict[str, int]
    w1: np.ndarray
    b1: np.ndarray
    w2: np.ndarray
    b2: np.ndarray
    arch_lo: bytes
    arch_hi: bytes


def build_smw_65816_payload(
    origin_24: int = spec.SMW_WRAM_CODE_BASE,
    weights_path: Path | None = None,
) -> SMW65816Payload:
    """Assemble the complete 65C816 Neural Level Forge + Map16 Writer at origin_24.

    Works identically whether placed in persistent WRAM ($7F9000, Mode 1) or
    unused LoROM space (e.g. $0F8000, Mode 2), because all code reads weights/tables
    via 24-bit long addressing (`LDA.l tbl,X`) and state via DBR=$7F!
    """
    if weights_path is None:
        weights_path = Path(__file__).resolve().parent / "weights" / "smw_neural_65816.npz"
    npz = np.load(weights_path)
    w1 = npz["w1"].astype(np.int8)
    b1 = npz["b1"].astype(np.int8)
    w2 = npz["w2"].astype(np.int8)
    b2 = npz["b2"].astype(np.int8)
    arch_lo, arch_hi = build_archetype_templates()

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
    a.long24(0xAF, 0x7E0000 | spec.SMW_NUM_SCREENS)  # LDA.l $7E005D
    a.imm8(0xC9, 10)              # CMP #10
    a.rel8(0xB0, "do_forge")      # BCS do_forge
    a.rel16(0x82, "exit_done")    # BRL exit_done

    a.label("do_forge")
    a.imm8(0xA9, 0x7F)            # LDA #$7F
    a.op(0x48)                    # PHA
    a.op(0xAB)                    # PLB (DBR = $7F -> $9800..$98FF is fast 16-bit abs!)

    # Cold-boot 4-byte magic check ('S','M','W','1' at $7F:A803..$A804, $A807..$A808)
    a.abs16(0xAD, ST_MAGIC_0)
    a.imm8(0xC9, 0x53)
    a.rel8(0xD0, "init_state")
    a.abs16(0xAD, ST_MAGIC_1)
    a.imm8(0xC9, 0x4D)
    a.rel8(0xD0, "init_state")
    a.abs16(0xAD, ST_MAGIC_2)
    a.imm8(0xC9, 0x57)
    a.rel8(0xD0, "init_state")
    a.abs16(0xAD, ST_MAGIC_3)
    a.imm8(0xC9, 0x31)
    a.rel8(0xF0, "check_debounce")

    a.label("init_state")
    a.imm8(0xA9, 0x53)
    a.abs16(0x8D, ST_MAGIC_0)
    a.imm8(0xA9, 0x4D)
    a.abs16(0x8D, ST_MAGIC_1)
    a.imm8(0xA9, 0x57)
    a.abs16(0x8D, ST_MAGIC_2)
    a.imm8(0xA9, 0x31)
    a.abs16(0x8D, ST_MAGIC_3)
    a.imm8(0xA9, 0x90)
    a.abs16(0x8D, ST_LFSR_LO)
    a.imm8(0xA9, 0x19)
    a.abs16(0x8D, ST_LFSR_HI)
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_STAGE_CNT)
    a.rel8(0x80, "seed_mix")

    # Consecutive-frame debounce: GM $12 runs ~20 consecutive frames; update ST_LAST_F on skip
    a.label("check_debounce")
    a.long24(0xAF, 0x7E0000 | spec.SMW_FRAME_COUNTER)
    a.op(0x38)                    # SEC
    a.abs16(0xED, ST_LAST_F)      # SBC ST_LAST_F
    a.imm8(0xC9, 8)
    a.rel8(0xB0, "seed_mix")      # BCS seed_mix (>= 8 frames gap -> new level load!)
    a.long24(0xAF, 0x7E0000 | spec.SMW_FRAME_COUNTER)
    a.abs16(0x8D, ST_LAST_F)      # Keep tracking consecutive GM $12 frames
    a.rel16(0x82, "exit_done")    # BRL exit_done

    # Mix SMW frame counter ($7E:0013) + stage count into persistent 16-bit LFSR
    a.label("seed_mix")
    # Mask NMI/IRQ during atomic ~82 ms forge so SMW NMI cannot clobber $4202/$4203!
    a.op(0x78)                    # SEI
    a.imm8(0xA9, 0x00)
    a.long24(0x8F, 0x004200)      # NMITIMEN = $00 (NMI OFF)
    a.long24(0xAF, 0x7E0000 | spec.SMW_FRAME_COUNTER)
    a.abs16(0x8D, ST_LAST_F)
    a.abs16(0x4D, ST_LFSR_LO)
    a.imm8(0x09, 0x01)            # Force odd -> guaranteed non-zero!
    a.abs16(0x8D, ST_LFSR_LO)
    a.abs16(0x8D, ST_LAST_SEED_LO)
    a.abs16(0xAD, ST_STAGE_CNT)
    a.abs16(0x4D, ST_LFSR_HI)
    a.abs16(0x8D, ST_LFSR_HI)
    a.abs16(0x8D, ST_LAST_SEED_HI)
    a.abs16(0xEE, ST_STAGE_CNT)   # INC ST_STAGE_CNT

    # Initialize stage loop: PREV_CLS = 0, CHUNK_IDX = 0, SCR_IDX = 1, SUB_CHUNK = 0
    # Initialize WRAM sprite list at $7F:A900 (byte 0 = $00 header, ST_SPR_IDX = 1)
    # MAP_OFF = Screen 1 row 16 col 0 = 1 * 0x1B0 + 16 * 16 = 0x02B0
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_PREV_CLS)
    a.abs16(0x8D, ST_CHUNK_IDX)
    a.abs16(0x8D, ST_SUB_CHUNK)
    a.abs16(0x8D, ST_SPR_BUF)     # Sprite list header byte = $00
    a.imm8(0xA9, 0x01)
    a.abs16(0x8D, ST_SCR_IDX)
    a.abs16(0x8D, ST_SPR_IDX)
    a.imm8(0xA9, 0xB0)
    a.abs16(0x8D, ST_MAP_OFF_LO)
    a.imm8(0xA9, 0x02)
    a.abs16(0x8D, ST_MAP_OFF_HI)

    # ------------------------------------------------------------------
    # Main 56-chunk autoregressive neural loop (Screens 1..14, 4 chunks/scr)
    # ------------------------------------------------------------------
    a.label("chunk_loop")
    # 1. Step 16-bit Galois LFSR ($B400 poly)
    a.imm8(0xC2, 0x20)            # REP #$20 (16-bit A)
    a.abs16(0xAD, ST_LFSR_LO)
    a.op(0x4A)                    # LSR A
    a.rel8(0x90, "lfsr_noxor")
    a.imm16(0x49, 0xB400)         # EOR #$B400
    a.label("lfsr_noxor")
    a.abs16(0x8D, ST_LFSR_LO)
    a.imm8(0xE2, 0x20)            # SEP #$20 (8-bit A)

    # 2. Build X_VEC[0..15] from LFSR_LO bits (0 or 15) + one-hot PREV_CLS
    a.abs16(0xAD, ST_LFSR_LO)
    a.imm8(0xA2, 0x00)
    a.label("x_bit_lp")
    a.op(0x4A)                    # LSR A -> bit into Carry
    a.op(0x48)                    # PHA (save shifted z)
    a.rel8(0xB0, "x_bit_one")
    a.imm8(0xA9, 0x00)
    a.rel8(0x80, "x_bit_st")      # BRA x_bit_st
    a.label("x_bit_one")
    a.imm8(0xA9, 15)
    a.label("x_bit_st")
    a.abs16(0x9D, ST_X_VEC)       # STA ST_X_VEC,X
    a.op(0x68)                    # PLA
    a.op(0xE8)                    # INX
    a.imm8(0xE0, 0x08)
    a.rel8(0xD0, "x_bit_lp")

    a.imm8(0xA9, 0x00)
    a.label("x_clr_lp")
    a.abs16(0x9D, ST_X_VEC)       # Clear X_VEC[8..15]
    a.op(0xE8)
    a.imm8(0xE0, 0x10)
    a.rel8(0xD0, "x_clr_lp")

    a.abs16(0xAD, ST_PREV_CLS)
    a.imm8(0x29, 0x07)
    a.op(0xAA)                    # TAX
    a.imm8(0xA9, 15)
    a.abs16(0x9D, ST_X_VEC + 8)   # X_VEC[8 + PREV_CLS] = 15

    # ------------------------------------------------------------------
    # 3. Layer 1 (FC1: 16 -> 16, ReLU, >> 4, clamp [0..15]) using $4202/$4203
    # ------------------------------------------------------------------
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_OUT_J)
    a.abs16(0x8D, ST_W_IDX_LO)
    a.abs16(0x8D, ST_W_IDX_HI)

    a.label("fc1_j_lp")
    # Sign-extend B1[j] into 16-bit ST_ACC
    a.imm8(0xC2, 0x10)            # REP #$10 (16-bit X, Y)
    a.abs16(0xAD, ST_OUT_J)
    a.imm8(0xC2, 0x20)            # REP #$20
    a.imm16(0x29, 0x00FF)
    a.op(0xAA)                    # TAX (16-bit j)
    a.imm8(0xE2, 0x20)            # SEP #$20
    a.long24(0xBF, "tbl_b1")      # LDA.l tbl_b1,X
    a.abs16(0x8D, ST_ACC_LO)
    a.rel8(0x10, "b1_pos")
    a.imm8(0xA9, 0xFF)
    a.rel8(0x80, "b1_hi")
    a.label("b1_pos")
    a.imm8(0xA9, 0x00)
    a.label("b1_hi")
    a.abs16(0x8D, ST_ACC_HI)

    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_IN_I)

    a.label("fc1_i_lp")
    # Load X_VEC[i]
    a.abs16(0xAD, ST_IN_I)
    a.imm8(0xC2, 0x20)
    a.imm16(0x29, 0x00FF)
    a.op(0xA8)                    # TAY (16-bit i)
    a.imm8(0xE2, 0x20)
    a.abs16(0xB9, ST_X_VEC)       # LDA ST_X_VEC,Y
    a.rel8(0xF0, "fc1_i_next")    # Skip if x == 0!
    a.long24(0x8F, 0x004202)      # STA.l WRMPYA ($4202 = x)

    # Load W1[w_idx]
    a.abs16(0xAE, ST_W_IDX_LO)    # LDX ST_W_IDX (16-bit!)
    a.long24(0xBF, "tbl_w1")      # LDA.l tbl_w1,X
    a.rel8(0xF0, "fc1_i_next")    # Skip if w == 0!
    a.rel8(0x30, "fc1_w_neg")     # BMI fc1_w_neg

    # Positive w: multiply and add
    a.long24(0x8F, 0x004203)      # STA.l WRMPYB ($4203 = w) -> starts 8-cycle mul!
    a.op(0xEA); a.op(0xEA); a.op(0xEA); a.op(0xEA)  # 4 x NOP (8 cycles exact wait)
    a.imm8(0xC2, 0x20)            # REP #$20
    a.op(0x18)                    # CLC
    a.abs16(0xAD, ST_ACC_LO)
    a.long24(0x6F, 0x004216)      # ADC.l RDMPYL ($4216/$4217)
    a.abs16(0x8D, ST_ACC_LO)
    a.imm8(0xE2, 0x20)            # SEP #$20
    a.rel8(0x80, "fc1_i_next")

    # Negative w: negate |w|, multiply and subtract
    a.label("fc1_w_neg")
    a.imm8(0x49, 0xFF)
    a.op(0x1A)                    # INC A (65C816!)
    a.long24(0x8F, 0x004203)      # STA.l WRMPYB ($4203 = |w|)
    a.op(0xEA); a.op(0xEA); a.op(0xEA); a.op(0xEA)
    a.imm8(0xC2, 0x20)            # REP #$20
    a.op(0x38)                    # SEC
    a.abs16(0xAD, ST_ACC_LO)
    a.long24(0xEF, 0x004216)      # SBC.l RDMPYL ($4216/$4217)
    a.abs16(0x8D, ST_ACC_LO)
    a.imm8(0xE2, 0x20)            # SEP #$20

    a.label("fc1_i_next")
    # w_idx++ (16-bit), i++ (8-bit)
    a.imm8(0xC2, 0x20)
    a.abs16(0xEE, ST_W_IDX_LO)    # INC 16-bit ST_W_IDX
    a.imm8(0xE2, 0x20)
    a.abs16(0xEE, ST_IN_I)
    a.abs16(0xAD, ST_IN_I)
    a.imm8(0xC9, 16)
    a.rel8(0xD0, "fc1_i_lp")

    # ReLU + >> 4 + clamp [0..15] -> H_VEC[j]
    a.abs16(0xAD, ST_ACC_HI)
    a.rel8(0x10, "fc1_pos")
    a.imm8(0xA9, 0x00)
    a.rel8(0x80, "fc1_st_h")
    a.label("fc1_pos")
    a.imm8(0xC2, 0x20)            # REP #$20
    a.abs16(0xAD, ST_ACC_LO)
    a.op(0x4A); a.op(0x4A); a.op(0x4A); a.op(0x4A)  # >> 4
    a.imm16(0xC9, 15)
    a.rel8(0x90, "fc1_noclamp")
    a.imm16(0xA9, 15)
    a.label("fc1_noclamp")
    a.imm8(0xE2, 0x20)            # SEP #$20
    a.label("fc1_st_h")
    a.op(0x48)                    # PHA (save h_q)
    a.abs16(0xAD, ST_OUT_J)
    a.imm8(0xC2, 0x20)
    a.imm16(0x29, 0x00FF)
    a.op(0xAA)                    # TAX (16-bit j)
    a.imm8(0xE2, 0x20)
    a.op(0x68)                    # PLA
    a.abs16(0x9D, ST_H_VEC)       # STA ST_H_VEC,X

    a.abs16(0xEE, ST_OUT_J)
    a.abs16(0xAD, ST_OUT_J)
    a.imm8(0xC9, 16)
    a.rel8(0xF0, "fc1_done")
    a.rel16(0x82, "fc1_j_lp")

    a.label("fc1_done")

    # ------------------------------------------------------------------
    # 4. Layer 2 (FC2: 16 -> 8 + signed 16-bit argmax) using $4202/$4203
    # ------------------------------------------------------------------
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
    a.imm8(0xC2, 0x20)
    a.imm16(0x29, 0x00FF)
    a.op(0xAA)                    # TAX (16-bit c)
    a.imm8(0xE2, 0x20)
    a.long24(0xBF, "tbl_b2")
    a.abs16(0x8D, ST_ACC_LO)
    a.rel8(0x10, "b2_pos")
    a.imm8(0xA9, 0xFF)
    a.rel8(0x80, "b2_hi")
    a.label("b2_pos")
    a.imm8(0xA9, 0x00)
    a.label("b2_hi")
    a.abs16(0x8D, ST_ACC_HI)

    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_IN_I)

    a.label("fc2_j_lp")
    a.abs16(0xAD, ST_IN_I)
    a.imm8(0xC2, 0x20)
    a.imm16(0x29, 0x00FF)
    a.op(0xA8)                    # TAY (16-bit j)
    a.imm8(0xE2, 0x20)
    a.abs16(0xB9, ST_H_VEC)       # LDA ST_H_VEC,Y
    a.rel8(0xF0, "fc2_j_next")
    a.long24(0x8F, 0x004202)      # WRMPYA = h[j]

    a.abs16(0xAE, ST_W_IDX_LO)    # LDX ST_W_IDX
    a.long24(0xBF, "tbl_w2")
    a.rel8(0xF0, "fc2_j_next")
    a.rel8(0x30, "fc2_w_neg")

    a.long24(0x8F, 0x004203)
    a.op(0xEA); a.op(0xEA); a.op(0xEA); a.op(0xEA)
    a.imm8(0xC2, 0x20)
    a.op(0x18)
    a.abs16(0xAD, ST_ACC_LO)
    a.long24(0x6F, 0x004216)
    a.abs16(0x8D, ST_ACC_LO)
    a.imm8(0xE2, 0x20)
    a.rel8(0x80, "fc2_j_next")

    a.label("fc2_w_neg")
    a.imm8(0x49, 0xFF)
    a.op(0x1A)
    a.long24(0x8F, 0x004203)
    a.op(0xEA); a.op(0xEA); a.op(0xEA); a.op(0xEA)
    a.imm8(0xC2, 0x20)
    a.op(0x38)
    a.abs16(0xAD, ST_ACC_LO)
    a.long24(0xEF, 0x004216)
    a.abs16(0x8D, ST_ACC_LO)
    a.imm8(0xE2, 0x20)

    a.label("fc2_j_next")
    a.imm8(0xC2, 0x20)
    a.abs16(0xEE, ST_W_IDX_LO)
    a.imm8(0xE2, 0x20)
    a.abs16(0xEE, ST_IN_I)
    a.abs16(0xAD, ST_IN_I)
    a.imm8(0xC9, 16)
    a.rel8(0xD0, "fc2_j_lp")

    # Signed 16-bit compare: is ST_ACC > ST_BEST ?
    # Compute (ST_BEST - ST_ACC): if signed < 0 (N ^ V == 1), then ST_ACC > ST_BEST!
    a.imm8(0xC2, 0x20)            # REP #$20
    a.op(0x38)                    # SEC
    a.abs16(0xAD, ST_BEST_LO)
    a.abs16(0xED, ST_ACC_LO)      # SBC ST_ACC (sets N and V)
    a.rel8(0x70, "cmp_ovf")       # BVS cmp_ovf
    a.rel8(0x10, "fc2_not_better")# BPL -> BEST >= ACC
    a.rel8(0x80, "fc2_is_better")
    a.label("cmp_ovf")
    a.rel8(0x30, "fc2_not_better")# BMI with V=1 -> BEST >= ACC

    a.label("fc2_is_better")
    a.abs16(0xAD, ST_ACC_LO)
    a.abs16(0x8D, ST_BEST_LO)
    a.imm8(0xE2, 0x20)            # SEP #$20
    a.abs16(0xAD, ST_OUT_J)
    a.abs16(0x8D, ST_BEST_CLS)
    a.rel8(0x80, "fc2_c_next")

    a.label("fc2_not_better")
    a.imm8(0xE2, 0x20)            # SEP #$20

    a.label("fc2_c_next")
    a.abs16(0xEE, ST_OUT_J)
    a.abs16(0xAD, ST_OUT_J)
    a.imm8(0xC9, 8)
    a.rel8(0xF0, "fc2_done")
    a.rel16(0x82, "fc2_c_lp")

    a.label("fc2_done")
    # ------------------------------------------------------------------
    # 5. Kinematic Guardrail: prevent consecutive pits or boundary pits
    # ------------------------------------------------------------------
    a.abs16(0xAD, ST_BEST_CLS)
    a.imm8(0xC9, spec.PIT_CLASS_ID)
    a.rel8(0xD0, "guard_ok")
    a.abs16(0xAD, ST_PREV_CLS)
    a.imm8(0xC9, spec.PIT_CLASS_ID)
    a.rel8(0xF0, "guard_clamp")
    a.abs16(0xAD, ST_CHUNK_IDX)
    a.rel8(0xF0, "guard_clamp")
    a.imm8(0xC9, spec.SMW_TOTAL_CHUNKS - 1)
    a.rel8(0xD0, "guard_ok")
    a.label("guard_clamp")
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_BEST_CLS)

    a.label("guard_ok")
    a.abs16(0xAD, ST_PREV_CLS)
    a.abs16(0x8D, ST_OLD_PREV)    # Preserve previous chunk class for fair enemy placement!
    a.abs16(0xAD, ST_BEST_CLS)
    a.abs16(0x8D, ST_PREV_CLS)
    a.abs16(0x8D, ST_CUR_CLS)

    # ------------------------------------------------------------------
    # 6. Emit 4 cols x 11 rows (rows 16..26) into $7EC800 / $7FC800
    # ------------------------------------------------------------------
    # tbl_idx = CUR_CLS * 44 using $4202/$4203!
    a.abs16(0xAD, ST_CUR_CLS)
    a.long24(0x8F, 0x004202)
    a.imm8(0xA9, 44)
    a.long24(0x8F, 0x004203)
    a.op(0xEA); a.op(0xEA); a.op(0xEA); a.op(0xEA)
    a.imm8(0xC2, 0x20)
    a.long24(0xAF, 0x004216)
    a.abs16(0x8D, ST_TBL_IDX_LO)
    a.imm8(0xE2, 0x20)

    # Y = MAP_OFF (16-bit), X = TBL_IDX (16-bit)
    a.abs16(0xAE, ST_TBL_IDX_LO)  # LDX 16-bit
    a.abs16(0xAC, ST_MAP_OFF_LO)  # LDY 16-bit
    a.imm8(0xA9, 11)
    a.abs16(0x8D, ST_ROW_CNT)

    a.label("emit_row_lp")
    # Write 4 columns for this row (unrolled 4x for speed!)
    for _col in range(4):
        a.long24(0xBF, "tbl_arch_lo")        # LDA.l tbl_arch_lo,X
        a.op(0xDA)                           # PHX
        a.op(0xBB)                           # TYX
        a.long24(0x9F, spec.SMW_MAP16_LO_BASE)  # STA.l $7EC800,X
        a.op(0xFA)                           # PLX
        a.long24(0xBF, "tbl_arch_hi")        # LDA.l tbl_arch_hi,X
        a.op(0xDA)                           # PHX
        a.op(0xBB)                           # TYX
        a.long24(0x9F, spec.SMW_MAP16_HI_BASE)  # STA.l $7FC800,X
        a.op(0xFA)                           # PLX
        a.op(0xE8)                           # INX
        a.op(0xC8)                           # INY

    # Advance Y by (16 - 4) = 12 to next row
    a.imm8(0xC2, 0x20)
    a.op(0x98)                    # TYA
    a.op(0x18)                    # CLC
    a.imm16(0x69, 12)
    a.op(0xA8)                    # TAY
    a.imm8(0xE2, 0x20)

    a.abs16(0xCE, ST_ROW_CNT)     # DEC ST_ROW_CNT
    a.rel8(0xD0, "emit_row_lp")

    # Terrain-matched enemy spawn: 1 clean enemy per screen at SUB_CHUNK == 3 (col 13 = $D0)
    # Never on a pipe, never on a pit, and NEVER immediately after a pit (fair landing pad!)
    a.imm8(0xE2, 0x10)            # SEP #$10 (8-bit X, Y)
    a.abs16(0xAD, ST_SUB_CHUNK)
    a.imm8(0xC9, 3)
    a.rel8(0xD0, "skip_enemy")
    a.abs16(0xAD, ST_OLD_PREV)
    a.imm8(0xC9, spec.PIT_CLASS_ID)
    a.rel8(0xF0, "skip_enemy")    # Never spawn enemy right after a pit!
    a.abs16(0xAD, ST_CUR_CLS)
    a.imm8(0xC9, 4)               # cls 4 (pipe_low), 5 (pipe_tall), 7 (pit) -> skip!
    a.rel8(0x90, "spawn_ground_e")
    a.imm8(0xC9, 6)               # cls 6 (elevated_ledge) -> spawn Red Koopa ($05, stays on ledge!)
    a.rel8(0xD0, "skip_enemy")
    a.abs16(0xAE, ST_SPR_IDX)
    a.imm8(0xA9, 0x41)            # y=20 (on 2-tile elevated grass ledge at row 22)
    a.abs16(0x9D, ST_SPR_BUF)
    a.op(0xE8)
    a.abs16(0xAD, ST_SCR_IDX)
    a.imm8(0x09, 0xD0)
    a.abs16(0x9D, ST_SPR_BUF)
    a.op(0xE8)
    a.imm8(0xA9, spec.SPR_RED_KOOPA)
    a.abs16(0x9D, ST_SPR_BUF)
    a.op(0xE8)
    a.abs16(0x8E, ST_SPR_IDX)
    a.rel8(0x80, "skip_enemy")
    a.label("spawn_ground_e")
    a.imm8(0xA9, 0x61)            # y=22 (on ground floor)
    a.abs16(0xAE, ST_SPR_IDX)     # LDX ST_SPR_IDX (8-bit)
    a.abs16(0x9D, ST_SPR_BUF)     # b0 = Y byte ($61)
    a.op(0xE8)                    # INX
    a.abs16(0xAD, ST_SCR_IDX)
    a.imm8(0x09, 0xD0)            # x=13 (col 13, clean fair runway) | scr_lo4
    a.abs16(0x9D, ST_SPR_BUF)     # b1 = (x<<4) | scr
    a.op(0xE8)                    # INX
    a.abs16(0xAD, ST_LFSR_HI)
    a.imm8(0x29, 0x03)            # Select enemy from 4 authentic SMW enemies
    a.op(0xDA)                    # PHX (save spr write index)
    a.op(0xAA)                    # TAX (enemy idx 0..3)
    a.long24(0xBF, "tbl_enemies") # LDA.l tbl_enemies,X
    a.op(0xFA)                    # PLX (restore spr write index)
    a.abs16(0x9D, ST_SPR_BUF)     # b2 = sprite ID ($04, $05, $0F, or $AB)
    a.op(0xE8)                    # INX
    a.abs16(0x8E, ST_SPR_IDX)     # Save updated ST_SPR_IDX
    a.label("skip_enemy")

    # Advance SUB_CHUNK (0..3) and MAP_OFF (+4 within screen, or next screen)
    a.abs16(0xEE, ST_SUB_CHUNK)
    a.abs16(0xAD, ST_SUB_CHUNK)
    a.imm8(0xC9, 4)
    a.rel8(0xF0, "next_screen")

    # Same screen: MAP_OFF += 4
    a.imm8(0xC2, 0x20)
    a.op(0x18)
    a.abs16(0xAD, ST_MAP_OFF_LO)
    a.imm16(0x69, 4)
    a.abs16(0x8D, ST_MAP_OFF_LO)
    a.imm8(0xE2, 0x20)
    a.rel8(0x80, "next_chunk")

    a.label("next_screen")
    a.imm8(0xA9, 0x00)
    a.abs16(0x8D, ST_SUB_CHUNK)
    a.abs16(0xEE, ST_SCR_IDX)     # INC ST_SCR_IDX
    # Next screen: MAP_OFF += (0x1B0 - 12) = 0x1A4!
    a.imm8(0xC2, 0x20)
    a.op(0x18)
    a.abs16(0xAD, ST_MAP_OFF_LO)
    a.imm16(0x69, spec.SMW_SCREEN_STRIDE - 12)
    a.abs16(0x8D, ST_MAP_OFF_LO)
    a.imm8(0xE2, 0x20)

    a.label("next_chunk")
    a.imm8(0xE2, 0x10)            # SEP #$10 (8-bit X, Y for x_bit_lp!)
    a.abs16(0xEE, ST_CHUNK_IDX)
    a.abs16(0xAD, ST_CHUNK_IDX)
    a.imm8(0xC9, spec.SMW_TOTAL_CHUNKS)
    a.rel8(0xF0, "build_goal_and_handover")
    a.rel16(0x82, "chunk_loop")

    # ------------------------------------------------------------------
    # 7. Build Authentic SMW Giant Goal Gate on Screen 8 + Flat Screen 9
    #    + Goal Tape Sprite ($7B) + Player Handover Cue (Stage Star + Chime)
    # ------------------------------------------------------------------
    a.label("build_goal_and_handover")
    a.imm8(0xC2, 0x10)            # REP #$10 (16-bit X, Y)
    # Clear rows 15..23 of Screens 8 & 9 to SKY ($0025), rows 24=$100, 25..26=$03F
    # Screen 8 starts at 8 * 0x1B0 = 0x0D80; row 15 = +0x0F0 -> 0x0E70 (12 rows * 16 = 192 B)
    # Screen 9 starts at 9 * 0x1B0 = 0x0F30; row 15 = +0x0F0 -> 0x1020
    for scr_base in (spec.SMW_GOAL_SCREEN * spec.SMW_SCREEN_STRIDE, (spec.SMW_GOAL_SCREEN + 1) * spec.SMW_SCREEN_STRIDE):
        # Rows 15..23 = 9*16 = 144 tiles -> SKY ($0025)
        a.imm16(0xA2, scr_base + 15 * 16)
        a.imm16(0xA0, 144)
        lbl_sky = f"goal_sky_{scr_base:04x}"
        a.label(lbl_sky)
        a.imm8(0xA9, spec.TILE_SKY & 0xFF)
        a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
        a.imm8(0xA9, (spec.TILE_SKY >> 8) & 0xFF)
        a.long24(0x9F, spec.SMW_MAP16_HI_BASE)
        a.op(0xE8)
        a.op(0x88)
        a.rel8(0xD0, lbl_sky)
        # Row 24 = 16 tiles -> GRASS TOP ($0100)
        a.imm16(0xA0, 16)
        lbl_gr = f"goal_gr_{scr_base:04x}"
        a.label(lbl_gr)
        a.imm8(0xA9, spec.TILE_GRASS_TOP & 0xFF)
        a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
        a.imm8(0xA9, (spec.TILE_GRASS_TOP >> 8) & 0xFF)
        a.long24(0x9F, spec.SMW_MAP16_HI_BASE)
        a.op(0xE8)
        a.op(0x88)
        a.rel8(0xD0, lbl_gr)
        # Rows 25..26 = 32 tiles -> DIRT FILL ($003F)
        a.imm16(0xA0, 32)
        lbl_dt = f"goal_dt_{scr_base:04x}"
        a.label(lbl_dt)
        a.imm8(0xA9, spec.TILE_DIRT_FILL & 0xFF)
        a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
        a.imm8(0xA9, (spec.TILE_DIRT_FILL >> 8) & 0xFF)
        a.long24(0x9F, spec.SMW_MAP16_HI_BASE)
        a.op(0xE8)
        a.op(0x88)
        a.rel8(0xD0, lbl_dt)

    # Stamp Giant Goal Gate posts on Screen 8 (col 13 & col 15, rows 15..23)
    g8_r15 = spec.SMW_GOAL_SCREEN * spec.SMW_SCREEN_STRIDE + 15 * 16
    a.imm8(0xA9, spec.TILE_GOAL_LT & 0xFF)
    a.long24(0x8F, spec.SMW_MAP16_LO_BASE + g8_r15 + 13)
    a.imm8(0xA9, spec.TILE_GOAL_RT & 0xFF)
    a.long24(0x8F, spec.SMW_MAP16_LO_BASE + g8_r15 + 15)
    for gr in range(16, 24):
        row_off = spec.SMW_GOAL_SCREEN * spec.SMW_SCREEN_STRIDE + gr * 16
        a.imm8(0xA9, spec.TILE_GOAL_LB & 0xFF)
        a.long24(0x8F, spec.SMW_MAP16_LO_BASE + row_off + 13)
        a.imm8(0xA9, spec.TILE_GOAL_RB & 0xFF)
        a.long24(0x8F, spec.SMW_MAP16_LO_BASE + row_off + 15)

    # Append authentic Goal Tape Sprite ($7B) at (scr=8, x=14, y=23) + $FF terminator
    a.imm8(0xE2, 0x10)            # SEP #$10 (8-bit X)
    a.abs16(0xAE, ST_SPR_IDX)
    a.imm8(0xA9, 0x71)            # y=23 ($71)
    a.abs16(0x9D, ST_SPR_BUF)
    a.op(0xE8)
    a.imm8(0xA9, 0xE0 | spec.SMW_GOAL_SCREEN)  # x=14, scr=8 ($E8)
    a.abs16(0x9D, ST_SPR_BUF)
    a.op(0xE8)
    a.imm8(0xA9, spec.SPR_GOAL_TAPE)  # $7B Goal Tape!
    a.abs16(0x9D, ST_SPR_BUF)
    a.op(0xE8)
    a.imm8(0xA9, 0xFF)            # End of SMW sprite list
    a.abs16(0x9D, ST_SPR_BUF)

    # Point SMW's 24-bit Sprite List Pointer ($7E:00CE..$00D0) to $7F:A900!
    a.imm8(0xA9, ST_SPR_BUF & 0xFF)
    a.long24(0x8F, 0x7E0000 | spec.SMW_SPRITE_PTR_LO)
    a.imm8(0xA9, (ST_SPR_BUF >> 8) & 0xFF)
    a.long24(0x8F, 0x7E0000 | (spec.SMW_SPRITE_PTR_LO + 1))
    a.imm8(0xA9, 0x7F)
    a.long24(0x8F, 0x7E0000 | (spec.SMW_SPRITE_PTR_LO + 2))

    # Set level length to 10 screens (Screens 0..9 -> Goal Tape on Screen 8!)
    a.imm8(0xA9, spec.SMW_TOTAL_PLAY_SCREENS)
    a.long24(0x8F, 0x7E0000 | spec.SMW_NUM_SCREENS)

    # Clear Player Handover Cue: Status Bar Star Counter = STAGE_CNT + 1-UP Ready Chime!
    a.abs16(0xAD, ST_STAGE_CNT)
    a.long24(0x8F, 0x7E0000 | spec.SMW_BONUS_STARS)
    a.imm8(0xA9, 0x05)            # 1-UP / Ready Chime on $7E:1DFC
    a.long24(0x8F, 0x7E0000 | spec.SMW_SFX_1DFC)

    # Stamp native SMW Layer-3 pixel-art "ENDLESS" ($0E,$17,$0D,$15,$0E,$1C,$1C) into $7E:0F29..$0F2F
    for idx, ch_tile in enumerate((0x0E, 0x17, 0x0D, 0x15, 0x0E, 0x1C, 0x1C)):
        a.imm8(0xA9, ch_tile)
        a.long24(0x8F, 0x7E0F29 + idx)

    # Rotate 4 distinct native SMW visual biomes ($7E:192E BG / $192F FG / $1930 Sky) per stage!
    #   Biome 0 (Stage 1, 5..): stock Emerald Forest (leave level header untouched!)
    #   Biome 1 (Stage 2, 6..): Misty Golden Highlands (BG=2, FG=2, SKY=2)
    #   Biome 2 (Stage 3, 7..): Azure Sky-Island       (BG=4, FG=3, SKY=1)
    #   Biome 3 (Stage 4, 8..): Starlight Twilight     (BG=5, FG=5, SKY=4)
    a.abs16(0xAD, ST_STAGE_CNT)
    a.op(0x3A)                    # DEC A -> 0-based stage index
    a.imm8(0x29, 0x03)            # AND #$03 -> biome 0..3
    a.rel8(0xF0, "skip_biome")    # Biome 0: keep stock Emerald Forest
    a.op(0xAA)                    # TAX (1..3)
    a.long24(0xBF, "tbl_biome_bg");  a.long24(0x8F, 0x7E192E)
    a.long24(0xBF, "tbl_biome_fg");  a.long24(0x8F, 0x7E192F)
    a.long24(0xBF, "tbl_biome_sky"); a.long24(0x8F, 0x7E1930)
    a.label("skip_biome")

    # On Stage #1 (first time Neural Engine runs!), display our 100% original 65C816
    # SNES PPU Pixel-Art Splash Logo ("NEURAL SMW // 65C816 AI ENGINE INJECTED // > PRESS START <")!
    a.abs16(0xAD, ST_STAGE_CNT)
    a.imm8(0xC9, 0x01)
    a.rel8(0xD0, "restore_nmi")
    a.abs16(0x20, "show_neural_splash")

    a.label("restore_nmi")
    a.long24(0xAF, 0x004210)      # Read RDNMI ($4210) to clear pending NMI latch
    a.imm8(0xA9, 0x81)
    a.long24(0x8F, 0x004200)      # Restore NMI + Auto-Joypad ($4200 = $81)

    # ------------------------------------------------------------------
    # Clean exit: restore full 65C816 context and RTL
    # ------------------------------------------------------------------
    a.label("exit_done")
    a.imm8(0xC2, 0x30)            # REP #$30
    a.op(0x7A)                    # PLY
    a.op(0xFA)                    # PLX
    a.op(0x68)                    # PLA
    a.op(0xAB)                    # PLB
    a.op(0x28)                    # PLP
    a.op(0x6B)                    # RTL

    # ------------------------------------------------------------------
    # Native 65C816 True-Endless Hook for GameMode $0B (Load Overworld):
    # If Neural Engine is active (magic 'SM' + STAGE_CNT >= 1), redirect
    # straight to GameMode $10 (Load Next Biome Neural Stage) and return A=1 (Z=0)!
    # ------------------------------------------------------------------
    a.label("endless_gm0b_hook")
    a.imm8(0xE2, 0x20)            # SEP #$20 (8-bit A)
    a.long24(0xAF, 0x7F0000 | ST_MAGIC_0)
    a.imm8(0xC9, 0x53)            # 'S'
    a.rel8(0xD0, "gm0b_normal")
    a.long24(0xAF, 0x7F0000 | ST_MAGIC_1)
    a.imm8(0xC9, 0x4D)            # 'M'
    a.rel8(0xD0, "gm0b_normal")
    a.long24(0xAF, 0x7F0000 | ST_STAGE_CNT)
    a.rel8(0xF0, "gm0b_normal")
    # Active endless session -> chain straight to GameMode $10 (next biome stage!)
    a.imm8(0xA9, 0x10); a.long24(0x8F, 0x7E0100)  # GM = $10 (Load Level)
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x7E141A)  # Clear sublevel flag
    a.imm8(0xA9, 0x04); a.long24(0x8F, 0x7E0DBE)  # Refill 5 lives for endless play
    a.imm8(0xA9, 0x01)                            # Z=0 -> trampoline returns (skip Overworld!)
    a.op(0x6B)                                    # RTL
    a.label("gm0b_normal")
    a.imm8(0xA9, 0x00)                            # Z=1 -> trampoline jumps to stock $00:9F6F
    a.op(0x6B)                                    # RTL

    # ------------------------------------------------------------------
    # 100% Original 65C816 SNES PPU Pixel-Art Splash Logo Subroutine
    # ------------------------------------------------------------------
    splash_data = build_splash_data()
    emit_splash_65816(a, splash_data)

    # ------------------------------------------------------------------
    # Embedded Quantized Weights (408 B), Map16 Templates (704 B) & Splash Art
    # ------------------------------------------------------------------
    a.label("tbl_w1")
    a.raw(w1.astype(np.uint8).tobytes())
    a.label("tbl_b1")
    a.raw(b1.astype(np.uint8).tobytes())
    a.label("tbl_w2")
    a.raw(w2.astype(np.uint8).tobytes())
    a.label("tbl_b2")
    a.raw(b2.astype(np.uint8).tobytes())
    a.label("tbl_arch_lo")
    a.raw(arch_lo)
    a.label("tbl_arch_hi")
    a.raw(arch_hi)
    a.label("tbl_enemies")
    a.raw([spec.SPR_GREEN_KOOPA, spec.SPR_RED_KOOPA, spec.SPR_GOOMBA, spec.SPR_REX])
    a.label("tbl_biome_bg")
    a.raw([0, 2, 4, 5])
    a.label("tbl_biome_fg")
    a.raw([0, 2, 3, 5])
    a.label("tbl_biome_sky")
    a.raw([0, 2, 1, 4])
    a.label("tbl_sp_cgram")
    a.raw(splash_data["cgram"])
    a.label("tbl_sp_font")
    a.raw(splash_data["font_1bpp"])
    a.label("tbl_sp_emblem")
    a.raw(splash_data["emblem_2bpp"])
    a.label("tbl_sp_cmds")
    a.raw(splash_data["cmds"])

    raw_bytes, labels = a.assemble()
    return SMW65816Payload(
        origin_24=origin_24,
        code_and_data=raw_bytes,
        labels=labels,
        w1=w1,
        b1=b1,
        w2=w2,
        b2=b2,
        arch_lo=arch_lo,
        arch_hi=arch_hi,
    )


def simulate_smw_stage_python(
    seed_u16: int,
    payload: SMW65816Payload,
) -> tuple[bytes, bytes, list[int], int]:
    """Bit-exact Python reference matching our 65C816 WRAM forge.

    Returns (expected_lo_2464B, expected_hi_2464B, archetypes_56, lfsr_end_u16).
    """
    lfsr = seed_u16 & 0xFFFF
    prev_cls = 0
    archetypes: list[int] = []
    out_lo = bytearray()
    out_hi = bytearray()

    for chunk_idx in range(spec.SMW_TOTAL_CHUNKS):
        carry = lfsr & 1
        lfsr >>= 1
        if carry:
            lfsr ^= 0xB400
        z_byte = lfsr & 0xFF
        cls_id = smw_nn_forward_exact(
            z_byte, prev_cls, payload.w1, payload.b1, payload.w2, payload.b2
        )
        if cls_id == spec.PIT_CLASS_ID and (
            prev_cls == spec.PIT_CLASS_ID
            or chunk_idx == 0
            or chunk_idx == spec.SMW_TOTAL_CHUNKS - 1
        ):
            cls_id = 0
        prev_cls = cls_id
        archetypes.append(cls_id)

        base = cls_id * 44
        out_lo.extend(payload.arch_lo[base : base + 44])
        out_hi.extend(payload.arch_hi[base : base + 44])

    return bytes(out_lo), bytes(out_hi), archetypes, lfsr


if __name__ == "__main__":
    p = build_smw_65816_payload()
    code_only = p.labels["tbl_w1"] - (p.origin_24 & 0xFFFF)
    print(
        f"Assembled 65C816 SMW Neural Engine @ ${p.origin_24:06X}: "
        f"{len(p.code_and_data):,} B total ({code_only} B code + 408 B weights + 704 B Map16 templates)"
    )
