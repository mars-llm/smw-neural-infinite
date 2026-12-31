# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""100% Original Clean-Room 32x32 8-Color 'Cyber-Buster v3' Mega-Boss (65C816 SNES OAM + AI).

Inspired by classic 16-bit blue cyber-hero boss duels — zero copyrighted Capcom or
Nintendo sprites. Uses 18 hand-authored 3bpp tiles (16 tiles for a massive 32x32
boss rendered as 4 native SNES 16x16 OAM quadrants at $E0/$E2/$E4/$E6 + $FE Plasma
Buster shot + $FF Energy Orb / 6-segment Boss HP bar, 432 B in ROM, expanded to
4bpp in OBJ VRAM during a VBlank-edge sync) and writes a dedicated 8-color cobalt /
cyan / face / white / plasma-gold / orange palette into OBJ Palette 6 ($E0..$E7 +
SMW CGRAM mirror $7E:08C3).

Gameplay behavior (60 FPS inside gm14_stream_hook):
  - Massive 32x32 pixel (4x 16x16 OAM) blue/cyan armored cyber-hero towering over Big
    Mario, with dynamic H-flip, active 140px arena patrol/dash, high jump-arcs, and
    fast +/-3 px/f 3-shot Plasma Buster bursts.
  - 6 HP with a visible 6-segment Mega-Man-style vertical Boss HP meter (top-right).
  - Phase 2 ENRAGED at HP <= 3: 2x dash speed, 2x jump frequency, and rapid mid-air
    jump-shot salvos!
  - On HP == 0: plays defeat fanfare ($1DFC=$29) and animates an iconic 40-frame
    8-way radially expanding cyan/white energy-orb explosion!
