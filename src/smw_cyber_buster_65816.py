# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""100% Original Clean-Room 32x32 8-Color Armored 'Battle Mech' Boss (65C816 SNES OAM + AI).

Original 16-bit heavy armored walker boss — zero copyrighted third-party sprites.
Uses 18 hand-authored 3bpp tiles (16 tiles for a massive 32x32 Battle Mech rendered
as 4 native SNES 16x16 OAM quadrants at $E0/$E2/$E4/$E6 + $FE Rail-Cannon Plasma
Shot + $FF Reactor Core / 6-segment Armor Bar / Drop-Beam).

Gameplay behavior (60 FPS inside gm14_stream_hook):
  - STATE 3 (Jet-Drop Arrival): Drops from the top of the screen on a vertical
    thruster beam, slams onto the arena floor, and triggers boss fanfare!
  - STATE 1 (Active 32x32 Battle Mech, 6 HP, visible 6-segment Armor Bar):
      * Heavy hydraulic mech stomp stride (alternating leg-quadrant H-flip while moving).
      * High-speed Thruster-Boost Dash (+/-3 px/f burst across the 132px arena).
      * Jump-Jet Salvos with Aimed Diagonal Rail-Shots (mid-air shots angle downward
        at vy=+2 px/f toward Mario; grounded shots fire horizontal +/-3 px/f!).
      * Phase 2 OVERDRIVE at HP <= 3: 2x thruster speed, 2x jump-jet frequency, and
        rapid-fire 3-shot salvos!
  - STATE 2 (16-Orb Reactor Meltdown): 40-frame double-ring 8-way radially expanding
    crimson/amber/white energy-orb explosion!
"""

from __future__ import annotations

# WRAM state block for Cyber-Buster v4 Boss ($7F:B0B0..$7F:B0CF = 32 B)
CB_STATE = 0xB0B0       # 0=inactive, 1=active, 2=dual-ring explosion, 3=teleport beam-in
CB_HP = 0xB0B1          # 6 -> 0 (Phase 2 ENRAGED at HP <= 3!)
CB_X_LO = 0xB0B2        # 16-bit world X
CB_X_HI = 0xB0B3
CB_Y_LO = 0xB0B4        # 16-bit world Y (floor=$0180 -> 32px tall top = $0160; beams in from $00!)
CB_Y_HI = 0xB0B5
CB_VY = 0xB0B6          # signed 8-bit vertical velocity
CB_TIMER = 0xB0B7       # AI / explosion frame counter
CB_INVULN = 0xB0B8      # hit flash timer (28 -> 0)
CB_DIR = 0xB0B9         # 0=facing left (cannon left), 1=facing right (H-flipped!)
CB_CHR_DONE = 0xB0BA    # 1 once 4bpp tiles are uploaded to OBJ VRAM
# 3 Plasma Buster shots (4 B each: flags, x_lo, x_hi, y_lo -> 12 B at $B0BC..$B0C7)
# flags: bits 0..1 = dir (0=off, 1=left, 2=right), bit 7 ($80) = diagonal downward jump-shot!
CB_SHOTS = 0xB0BC

CB_PALETTE_BGR555 = [
    0x0000,  # 0: transparent
    0x1062,  # 1: deep gunmetal outline (#101820)
    0x2D06,  # 2: dark armor steel (#304058)
    0x49CB,  # 3: mid titanium slate (#587090)
    0x6F15,  # 4: bright steel highlight (#A8C0D8)
    0x0C9F,  # 5: glowing crimson visor/warhead (#F82018)
    0x0EFF,  # 6: reactor amber / hazard gold (#F8B818)
    0x7BFF,  # 7: hot white plasma core (#FFF8F0)
]

# 100% Original 32x32 Armored Battle Mech (facing left; H-flipped when facing right)
# Features: Shoulder Missile Pod (top-right), Armored Slit-Visor Cockpit, Glowing
# Chest Reactor Core, Heavy Twin-Barrel Left Rail-Cannon, Thruster Pack & Hydraulic Legs.
_BOSS_32X32 = [
    "......................1111111...",
    ".........11111111111.12444321...",
    "........124444443321112565321...",
    ".......1243333333221122565321...",
    "......12332222222221122222221...",
    ".....123211111111122112344321...",
    ".....1231555775551221123332211..",
    ".....1231577777551221122222341..",
    ".....1232111111111222111122331..",
    "....11222234444332222222122321..",
    "...124443222222222234443222221..",
    "..1243332112344321123333222221..",
    ".11232222123166132122222223421..",
    "176111111123677632122266223321..",
    "165524443223677632122266222221..",
    "176523332223166132122222222221..",
    "16552222222233332212234432221...",
    "1761111111222222221223332221....",
    ".11222222112222221122222221.....",
    "....111111.123321..1111111......",
    ".........1122662211.............",
    "........124432234421............",
    ".......12433211233421...........",
    ".......123221..122321...........",
    "......123261....162321..........",
    "......123261....162321..........",
    ".....1243221....1223421.........",
    ".....1233221....1223321.........",
    "....12432221....12223421........",
    "...123322221....122223321.......",
    "..1222222221....1222222221......",
    "..1111111111....1111111111......",
]

_SHOT_8X8 = [
    "..1111..",
    ".156651.",
    "15677651",
    "16777761",
    "16777761",
    "15677651",
    ".156651.",
    "..1111..",
]

_ORB_8X8 = [
    "..1111..",
    ".156651.",
    "15677651",
    "16777761",
    "16777761",
    "15677651",
    ".156651.",
    "..1111..",
]


def _encode_3bpp_tile(rows: list[str], x0: int, y0: int) -> bytes:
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
    """Return 448 B = 16 B CGRAM palette (OBJ Pal 6) + 432 B (18 x 24 B 3bpp tiles)."""
    out = bytearray()
    for col in CB_PALETTE_BGR555:
        out.append(col & 0xFF)
        out.append((col >> 8) & 0xFF)
    for ty in (0, 16):
        for tx in (0, 8, 16, 24):
            out.extend(_encode_3bpp_tile(_BOSS_32X32, tx, ty))
    for ty in (8, 24):
        for tx in (0, 8, 16, 24):
            out.extend(_encode_3bpp_tile(_BOSS_32X32, tx, ty))
    out.extend(_encode_3bpp_tile(_SHOT_8X8, 0, 0))
    out.extend(_encode_3bpp_tile(_ORB_8X8, 0, 0))
    assert len(out) == 16 + 18 * 24 == 448
    return bytes(out)


def emit_cyber_buster_upload_65816(a) -> None:
    """Emit sub_cb_upload_chr: NMI/IRQ-safe VBlank upload of 18 3bpp->4bpp OBJ tiles + OBJ Palette 6 ($E0)."""
    a.label("sub_cb_upload_chr")
    a.abs16(0xAD, CB_CHR_DONE); a.rel8(0xF0, "cbu_go")
    a.op(0x60)
    a.label("cbu_go")
    a.abs16(0xEE, CB_CHR_DONE)
    a.op(0x8B); a.imm8(0xA9, 0x00); a.op(0x48); a.op(0xAB)  # PHB; DBR=$00 (keep D=$0000 while NMI/IRQ live!)
    a.label("cbu_act")
    a.abs16(0x2C, 0x4212); a.rel8(0x30, "cbu_act")
    a.label("cbu_vbl")
    a.abs16(0x2C, 0x4212); a.rel8(0x10, "cbu_vbl")
    a.op(0x08); a.op(0x78)                                  # PHP; SEI (lock out NMI/IRQ BEFORE touching D or PPU!)
    a.abs16(0x9C, 0x4200)
    a.op(0x0B); a.imm16(0xF4, 0x2100); a.op(0x2B)           # PHD; PEA $2100; PLD -> D=$2100 (NMI/IRQ strictly OFF!)
    a.imm8(0xA9, 0x80); a.imm8(0x85, 0x00); a.imm8(0x85, 0x15)
    a.imm8(0xC2, 0x10)
    a.imm8(0x64, 0x16); a.imm8(0xA9, 0x7E); a.imm8(0x85, 0x17)
    a.imm16(0xA2, 16); a.abs16(0x20, "cbu_seg8")
    a.imm8(0x64, 0x16); a.imm8(0xA9, 0x7F); a.imm8(0x85, 0x17)
    a.abs16(0x20, "cbu_seg8")
    a.imm8(0xA9, 0xE0); a.imm8(0x85, 0x16); a.imm8(0xA9, 0x7F); a.imm8(0x85, 0x17)
    a.abs16(0x20, "cbu_seg1"); a.abs16(0x20, "cbu_seg1")
    # Upload 16-B Cobalt/Cyan/Gold OBJ Palette 6 directly to hardware CGRAM ($E0..$EF) inside forced blank!
    a.imm8(0xE2, 0x10)
    a.imm8(0xA9, 0xE0); a.imm8(0x85, 0x21)
    a.imm8(0xA2, 0x00)
    a.label("cbu_cg_lp")
    a.long24(0xBF, "tbl_cb_chr"); a.imm8(0x85, 0x22)
    a.op(0xE8); a.imm8(0xE0, 16); a.rel8(0xD0, "cbu_cg_lp")
    a.long24(0xAF, 0x7E0DAE); a.imm8(0x85, 0x00)            # Restore SMW's live INIDISP mirror ($7E:0DAE, no flash!)
    a.op(0x2B)                                              # PLD (restore D=$0000 BEFORE re-enabling NMI/IRQ!)
    a.abs16(0xAD, 0x4210)
    a.imm8(0xA9, 0xA1); a.abs16(0x8D, 0x4200)               # Restore NMI + V-IRQ ($20) + AutoJoy
    a.op(0x28); a.op(0xAB); a.op(0x60)                      # PLP; PLB; RTS

    a.label("cbu_seg8")
    a.imm8(0xA9, 8)
    a.label("cbu_s8_lp")
    a.op(0x48); a.abs16(0x20, "cbu_seg1"); a.op(0x68); a.op(0x3A); a.rel8(0xD0, "cbu_s8_lp")
    a.op(0x60)
    a.label("cbu_seg1")
    a.imm16(0xA0, 8)
    a.label("cbu_bp01")
    a.long24(0xBF, "tbl_cb_chr"); a.imm8(0x85, 0x18); a.op(0xE8)
    a.long24(0xBF, "tbl_cb_chr"); a.imm8(0x85, 0x19); a.op(0xE8)
    a.op(0x88); a.rel8(0xD0, "cbu_bp01")
    a.imm16(0xA0, 8)
    a.label("cbu_bp23")
    a.long24(0xBF, "tbl_cb_chr"); a.imm8(0x85, 0x18); a.op(0xE8)
    a.imm8(0x64, 0x19)
    a.op(0x88); a.rel8(0xD0, "cbu_bp23")
    a.op(0x60)


def emit_cyber_buster_ai_65816(a) -> None:
    """Emit sub_cb_tick: 60-FPS 32x32 Cyber-Buster v4 Mega-Boss AI (Sky-Drop Entry,
    Animated Stride Bob, Grounded Arena Dash-Slide, Grounded Horizontal + Airborne Diagonal Jump-Shots,
    Phase-2 Enrage & Dual-Ring 16-Orb Explosion).
    """
    a.label("sub_cb_oam")
    a.long24(0x9F, 0x7E0382)
    a.abs16(0xAD, 0xB0C8); a.long24(0x9F, 0x7E0380)
    a.abs16(0xAD, 0xB0C9); a.long24(0x9F, 0x7E0381)
    a.abs16(0xAD, 0xB0CB); a.long24(0x9F, 0x7E0383)
    a.op(0xE8); a.op(0xE8); a.op(0xE8); a.op(0xE8); a.op(0x60)

    a.label("sub_cb_ofs")
    # Input: A = center coord, Y = delta (-1, 0, +1), $B0CA = radius r. Output: A = center + delta*r
    a.imm8(0xC0, 0x00); a.rel8(0xF0, "sco_0"); a.rel8(0x30, "sco_m")
    a.op(0x18); a.abs16(0x6D, 0xB0CA); a.op(0x60)
    a.label("sco_m")
    a.op(0x38); a.abs16(0xED, 0xB0CA)
    a.label("sco_0")
    a.op(0x60)

    a.label("sub_cb_hurt_mario")
    a.long24(0xAF, 0x7E1497); a.rel8(0xD0, "schm_ret")
    a.imm8(0xA9, 60); a.long24(0x8F, 0x7E1497)
    a.imm8(0xA5, 0x19); a.rel8(0xF0, "schm_kill")
    a.imm8(0x64, 0x19)
    a.imm8(0xA9, 0x04); a.long24(0x8F, 0x7E1DF9); a.op(0x60)
    a.label("schm_kill")
    # Invoke stock SMW KillMario ($00:F606) with DBR=$7E -> sets $1496=$30, $71=$09, $7D=$90, $1DFB=$09 (zero 17s hang!)
    a.op(0x8B); a.imm8(0xA9, 0x7E); a.op(0x48); a.op(0xAB)
    a.long24(0x22, 0x00F606)
    a.op(0xAB)
    a.label("schm_ret")
    a.op(0x60)

    a.label("sub_cb_tick")
    # Only touch OAM slots 96..111 ($0380..$03BF) when Cyber-Buster is active (preserves stock SMW sprites!)
    a.abs16(0xAD, CB_STATE); a.rel8(0xD0, "cbt_clr_go")
    a.op(0x60)
    a.label("cbt_clr_go")
    # Clear 16 OAM slots ($0380..$03BF -> Y=$F0) & PACKED High-OAM ($0418..$041B -> 0 = 8x8, zero 1-frame lag!)
    a.imm8(0xA2, 60); a.imm8(0xA9, 0xF0)
    a.label("cbt_clr_oam")
    a.long24(0x9F, 0x7E0381)
    a.op(0xCA); a.op(0xCA); a.op(0xCA); a.op(0xCA); a.rel8(0x10, "cbt_clr_oam")
    a.imm8(0xA2, 3); a.imm8(0xA9, 0x00)
    a.label("cbt_clr_hi2")
    a.long24(0x9F, 0x7E0418); a.op(0xCA); a.rel8(0x10, "cbt_clr_hi2")

    a.abs16(0xAD, CB_STATE)
    a.imm8(0xC9, 0x02); a.rel8(0xF0, "cbt_do_exp")
    a.rel16(0x82, "cbt_active")
    a.label("cbt_do_exp")

    # --- STATE 2: 40-FRAME DUAL-RING 16-ORB MEGA-MAN EXPLOSION (outer r=2t, inner r=t)! ---
    a.abs16(0xEE, CB_TIMER); a.abs16(0xAD, CB_TIMER)
    a.imm8(0xC9, 40); a.rel8(0x90, "cbt_exp_draw")
    a.abs16(0x9C, CB_STATE); a.op(0x60)
    a.label("cbt_exp_draw")
    a.imm8(0xC2, 0x20)
    a.abs16(0xAD, CB_X_LO); a.op(0x38); a.imm8(0xE5, 0x1A)
    a.imm16(0xC9, 240); a.rel8(0x90, "cbt_exp_ok")
    a.imm8(0xE2, 0x20); a.op(0x60)
    a.label("cbt_exp_ok")
    a.imm8(0xE2, 0x20); a.op(0x18); a.imm8(0x69, 12); a.abs16(0x8D, 0xB0CD)
    a.abs16(0xAD, CB_Y_LO); a.op(0x38); a.imm8(0xE5, 0x1C); a.op(0x18); a.imm8(0x69, 12); a.abs16(0x8D, 0xB0CE)
    a.imm8(0xA9, 0x3D); a.abs16(0x8D, 0xB0CB)
    a.imm8(0xA2, 0x00)
    a.abs16(0xAD, CB_TIMER); a.op(0x0A); a.abs16(0x8D, 0xB0CA)       # Outer ring: r = timer * 2
    a.abs16(0x20, "cbt_ring8")
    a.abs16(0xAD, CB_TIMER); a.abs16(0x8D, 0xB0CA)                   # Inner ring: r = timer
    a.label("cbt_ring8")
    a.abs16(0x9C, 0xB0CF)
    a.label("cbt_orb_lp")
    a.op(0xDA); a.abs16(0xAE, 0xB0CF)
    a.long24(0xBF, "tbl_cb_dx"); a.op(0xA8); a.abs16(0xAD, 0xB0CD); a.abs16(0x20, "sub_cb_ofs"); a.abs16(0x8D, 0xB0C8)
    a.long24(0xBF, "tbl_cb_dy"); a.op(0xA8); a.abs16(0xAD, 0xB0CE); a.abs16(0x20, "sub_cb_ofs"); a.abs16(0x8D, 0xB0C9)
    a.op(0xFA); a.imm8(0xA9, 0xFF); a.abs16(0x20, "sub_cb_oam")
    a.abs16(0xEE, 0xB0CF); a.abs16(0xAD, 0xB0CF); a.imm8(0xC9, 8); a.rel8(0xD0, "cbt_orb_lp")
    a.op(0x60)

    # --- STATE 1: ACTIVE 32x32 CYBER-BUSTER v4 MEGA-BOSS ---
    a.label("cbt_active")
    a.abs16(0xEE, CB_TIMER)
    a.abs16(0xAD, CB_INVULN); a.rel8(0xF0, "cbt_no_inv")
    a.abs16(0xCE, CB_INVULN)
    a.label("cbt_no_inv")

    # Face Mario
    a.imm8(0xC2, 0x20)
    a.imm8(0xA5, 0x94); a.op(0x38); a.abs16(0xED, CB_X_LO)
    a.imm8(0xE2, 0x20); a.imm8(0xA9, 0x00); a.rel8(0x90, "cbt_f_st"); a.op(0x1A)
    a.label("cbt_f_st"); a.abs16(0x8D, CB_DIR)

    # Active Arena Patrol + Grounded High-Speed Dash-Slide (+/-3 px/f when (timer & $38)==$08 & grounded!) + Phase-2 Enrage!
    a.imm8(0xA0, 1)
    a.abs16(0xAD, CB_Y_LO); a.imm8(0xC9, 0x60); a.rel8(0xD0, "cbt_no_dash")
    a.abs16(0xAD, CB_TIMER); a.imm8(0x29, 0x38); a.imm8(0xC9, 0x08); a.rel8(0xD0, "cbt_no_dash")
    a.imm8(0xA0, 3); a.rel8(0x80, "cbt_mv_go")                       # Grounded 3 px/f Dash-Slide burst!
    a.label("cbt_no_dash")
    a.abs16(0xAD, CB_HP); a.imm8(0xC9, 4); a.rel8(0xB0, "cbt_p1_chk")
    a.op(0xC8); a.rel8(0x80, "cbt_mv_go")                            # Phase 2: 2 px/f patrol every frame!
    a.label("cbt_p1_chk")
    a.abs16(0xAD, CB_TIMER); a.op(0x4A); a.rel8(0xB0, "cbt_hop")
    a.label("cbt_mv_go")
    a.op(0x98); a.abs16(0x8D, 0xB0C8)
    a.abs16(0xAD, CB_X_LO)
    a.abs16(0xAE, CB_DIR); a.rel8(0xD0, "cbt_mv_r")
    a.imm8(0xC9, 0x1C); a.rel8(0x90, "cbt_hop")
    a.op(0x38); a.abs16(0xED, 0xB0C8); a.rel8(0x80, "cbt_mv_st")
    a.label("cbt_mv_r")
    a.imm8(0xC9, 0x98); a.rel8(0xB0, "cbt_hop")
    a.op(0x18); a.abs16(0x6D, 0xB0C8)
    a.label("cbt_mv_st"); a.abs16(0x8D, CB_X_LO)

    # Hop physics (32px tall -> feet at $0180 => top at $0160; leap vy=-6 at t=32 mod 64 -> grounded t=0..31, airborne t=32..83!)
    a.label("cbt_hop")
    a.abs16(0xAD, CB_Y_LO); a.op(0x18); a.abs16(0x6D, CB_VY); a.abs16(0x8D, CB_Y_LO)
    a.imm8(0xC9, 0x60); a.rel8(0x90, "cbt_in_air")
    a.imm8(0xA9, 0x60); a.abs16(0x8D, CB_Y_LO); a.abs16(0x9C, CB_VY)
    a.imm8(0xA9, 0x3F); a.abs16(0xAE, CB_HP); a.imm8(0xE0, 4); a.rel8(0xB0, "cbt_jm")
    a.imm8(0xA9, 0x1F)
    a.label("cbt_jm")
    a.abs16(0x2D, CB_TIMER); a.imm8(0xC9, 0x18); a.rel8(0xD0, "cbt_fire")  # Jump at t=24 -> t=16 grounded shot, t=32/48 diagonal!
    a.imm8(0xA9, 0xFA); a.abs16(0x8D, CB_VY); a.rel8(0x80, "cbt_fire")
    a.label("cbt_in_air")
    a.abs16(0xAD, CB_TIMER); a.imm8(0x29, 0x03); a.rel8(0xD0, "cbt_fire")
    a.abs16(0xEE, CB_VY)

    # Fire 3-shot Plasma Buster burst (timers 0, 16, 32 mod 128; P2 ENRAGED mod 64!)
    a.label("cbt_fire")
    a.imm8(0xA9, 0x7F); a.abs16(0xAE, CB_HP); a.imm8(0xE0, 4); a.rel8(0xB0, "cbt_fm")
    a.imm8(0xA9, 0x3F)
    a.label("cbt_fm")
    a.abs16(0x2D, CB_TIMER)
    a.op(0x48); a.imm8(0x29, 0x0F); a.rel8(0xF0, "cbt_f_ok")
    a.op(0x68); a.rel8(0x80, "cbt_upd_shots")
    a.label("cbt_f_ok")
    a.op(0x68); a.op(0x4A); a.op(0x4A); a.op(0x38); a.imm8(0xE9, 4)   # t=16->0, t=32->4, t=48->8!
    a.imm8(0xC9, 12); a.rel8(0xB0, "cbt_upd_shots"); a.op(0xAA)       # X = 0, 4, or 8!
    a.label("cbt_spawn_s")
    a.abs16(0xAD, CB_DIR); a.op(0x1A)
    a.abs16(0xAC, CB_Y_LO); a.imm8(0xC0, 0x5C); a.rel8(0xB0, "cbt_sh_fl")
    a.imm8(0x09, 0x80)                                               # Airborne -> Diagonal Jump-Shot ($80)!
    a.label("cbt_sh_fl")
    a.abs16(0x9D, CB_SHOTS)
    a.abs16(0xAD, CB_X_LO); a.abs16(0x9D, CB_SHOTS + 1)
    a.abs16(0xAD, CB_X_HI); a.abs16(0x9D, CB_SHOTS + 2)
    a.abs16(0xAD, CB_Y_LO); a.op(0x18); a.imm8(0x69, 15); a.abs16(0x9D, CB_SHOTS + 3)
    a.imm8(0xA9, 0x06); a.long24(0x8F, 0x7E1DFC)

    # Update & draw 3 Plasma Buster shots (horizontal +/-3 px/f OR diagonal Jump-Shot vy=+2 px/f!)
    a.label("cbt_upd_shots")
    a.imm8(0xA9, 0x3D); a.abs16(0x8D, 0xB0CB)
    a.imm8(0xA2, 0x10); a.abs16(0x9C, 0xB0CF)
    a.label("cbt_sh_lp")
    a.op(0xDA); a.abs16(0xAE, 0xB0CF)
    a.abs16(0xBD, CB_SHOTS); a.rel8(0xD0, "cbt_sh_go")
    a.rel16(0x82, "cbt_sh_nx")
    a.label("cbt_sh_go")
    a.rel8(0x10, "cbt_sh_nod")                                       # Bit 7 set -> diagonal vy=+2!
    a.abs16(0xBD, CB_SHOTS + 3); a.op(0x18); a.imm8(0x69, 2); a.abs16(0x9D, CB_SHOTS + 3)
    a.abs16(0xBD, CB_SHOTS)
    a.label("cbt_sh_nod")
    a.op(0x4A); a.imm8(0xC2, 0x20); a.abs16(0xBD, CB_SHOTS + 1)            # Carry=1 if dir==1 (left), 0 if dir==2 (right)!
    a.rel8(0x90, "cbt_sh_r")
    a.imm16(0xE9, 3); a.rel8(0x80, "cbt_sh_mv")                            # C already 1 -> SBC #3!
    a.label("cbt_sh_r")
    a.imm16(0x69, 3)                                                       # C already 0 -> ADC #3!
    a.label("cbt_sh_mv")
    a.abs16(0x9D, CB_SHOTS + 1)
    a.op(0x38); a.imm8(0xE5, 0x1A); a.imm16(0xC9, 248); a.rel8(0x90, "cbt_sh_vis")
    a.imm8(0xE2, 0x20); a.abs16(0x9E, CB_SHOTS); a.rel8(0x80, "cbt_sh_nx")
    a.label("cbt_sh_vis")
    a.imm8(0xE2, 0x20); a.abs16(0x8D, 0xB0C8)
    a.abs16(0xBD, CB_SHOTS + 3); a.op(0x38); a.imm8(0xE5, 0x1C); a.abs16(0x8D, 0xB0C9)
    a.imm8(0xC9, 224); a.rel8(0x90, "cbt_sh_hb")
    a.abs16(0x9E, CB_SHOTS); a.rel8(0x80, "cbt_sh_nx")               # Despawn diagonal shot at bottom edge (no Y-wrap!)
    a.label("cbt_sh_hb")
    # Shot <-> Mario hitbox
    a.imm8(0xC2, 0x20)
    a.imm8(0xA5, 0x94); a.op(0x38); a.abs16(0xFD, CB_SHOTS + 1)
    a.op(0x18); a.imm16(0x69, 12); a.imm16(0xC9, 24); a.rel8(0xB0, "cbt_sh_draw")
    a.imm8(0xE2, 0x20)
    a.imm8(0xA5, 0x97); a.imm8(0xC9, 0x01); a.rel8(0xD0, "cbt_sh_draw8")
    a.imm8(0xA5, 0x96); a.op(0x38); a.abs16(0xFD, CB_SHOTS + 3)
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

    # Mario <-> 32x32 Cyber-Buster v4 Stomp / Damage Hitbox (stomp ONLY when Mario is above helmet!)
    a.imm8(0xC2, 0x20)
    a.imm8(0xA5, 0x94); a.op(0x38); a.abs16(0xED, CB_X_LO)
    a.op(0x18); a.imm16(0x69, 10); a.imm16(0xC9, 38); a.rel8(0xB0, "cbt_draw_body")
    a.imm8(0xA5, 0x96); a.op(0x38); a.abs16(0xED, CB_Y_LO)
    a.op(0x18); a.imm16(0x69, 28); a.imm16(0xC9, 48); a.rel8(0xB0, "cbt_draw_body")
    a.imm8(0xE2, 0x20)                                                # A in 0..47 -> 8-bit safe!
    a.imm8(0xC9, 20); a.rel8(0x90, "cbt_do_stomp")                    # mario_y - cb_y in [-28..-9] -> clean stomp!
    a.imm8(0xC9, 28); a.rel8(0xB0, "cbt_hurt_m")                      # mario_y >= cb_y -> underneath/side -> ALWAYS hurt!
    a.imm8(0xA5, 0x7D); a.rel8(0xF0, "cbt_hurt_m"); a.rel8(0x30, "cbt_hurt_m")
    a.label("cbt_do_stomp")
    a.imm8(0xA9, 0xC0); a.imm8(0x85, 0x7D)
    a.abs16(0xAD, CB_INVULN); a.rel8(0xD0, "cbt_draw_body8")
    a.imm8(0xA9, 28); a.abs16(0x8D, CB_INVULN)
    a.imm8(0xA9, 0x02); a.long24(0x8F, 0x7E1DF9)
    a.abs16(0xCE, CB_HP); a.rel8(0xD0, "cbt_draw_body8")
    a.imm8(0xA9, 0x02); a.abs16(0x8D, CB_STATE); a.abs16(0x9C, CB_TIMER)
    a.imm8(0xA9, 0x29); a.long24(0x8F, 0x7E1DFC); a.op(0x60)

    a.label("cbt_hurt_m")
    a.abs16(0xAD, CB_INVULN); a.rel8(0xD0, "cbt_draw_body8")
    a.abs16(0x20, "sub_cb_hurt_mario")

    # 6-Segment Vertical Mega-Man Boss HP Bar (drawn BEFORE hit-flash early-RTS so HP bar NEVER blinks out!)
    a.label("cbt_draw_body")
    a.imm8(0xE2, 0x20)
    a.label("cbt_draw_body8")
    a.abs16(0xAD, CB_HP); a.rel8(0xF0, "cbt_hp_done")
    a.op(0xA8)
    a.imm8(0xA9, 236); a.abs16(0x8D, 0xB0C8)
    a.imm8(0xA9, 80); a.abs16(0x8D, 0xB0C9)
    a.imm8(0xA9, 0x3D); a.abs16(0x8D, 0xB0CB)
    a.imm8(0xA2, 0x20)
    a.label("cbt_hp_lp")
    a.imm8(0xA9, 0xFF); a.abs16(0x20, "sub_cb_oam")
    a.abs16(0xAD, 0xB0C9); a.op(0x38); a.imm8(0xE9, 8); a.abs16(0x8D, 0xB0C9)
    a.op(0x88); a.rel8(0xD0, "cbt_hp_lp")
    a.label("cbt_hp_done")

    # 4x Native SNES 16x16 OAM renderer with tear-free grounded stride bob!
    a.abs16(0xAD, CB_INVULN); a.imm8(0x29, 0x04); a.rel8(0xF0, "cbt_vis_chk")
    a.op(0x60)
    a.label("cbt_vis_chk")
    a.imm8(0xC2, 0x20)
    a.abs16(0xAD, CB_X_LO); a.op(0x38); a.imm8(0xE5, 0x1A)
    a.imm16(0xC9, 224); a.rel8(0x90, "cbt_do_draw")
    a.imm8(0xE2, 0x20); a.op(0x60)
    a.label("cbt_do_draw")
    a.imm8(0xE2, 0x20); a.abs16(0x8D, 0xB0CD)
    a.abs16(0xAD, CB_Y_LO); a.op(0x38); a.imm8(0xE5, 0x1C); a.abs16(0x8D, 0xB0CE)
    a.imm8(0xC9, 200); a.rel8(0x90, "cbt_y_ok")
    a.op(0x60)
    a.label("cbt_y_ok")
    a.imm8(0xA9, 0xAA); a.long24(0x8F, 0x7E0418)            # Packed High-OAM: slots 96..99 = 16x16 (zero 1-frame lag!)
    a.imm8(0xA9, 0x3D); a.abs16(0xAE, CB_DIR); a.rel8(0xF0, "cbt_at_s")
    a.imm8(0xA9, 0x7D)
    a.label("cbt_at_s"); a.abs16(0x8D, 0xB0CB)
    a.imm8(0xA2, 0x00); a.abs16(0x9C, 0xB0CF)
    a.label("cbt_b_lp")
    a.op(0xDA); a.abs16(0xAE, 0xB0CF)
    a.long24(0xBF, "tbl_cb_ox_l")
    a.abs16(0xAC, CB_DIR); a.rel8(0xF0, "cbt_ox_s")
    a.imm8(0x49, 0x10)
    a.label("cbt_ox_s")
    a.op(0x18); a.abs16(0x6D, 0xB0CD); a.abs16(0x8D, 0xB0C8)
    a.long24(0xBF, "tbl_cb_oy"); a.op(0x18); a.abs16(0x6D, 0xB0CE); a.abs16(0x8D, 0xB0C9)
    # Clean 1-px grounded stride bob on lower quads (preserves Plasma Cannon & torso 100% intact!)
    a.imm8(0xE0, 2); a.rel8(0x90, "cbt_no_st")
    a.abs16(0xAD, CB_Y_LO); a.imm8(0xC9, 0x60); a.rel8(0xD0, "cbt_no_st")
    a.abs16(0xAD, CB_TIMER); a.imm8(0x29, 0x08); a.rel8(0xF0, "cbt_no_st")
    a.abs16(0xCE, 0xB0C9)
    a.label("cbt_no_st")
    a.op(0x8A); a.op(0x0A); a.op(0x18); a.imm8(0x69, 0xE0)
    a.op(0xFA); a.abs16(0x20, "sub_cb_oam")
    a.abs16(0xEE, 0xB0CF); a.abs16(0xAD, 0xB0CF); a.imm8(0xC9, 4); a.rel8(0xD0, "cbt_b_lp")
    a.op(0x60)