"""

from __future__ import annotations

# WRAM state block for Cyber-Buster v3 Boss ($7F:B0B0..$7F:B0CF = 32 B)
CB_STATE = 0xB0B0       # 0=inactive, 1=active, 2=exploding (8-way orbs)
CB_HP = 0xB0B1          # 6 -> 0 (Phase 2 ENRAGED at HP <= 3!)
CB_X_LO = 0xB0B2        # 16-bit world X
CB_X_HI = 0xB0B3
CB_Y_LO = 0xB0B4        # 16-bit world Y (feet at floor=$0180 -> 32px tall top = $0160)
CB_Y_HI = 0xB0B5
CB_VY = 0xB0B6          # signed 8-bit vertical velocity
CB_TIMER = 0xB0B7       # AI / explosion frame counter
CB_INVULN = 0xB0B8      # hit flash timer (28 -> 0)
CB_DIR = 0xB0B9         # 0=facing left (cannon left), 1=facing right (H-flipped!)
CB_CHR_DONE = 0xB0BA    # 1 once 4bpp tiles are uploaded to OBJ VRAM
# 3 Plasma Buster shots (4 B each: dir, x_lo, x_hi, y_lo -> 12 B at $B0BC..$B0C7)
CB_SHOTS = 0xB0BC

# Dedicated 8-color OBJ Palette 6 (SNES BGR555, written into $7E:08C3 & CGRAM $E0..$E7)
# 0=transp, 1=navy outline, 2=cobalt blue, 3=bright cyan, 4=warm face, 5=pure white, 6=plasma gold, 7=energy orange
CB_PALETTE_BGR555 = [
    0x0000,  # 0: transparent
    0x1441,  # 1: deep navy outline (#081028)
    0x6D22,  # 2: classic cobalt blue (#1048D8)
    0x7F27,  # 3: bright cyber cyan (#38C8FF)
    0x577F,  # 4: warm face (#FFD8A8)
    0x7FFF,  # 5: pure white (#FFFFFF)
    0x13BF,  # 6: plasma gold (#FFE820)
    0x09FF,  # 7: energy orange (#FF7810)
]

# 100% original 32x32 Cyber-Buster v3 Mega-Boss pixel art (facing LEFT, big arm cannon on left!)
_BOSS_32X32 = [
    "...........1111111111...........",
    ".........11222233222211.........",
    "........1222223553222221........",
    ".......122222335533222221.......",
    "......12222333333333322221......",
    "......12222222766722222221......",
    ".....1222211111111111122221.....",
    ".....1222144444444444412221.....",
    ".....1222144115444115412221.....",
    ".....1222144111444111412221.....",
    ".....1222144444444444412221.....",
    "......12214441111114441221......",
    ".......121144444444441121.......",
    ".......111122333333221111.......",
    ".....1122223335555333222211.....",
    "..111222223335666653332222211...",
    ".17662222233333333333322222221..",
    "1765562222333355553333222222221.",
    "1655562222333333333333222222221.",
    "176556222222223333222222222221..",
    ".1766222222222222222222222221...",
    "..11111111222222222222111111....",
    "........1222222112222221........",
    ".......12222221..12222221.......",
    ".......12233221..12233221.......",
    "......122233221..122233221......",
    "......122222221..122222221......",
    ".....1222222221..1222222221.....",
    "....12222222221..12222222221....",
    "....12223332221..12223332221....",
    "....12222222221..12222222221....",
    "....11111111111..11111111111....",
]

_SHOT_8X8 = [
    "..1111..",
    ".176671.",
    "17655671",
    "16555561",
    "16555561",
    "17655671",
    ".176671.",
    "..1111..",
]

_ORB_8X8 = [
    "..1111..",
    ".123321.",
    "12355321",
    "13555531",
    "13555531",
    "12355321",
    ".123321.",
    "..1111..",
]


def _encode_3bpp_tile(rows: list[str], x0: int, y0: int) -> bytes:
    """Encode an 8x8 tile into 24 B SNES 3bpp (bp0/bp1 interleaved 16 B + bp2 8 B; bp3=0 on upload)."""
    bp01 = bytearray()
    bp2 = bytearray()
    for r in range(8):
        p0 = p1 = p2 = 0
        line = rows[y0 + r]
        for c in range(8):
            ch = line[x0 + c]
            v = 0 if ch == "." else int(ch)
            bit = 7 - c
            if v & 1:
                p0 |= 1 << bit
            if v & 2:
                p1 |= 1 << bit
            if v & 4:
                p2 |= 1 << bit
        bp01.append(p0)
        bp01.append(p1)
        bp2.append(p2)
    return bytes(bp01) + bytes(bp2)


def build_cyber_buster_chr_2bpp() -> bytes:
    """Return 448 B = 16 B CGRAM palette (OBJ Pal 6) + 432 B (18 x 24 B 3bpp tiles):
      - Bytes 16..207  (8 tiles -> VRAM $7E00 = $E0..$E7): 32x32 Rows 0 (y=0..7) & 2 (y=16..23)
      - Bytes 208..399 (8 tiles -> VRAM $7F00 = $F0..$F7): 32x32 Rows 1 (y=8..15) & 3 (y=24..31)
      - Bytes 400..447 (2 tiles -> VRAM $7FE0 = $FE..$FF): Plasma Shot ($FE) & Energy Orb / HP Bar ($FF)
    This layout lets 4 native SNES 16x16 OAM sprites ($E0, $E2, $E4, $E6) render the full 32x32 boss!
    """
    out = bytearray()
    for col in CB_PALETTE_BGR555:
        out.append(col & 0xFF)
        out.append((col >> 8) & 0xFF)
    # Row 0 (y=0) -> $E0..$E3, Row 2 (y=16) -> $E4..$E7
    for ty in (0, 16):
        for tx in (0, 8, 16, 24):
            out.extend(_encode_3bpp_tile(_BOSS_32X32, tx, ty))
    # Row 1 (y=8) -> $F0..$F3, Row 3 (y=24) -> $F4..$F7
    for ty in (8, 24):
        for tx in (0, 8, 16, 24):
            out.extend(_encode_3bpp_tile(_BOSS_32X32, tx, ty))
    # $FE (shot) & $FF (orb / HP bar)
    out.extend(_encode_3bpp_tile(_SHOT_8X8, 0, 0))
    out.extend(_encode_3bpp_tile(_ORB_8X8, 0, 0))
    assert len(out) == 16 + 18 * 24 == 448
    return bytes(out)


def emit_cyber_buster_upload_65816(a) -> None:
    """Emit sub_cb_upload_chr: refreshes OBJ Palette 6 ($7E:08C3) and uploads all 18 3bpp->4bpp tiles
    ($E0..$E7 -> $7E00, $F0..$F7 -> $7F00, $FE..$FF -> $7FE0) on VBlank rising edge.
    """
    a.label("sub_cb_upload_chr")
    a.imm8(0xA2, 15)
    a.label("cbu_pal_lp")
    a.long24(0xBF, "tbl_cb_chr"); a.long24(0x9F, 0x7E08C3)
    a.op(0xCA); a.rel8(0x10, "cbu_pal_lp")

    a.abs16(0xAD, CB_CHR_DONE); a.rel8(0xF0, "cbu_go")
    a.op(0x60)
    a.label("cbu_go")
    a.abs16(0xEE, CB_CHR_DONE)
    a.op(0x8B); a.imm8(0xA9, 0x00); a.op(0x48); a.op(0xAB)  # PHB; DBR=$00
    a.label("cbu_act")
    a.abs16(0x2C, 0x4212); a.rel8(0x30, "cbu_act")
    a.label("cbu_vbl")
    a.abs16(0x2C, 0x4212); a.rel8(0x10, "cbu_vbl")
    a.abs16(0x9C, 0x4200)
    a.imm8(0xA9, 0x80); a.abs16(0x8D, 0x2100)
    a.abs16(0x8D, 0x2115)                                   # VMAIN = +1 after $2119
    a.imm8(0xC2, 0x10)                                      # REP #$10 (16-bit X/Y)
    # 3 contiguous VRAM uploads via 1 shared subroutine (saves ~100 B!):
    a.imm8(0xA9, 0x00); a.abs16(0x8D, 0x2116); a.imm8(0xA9, 0x7E); a.abs16(0x8D, 0x2117)
    a.imm16(0xA2, 16); a.abs16(0x20, "cbu_seg8")            # $7E00: 8 tiles ($E0..$E7)
    a.imm8(0xA9, 0x00); a.abs16(0x8D, 0x2116); a.imm8(0xA9, 0x7F); a.abs16(0x8D, 0x2117)
    a.abs16(0x20, "cbu_seg8")                               # $7F00: 8 tiles ($F0..$F7), X already at 208!
    a.imm8(0xA9, 0xE0); a.abs16(0x8D, 0x2116); a.imm8(0xA9, 0x7F); a.abs16(0x8D, 0x2117)
    a.abs16(0x20, "cbu_seg1"); a.abs16(0x20, "cbu_seg1")    # $7FE0: 2 tiles ($FE..$FF), X already at 400!

    a.imm8(0xE2, 0x10)                                      # Restore SEP #$30
    a.imm8(0xA9, 0xE0); a.abs16(0x8D, 0x2121)               # CGADD = $E0 (OBJ Pal 6)
    a.imm8(0xA2, 0x00)
    a.label("cbu_cg_lp")
    a.long24(0xBF, "tbl_cb_chr"); a.abs16(0x8D, 0x2122)
    a.op(0xE8); a.imm8(0xE0, 16); a.rel8(0xD0, "cbu_cg_lp")
    a.imm8(0xA9, 0x0F); a.abs16(0x8D, 0x2100)
    a.abs16(0xAD, 0x4210)
    a.imm8(0xA9, 0x81); a.abs16(0x8D, 0x4200)
    a.op(0xAB); a.op(0x60)

    # Helper: upload 8 tiles (cbu_seg8) or 1 tile (cbu_seg1) from tbl_cb_chr,X (16-bit X/Y, 8-bit A)
    a.label("cbu_seg8")
    a.imm8(0xA9, 8)
    a.label("cbu_s8_lp")
    a.op(0x48); a.abs16(0x20, "cbu_seg1"); a.op(0x68); a.op(0x3A); a.rel8(0xD0, "cbu_s8_lp")
    a.op(0x60)
    a.label("cbu_seg1")
    a.imm16(0xA0, 8)
    a.label("cbu_bp01")
    a.long24(0xBF, "tbl_cb_chr"); a.abs16(0x8D, 0x2118); a.op(0xE8)
    a.long24(0xBF, "tbl_cb_chr"); a.abs16(0x8D, 0x2119); a.op(0xE8)
    a.op(0x88); a.rel8(0xD0, "cbu_bp01")
    a.imm16(0xA0, 8)
    a.label("cbu_bp23")
    a.long24(0xBF, "tbl_cb_chr"); a.abs16(0x8D, 0x2118); a.op(0xE8)
    a.abs16(0x9C, 0x2119)
    a.op(0x88); a.rel8(0xD0, "cbu_bp23")
    a.op(0x60)


def emit_cyber_buster_ai_65816(a) -> None:
    """Emit sub_cb_tick: 60-FPS 32x32 Cyber-Buster v3 Mega-Boss AI, 3-shot Plasma Buster,
    6-segment Mega-Man vertical Boss HP Bar, Phase-2 Enrage & 8-way orb explosion.
    """
    a.label("sub_cb_oam")
    a.long24(0x9F, 0x7E0382)                                        # tile
    a.abs16(0xAD, 0xB0C8); a.long24(0x9F, 0x7E0380)                 # X
    a.abs16(0xAD, 0xB0C9); a.long24(0x9F, 0x7E0381)                 # Y
    a.abs16(0xAD, 0xB0CB); a.long24(0x9F, 0x7E0383)                 # attr
    a.op(0xE8); a.op(0xE8); a.op(0xE8); a.op(0xE8); a.op(0x60)

    a.label("sub_cb_ofs")
    a.op(0x98); a.rel8(0xF0, "sco_0"); a.rel8(0x30, "sco_m")
    a.abs16(0xAD, 0xB0CC); a.op(0x18); a.abs16(0x6D, 0xB0CA); a.op(0x60)
    a.label("sco_m")
    a.abs16(0xAD, 0xB0CC); a.op(0x38); a.abs16(0xED, 0xB0CA); a.op(0x60)
    a.label("sco_0")
    a.abs16(0xAD, 0xB0CC); a.op(0x60)

    a.label("sub_cb_hurt_mario")
    a.long24(0xAF, 0x7E1497); a.rel8(0xD0, "schm_ret")
    a.imm8(0xA9, 60); a.long24(0x8F, 0x7E1497)
    a.long24(0xAF, 0x7E0019); a.rel8(0xF0, "schm_kill")
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x7E0019)
    a.imm8(0xA9, 0x04); a.long24(0x8F, 0x7E1DF9); a.op(0x60)
    a.label("schm_kill")
    a.imm8(0xA9, 0x09); a.long24(0x8F, 0x7E0071)
    a.imm8(0xA9, 0xD0); a.long24(0x8F, 0x7E007D)
    a.imm8(0xA9, 0xFF); a.long24(0x8F, 0x7E1DFB)
    a.label("schm_ret")
    a.op(0x60)

    a.label("sub_cb_tick")
    # Hide our 16 OAM slots ($0380..$03BF: 4x 16x16 body + 3x 8x8 shots + 6x 8x8 HP bar) & clear High-OAM => 8x8!
    a.imm8(0xA2, 0x00); a.imm8(0xA9, 0xF0)
    a.label("cbt_clr_oam")
    a.long24(0x9F, 0x7E0381)
    a.op(0xE8); a.op(0xE8); a.op(0xE8); a.op(0xE8)
    a.imm8(0xE0, 64); a.rel8(0xD0, "cbt_clr_oam")
    a.imm8(0xA2, 15); a.imm8(0xA9, 0x00)
    a.label("cbt_clr_hi2")
    a.long24(0x9F, 0x7E0480); a.op(0xCA); a.rel8(0x10, "cbt_clr_hi2")

    a.abs16(0xAD, CB_STATE); a.rel8(0xD0, "cbt_run")
    a.op(0x60)

    a.label("cbt_run")
    a.imm8(0xC9, 0x02); a.rel8(0xD0, "cbt_active")

    # --- STATE 2: 40-frame iconic 8-way cyan/white energy-orb explosion! ---
    a.abs16(0xEE, CB_TIMER); a.abs16(0xAD, CB_TIMER)
    a.imm8(0xC9, 40); a.rel8(0x90, "cbt_exp_draw")
    a.abs16(0x9C, CB_STATE); a.op(0x60)
    a.label("cbt_exp_draw")
    a.imm8(0xC2, 0x20)
    a.abs16(0xAD, CB_X_LO); a.op(0x38); a.long24(0xEF, 0x7E001A)
    a.imm16(0xC9, 240); a.rel8(0x90, "cbt_exp_ok")
    a.imm8(0xE2, 0x20); a.op(0x60)
    a.label("cbt_exp_ok")
    a.imm8(0xE2, 0x20); a.op(0x18); a.imm8(0x69, 12); a.abs16(0x8D, 0xB0CD)  # center sx
    a.abs16(0xAD, CB_Y_LO); a.op(0x38); a.long24(0xEF, 0x7E001C); a.op(0x18); a.imm8(0x69, 12); a.abs16(0x8D, 0xB0CE)
    a.abs16(0xAD, CB_TIMER); a.op(0x0A); a.abs16(0x8D, 0xB0CA)
    a.imm8(0xA9, 0x3D); a.abs16(0x8D, 0xB0CB)
    a.imm8(0xA2, 0x00); a.abs16(0x9C, 0xB0CF)
    a.label("cbt_orb_lp")
    a.op(0xDA); a.abs16(0xAE, 0xB0CF)
    a.abs16(0xAD, 0xB0CD); a.abs16(0x8D, 0xB0CC)
    a.long24(0xBF, "tbl_cb_dx"); a.op(0xA8); a.abs16(0x20, "sub_cb_ofs"); a.abs16(0x8D, 0xB0C8)
    a.abs16(0xAD, 0xB0CE); a.abs16(0x8D, 0xB0CC)
    a.long24(0xBF, "tbl_cb_dy"); a.op(0xA8); a.abs16(0x20, "sub_cb_ofs"); a.abs16(0x8D, 0xB0C9)
    a.op(0xFA); a.imm8(0xA9, 0xFF); a.abs16(0x20, "sub_cb_oam")
    a.abs16(0xEE, 0xB0CF); a.abs16(0xAD, 0xB0CF); a.imm8(0xC9, 8); a.rel8(0xD0, "cbt_orb_lp")
    a.op(0x60)

    # --- STATE 1: ACTIVE 32x32 CYBER-BUSTER v3 MEGA-BOSS ---
    a.label("cbt_active")
    a.abs16(0xEE, CB_TIMER)
    a.abs16(0xAD, CB_INVULN); a.rel8(0xF0, "cbt_no_inv")
    a.abs16(0xCE, CB_INVULN)
    a.label("cbt_no_inv")

    # Face Mario
    a.imm8(0xC2, 0x20)
    a.long24(0xAF, 0x7E0094); a.op(0x38); a.abs16(0xED, CB_X_LO)
    a.imm8(0xE2, 0x20); a.imm8(0xA9, 0x00); a.rel8(0x90, "cbt_f_st"); a.op(0x1A)
    a.label("cbt_f_st"); a.abs16(0x8D, CB_DIR)

    # Active Mega-Man Arena Patrol & Phase-2 Dash ($0B18..$0B9C = 132px arena!)
    # Phase 1 (HP 6..4): +/-1 px every 2nd frame; Phase 2 ENRAGED (HP <= 3): +/-2 px every frame!
    a.imm8(0xA0, 1)
    a.abs16(0xAD, CB_HP); a.imm8(0xC9, 4); a.rel8(0xB0, "cbt_p1_chk")
    a.op(0xC8); a.rel8(0x80, "cbt_mv_go")
    a.label("cbt_p1_chk")
    a.abs16(0xAD, CB_TIMER); a.imm8(0x29, 0x01); a.rel8(0xD0, "cbt_hop")
    a.label("cbt_mv_go")
    a.op(0x98); a.abs16(0x8D, 0xB0C8)
    a.abs16(0xAD, CB_X_LO)
    a.abs16(0xAE, CB_DIR); a.rel8(0xD0, "cbt_mv_r")
    a.imm8(0xC9, 0x1A); a.rel8(0x90, "cbt_hop")
    a.op(0x38); a.abs16(0xED, 0xB0C8); a.rel8(0x80, "cbt_mv_st")
    a.label("cbt_mv_r")
    a.imm8(0xC9, 0x9A); a.rel8(0xB0, "cbt_hop")
    a.op(0x18); a.abs16(0x6D, 0xB0C8)
    a.label("cbt_mv_st"); a.abs16(0x8D, CB_X_LO)

    # Hop physics (32px tall -> feet at $0180 => top at $0160; leap vy=-6 every 64f, or every 32f in P2 ENRAGED!)
    a.label("cbt_hop")
    a.abs16(0xAD, CB_Y_LO); a.op(0x18); a.abs16(0x6D, CB_VY); a.abs16(0x8D, CB_Y_LO)
    a.imm8(0xC9, 0x60); a.rel8(0x90, "cbt_in_air")
    a.imm8(0xA9, 0x60); a.abs16(0x8D, CB_Y_LO); a.abs16(0x9C, CB_VY)
    a.imm8(0xA9, 0x3F); a.abs16(0xAE, CB_HP); a.imm8(0xE0, 4); a.rel8(0xB0, "cbt_jm")
    a.imm8(0xA9, 0x1F)
    a.label("cbt_jm")
    a.abs16(0x2D, CB_TIMER); a.rel8(0xD0, "cbt_fire")
    a.imm8(0xA9, 0xFA); a.abs16(0x8D, CB_VY); a.rel8(0x80, "cbt_fire")
    a.label("cbt_in_air")
    a.abs16(0xAD, CB_TIMER); a.imm8(0x29, 0x03); a.rel8(0xD0, "cbt_fire")
    a.abs16(0xEE, CB_VY)

    # Fire 3-shot Plasma Buster burst (timers 16, 30, 44 mod 128; P2 ENRAGED mod 64 incl. mid-air Jump-Shots!)
    a.label("cbt_fire")
    a.imm8(0xA9, 0x7F); a.abs16(0xAE, CB_HP); a.imm8(0xE0, 4); a.rel8(0xB0, "cbt_fm")
    a.imm8(0xA9, 0x3F)
    a.label("cbt_fm")
    a.abs16(0x2D, CB_TIMER)
    a.imm8(0xC9, 16); a.rel8(0xF0, "cbt_sp0")
    a.imm8(0xC9, 30); a.rel8(0xF0, "cbt_sp1")
    a.imm8(0xC9, 44); a.rel8(0xD0, "cbt_upd_shots")
    a.imm8(0xA2, 8); a.rel8(0x80, "cbt_spawn_s")
    a.label("cbt_sp0"); a.imm8(0xA2, 0); a.rel8(0x80, "cbt_spawn_s")
    a.label("cbt_sp1"); a.imm8(0xA2, 4)
    a.label("cbt_spawn_s")
    a.abs16(0xAD, CB_DIR); a.op(0x1A); a.abs16(0x9D, CB_SHOTS)
    a.abs16(0xAD, CB_X_LO); a.abs16(0x9D, CB_SHOTS + 1)
    a.abs16(0xAD, CB_X_HI); a.abs16(0x9D, CB_SHOTS + 2)
    a.abs16(0xAD, CB_Y_LO); a.op(0x18); a.imm8(0x69, 15); a.abs16(0x9D, CB_SHOTS + 3)
    a.imm8(0xA9, 0x06); a.long24(0x8F, 0x7E1DFC)

    # Update & draw 3 fast Plasma Buster shots (+/-3 px/f! OAM slots 100..102 = $0390..$039B, tile $FE!)
    a.label("cbt_upd_shots")
    a.imm8(0xA9, 0x3D); a.abs16(0x8D, 0xB0CB)
    a.imm8(0xA2, 0x10); a.abs16(0x9C, 0xB0CF)                       # X=OAM_off ($10 = slot 100, right after 4x 16x16 body!)
    a.label("cbt_sh_lp")
    a.op(0xDA); a.abs16(0xAE, 0xB0CF)
    a.abs16(0xBD, CB_SHOTS); a.rel8(0xF0, "cbt_sh_nx")
    a.imm8(0xC9, 0x01); a.rel8(0xD0, "cbt_sh_r")
    a.imm8(0xC2, 0x20); a.abs16(0xBD, CB_SHOTS + 1); a.op(0x38); a.imm16(0xE9, 3); a.rel8(0x80, "cbt_sh_mv")
    a.label("cbt_sh_r")
    a.imm8(0xC2, 0x20); a.abs16(0xBD, CB_SHOTS + 1); a.op(0x18); a.imm16(0x69, 3)
    a.label("cbt_sh_mv")
    a.abs16(0x9D, CB_SHOTS + 1)
    a.op(0x38); a.long24(0xEF, 0x7E001A); a.imm16(0xC9, 248); a.rel8(0x90, "cbt_sh_vis")
    a.imm8(0xE2, 0x20); a.abs16(0x9E, CB_SHOTS); a.rel8(0x80, "cbt_sh_nx")
    a.label("cbt_sh_vis")
    a.imm8(0xE2, 0x20); a.abs16(0x8D, 0xB0C8)
    a.abs16(0xBD, CB_SHOTS + 3); a.op(0x38); a.long24(0xEF, 0x7E001C); a.abs16(0x8D, 0xB0C9)
    a.imm8(0xC9, 224); a.rel8(0xB0, "cbt_sh_nx")
    # Shot <-> Mario hitbox
    a.imm8(0xC2, 0x20)
    a.long24(0xAF, 0x7E0094); a.op(0x38); a.abs16(0xFD, CB_SHOTS + 1)
    a.op(0x18); a.imm16(0x69, 12); a.imm16(0xC9, 24); a.rel8(0xB0, "cbt_sh_draw")
    a.imm8(0xE2, 0x20)
    a.long24(0xAF, 0x7E0097); a.imm8(0xC9, 0x01); a.rel8(0xD0, "cbt_sh_draw8")
    a.long24(0xAF, 0x7E0096); a.op(0x38); a.abs16(0xFD, CB_SHOTS + 3)
    a.op(0x18); a.imm8(0x69, 26); a.imm8(0xC9, 20); a.rel8(0xB0, "cbt_sh_draw8")
    a.abs16(0x9E, CB_SHOTS); a.abs16(0x20, "sub_cb_hurt_mario"); a.rel8(0x80, "cbt_sh_nx")
    a.label("cbt_sh_draw"); a.imm8(0xE2, 0x20)
    a.label("cbt_sh_draw8")
    a.op(0xFA); a.imm8(0xA9, 0xFE); a.abs16(0x20, "sub_cb_oam"); a.rel8(0x80, "cbt_sh_inc")
    a.label("cbt_sh_nx"); a.op(0xFA)
    a.label("cbt_sh_inc")
    a.abs16(0xAD, 0xB0CF); a.op(0x18); a.imm8(0x69, 4); a.abs16(0x8D, 0xB0CF)
    a.imm8(0xC9, 12); a.rel8(0xF0, "cbt_sh_done"); a.rel16(0x82, "cbt_sh_lp")
    a.label("cbt_sh_done")

    # Mario <-> 32x32 Cyber-Buster v3 Stomp / Damage Hitbox
    a.imm8(0xC2, 0x20)
    a.long24(0xAF, 0x7E0094); a.op(0x38); a.abs16(0xED, CB_X_LO)
    a.op(0x18); a.imm16(0x69, 10); a.imm16(0xC9, 38); a.rel8(0xB0, "cbt_draw_body")
    a.long24(0xAF, 0x7E0096); a.op(0x38); a.abs16(0xED, CB_Y_LO)
    a.op(0x18); a.imm16(0x69, 28); a.imm16(0xC9, 48); a.rel8(0xB0, "cbt_draw_body")
    a.imm16(0xC9, 20); a.rel8(0x90, "cbt_stomp_8")                  # Above shoulders => always clean head stomp!
    a.imm8(0xE2, 0x20)
    a.long24(0xAF, 0x7E007D); a.rel8(0xF0, "cbt_hurt_m"); a.rel8(0x30, "cbt_hurt_m")
    a.rel8(0x80, "cbt_do_stomp")
    a.label("cbt_stomp_8")
    a.imm8(0xE2, 0x20)
    a.label("cbt_do_stomp")
    # STOMP!
    a.imm8(0xA9, 0xC0); a.long24(0x8F, 0x7E007D)
    a.abs16(0xAD, CB_INVULN); a.rel8(0xD0, "cbt_draw_body8")
    a.imm8(0xA9, 28); a.abs16(0x8D, CB_INVULN)
    a.imm8(0xA9, 0x02); a.long24(0x8F, 0x7E1DF9)
    a.abs16(0xCE, CB_HP); a.rel8(0xD0, "cbt_draw_body8")
    a.imm8(0xA9, 0x02); a.abs16(0x8D, CB_STATE); a.abs16(0x9C, CB_TIMER)
    a.imm8(0xA9, 0x29); a.long24(0x8F, 0x7E1DFC); a.op(0x60)

    a.label("cbt_hurt_m")
    a.abs16(0xAD, CB_INVULN); a.rel8(0xD0, "cbt_draw_body8")
    a.abs16(0x20, "sub_cb_hurt_mario")

    # 4x Native SNES 16x16 OAM renderer for massive 32x32 Cyber-Buster v3 (slots 96..99 = $0380..$038F, tiles $E0/$E2/$E4/$E6!)
    a.label("cbt_draw_body")
    a.imm8(0xE2, 0x20)
    a.label("cbt_draw_body8")
    a.abs16(0xAD, CB_INVULN); a.imm8(0x29, 0x04); a.rel8(0xF0, "cbt_vis_chk")
    a.op(0x60)
    a.label("cbt_vis_chk")
    a.imm8(0xC2, 0x20)
    a.abs16(0xAD, CB_X_LO); a.op(0x38); a.long24(0xEF, 0x7E001A)
    a.imm16(0xC9, 224); a.rel8(0x90, "cbt_do_draw")
    a.imm8(0xE2, 0x20); a.op(0x60)
    a.label("cbt_do_draw")
    a.imm8(0xE2, 0x20); a.abs16(0x8D, 0xB0CD)                       # sx
    a.abs16(0xAD, CB_Y_LO); a.op(0x38); a.long24(0xEF, 0x7E001C); a.abs16(0x8D, 0xB0CE)  # sy
    a.imm8(0xC9, 200); a.rel8(0x90, "cbt_y_ok")
    a.op(0x60)
    a.label("cbt_y_ok")
    # Set slots 96..99 to native SNES 16x16 size ($0480..$0483=$02 -> SMW packs into $0418 during NMI)!
    a.imm8(0xA2, 3); a.imm8(0xA9, 0x02)
    a.label("cbt_sz16"); a.long24(0x9F, 0x7E0480); a.op(0xCA); a.rel8(0x10, "cbt_sz16")
    a.abs16(0xAD, CB_DIR); a.rel8(0xD0, "cbt_at_r")
    a.imm8(0xA9, 0x3D); a.rel8(0x80, "cbt_at_s")
    a.label("cbt_at_r"); a.imm8(0xA9, 0x7D)
    a.label("cbt_at_s"); a.abs16(0x8D, 0xB0CB)
    a.imm8(0xA2, 0x00); a.abs16(0x9C, 0xB0CF)                       # X=OAM_off (0..12), $B0CF=quad (0..3)
    a.label("cbt_b_lp")
    a.op(0xDA); a.abs16(0xAE, 0xB0CF)
    a.abs16(0xAD, CB_DIR); a.rel8(0xD0, "cbt_ox_r")
    a.long24(0xBF, "tbl_cb_ox_l"); a.rel8(0x80, "cbt_ox_s")
    a.label("cbt_ox_r")
    a.long24(0xBF, "tbl_cb_ox_r")
    a.label("cbt_ox_s")
    a.op(0x18); a.abs16(0x6D, 0xB0CD); a.abs16(0x8D, 0xB0C8)
    a.long24(0xBF, "tbl_cb_oy"); a.op(0x18); a.abs16(0x6D, 0xB0CE); a.abs16(0x8D, 0xB0C9)
    a.op(0xFA)
    a.abs16(0xAD, 0xB0CF); a.op(0x0A); a.op(0x18); a.imm8(0x69, 0xE0)  # tile = $E0 + quad*2 ($E0,$E2,$E4,$E6)!
    a.abs16(0x20, "sub_cb_oam")
    a.abs16(0xEE, 0xB0CF); a.abs16(0xAD, 0xB0CF); a.imm8(0xC9, 4); a.rel8(0xD0, "cbt_b_lp")

    # Draw visible Mega-Man-style 6-segment vertical Boss HP Bar (OAM slots 104..109 = $03A0..$03B7 at X=236, Y=40..80!)
    a.abs16(0xAD, CB_HP); a.rel8(0xF0, "cbt_hp_done")
    a.abs16(0x8D, 0xB0CF)
    a.imm8(0xA9, 236); a.abs16(0x8D, 0xB0C8)
    a.imm8(0xA9, 80); a.abs16(0x8D, 0xB0C9)
    a.imm8(0xA9, 0x3D); a.abs16(0x8D, 0xB0CB)
    a.imm8(0xA2, 0x20)                                               # OAM_off = $20 (slot 104)
    a.label("cbt_hp_lp")
    a.imm8(0xA9, 0xFF)
    a.abs16(0x20, "sub_cb_oam")
    a.abs16(0xAD, 0xB0C9); a.op(0x38); a.imm8(0xE9, 8); a.abs16(0x8D, 0xB0C9)
    a.abs16(0xCE, 0xB0CF); a.rel8(0xD0, "cbt_hp_lp")
    a.label("cbt_hp_done")
    a.op(0x60)
