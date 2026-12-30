# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""100% Original Clean-Room 'Cyber-Buster' Easter Egg Boss (65C816 SNES OAM + AI).

Inspired by classic 16-bit blue cyber-hero boss duels — zero copyrighted Capcom or
Nintendo sprites. All 10 OBJ tiles ($F6..$FF) are hand-authored 2bpp pixel art
expanded to SNES 4bpp directly into OBJ VRAM ($7F60..$7FFF) during VBlank on
frame 1 of GM $14, using SMW's stock blue/cyan/yellow OBJ palette (palette 5).

Gameplay behavior (runs at 60 FPS inside gm14_stream_hook):
  - Spawns randomly as 1 of the 4 12-screen bosses on a solid neural arena.
  - Faces Mario (dynamic OAM H-flip), hops periodically with gravity, and fires
    3-shot glowing Plasma Buster bursts.
  - 5 HP: stomping Cyber-Buster bounces Mario ($7D=$C0), plays stomp SFX, and
    flashes invulnerable for 28 frames; side/shot hits hurt Mario via SMW's
    native hurt/death state ($1497/$0019/$0071).
  - On HP == 0: plays boss-defeat fanfare SFX ($1DFC=$29) and animates a 40-frame
    8-way radially expanding energy-orb explosion in SNES OAM!
"""

from __future__ import annotations

# WRAM state block for Cyber-Buster Boss ($7F:B0B0..$7F:B0CF = 32 B, zero conflict!)
CB_STATE = 0xB0B0       # 0=inactive, 1=active, 2=exploding (8-way orbs)
CB_HP = 0xB0B1          # 5 -> 0
CB_X_LO = 0xB0B2        # 16-bit world X
CB_X_HI = 0xB0B3
CB_Y_LO = 0xB0B4        # 16-bit world Y (feet at floor = $0180, top = $0170)
CB_Y_HI = 0xB0B5
CB_VY = 0xB0B6          # signed 8-bit vertical velocity
CB_TIMER = 0xB0B7       # AI / explosion frame counter
CB_INVULN = 0xB0B8      # hit flash timer (28 -> 0)
CB_DIR = 0xB0B9         # 0=facing left (towards Mario on left), 1=facing right
CB_CHR_DONE = 0xB0BA    # 1 once 4bpp tiles $F6..$FF are uploaded to OBJ VRAM
# 3 Plasma Buster shots (4 B each: active/dir, x_lo, x_hi, y_lo -> 12 B at $B0BC..$B0C7)
CB_SHOTS = 0xB0BC       # 3 slots x 4 bytes: +0=dir(0=off,1=left,2=right), +1=x_lo, +2=x_hi, +3=y_lo

# 100% original 16x16 Cyber-Buster pixel art ('.'=0 transp, '1'=1 dark/outline, '2'=2 cyan/blue, '3'=3 highlight/visor)
_STAND_ART = [
    ".....111111.....",
    "....12222221....",
    "...1223333221...",
    "...1233333321...",
    "...1213113121...",
    "...1233333321...",
    "....11222211....",
    "..112233332211..",
    ".12222222222221.",
    "1332223333222221",
    "133222222222211.",
    ".111222222221...",
    "...1222112221...",
    "...1221..1221...",
    "..12221..12221..",
    "..11111..11111..",
]

_JUMP_ART = [
    ".....111111.....",
    "....12222221....",
    "...1223333221...",
    "...1233333321...",
    "...1213113121...",
    "...1233333321...",
    "..11112222111...",
    ".1332233332221..",
    "133322222222221.",
    ".1112233332221..",
    "...1222222221...",
    "..12221..12221..",
    ".12221....12221.",
    ".1111......1111.",
    "................",
    "................",
]

_SHOT_ART = [
    "..1111..",
    ".133331.",
    "13333331",
    "13322331",
    "13322331",
    "13333331",
    ".133331.",
    "..1111..",
]

_ORB_ART = [
    "..1111..",
    ".123321.",
    "12333321",
    "13311331",
    "13311331",
    "12333321",
    ".123321.",
    "..1111..",
]


def _encode_2bpp_tile(rows: list[str], x0: int, y0: int) -> bytes:
    """Encode an 8x8 sub-tile into 16 B SNES 2bpp (expanded to 32 B 4bpp on VRAM upload)."""
    out = bytearray()
    for r in range(8):
        p0 = 0
        p1 = 0
        line = rows[y0 + r]
        for c in range(8):
            ch = line[x0 + c]
            v = 0 if ch == "." else int(ch)
            bit = 7 - c
            if v & 1:
                p0 |= 1 << bit
            if v & 2:
                p1 |= 1 << bit
        out.append(p0)
        out.append(p1)
    return bytes(out)


def build_cyber_buster_chr_2bpp() -> bytes:
    """Return 160 B (10 x 16 B 2bpp tiles) for OBJ tiles $F6..$FF."""
    tiles = bytearray()
    for art in (_STAND_ART, _JUMP_ART):
        for ty in (0, 8):
            for tx in (0, 8):
                tiles.extend(_encode_2bpp_tile(art, tx, ty))
    tiles.extend(_encode_2bpp_tile(_SHOT_ART, 0, 0))
    tiles.extend(_encode_2bpp_tile(_ORB_ART, 0, 0))
    assert len(tiles) == 160
    return bytes(tiles)


def emit_cyber_buster_upload_65816(a) -> None:
    """Emit sub_cb_upload_chr: expands 160 B 2bpp -> 320 B 4bpp into OBJ VRAM $7F60..$7FFF during VBlank.

    Precondition: DBR=$7F, SEP #$30 (8-bit A/X/Y). Preserves DBR=$7F, D=$0000.
    """
    a.label("sub_cb_upload_chr")
    a.abs16(0xAD, CB_CHR_DONE); a.rel8(0xF0, "cbu_go")
    a.op(0x60)
    a.label("cbu_go")
    a.abs16(0xEE, CB_CHR_DONE)
    a.op(0x8B); a.imm8(0xA9, 0x00); a.op(0x48); a.op(0xAB)  # PHB; DBR=$00
    a.op(0x0B); a.imm16(0xF4, 0x2100); a.op(0x2B)           # PHD; D=$2100
    # Wait for VBlank ($4212 bit 7 == 1) so VRAM writes are 100% real-SNES safe without skipping NMI!
    a.label("cbu_vbl")
    a.abs16(0x2C, 0x4212); a.rel8(0x10, "cbu_vbl")
    a.imm8(0xA9, 0x80); a.imm8(0x85, 0x15)                  # VMAIN = +1 after $2119
    a.imm8(0xA9, 0x60); a.imm8(0x85, 0x16)                  # VMADDL = $60 -> VRAM $7F60 (OBJ tile $F6!)
    a.imm8(0xA9, 0x7F); a.imm8(0x85, 0x17)                  # VMADDH = $7F
    a.imm8(0xA2, 0x00)                                      # X = byte offset in tbl_cb_chr (0..159)
    a.label("cbu_tile_lp")
    a.imm8(0xA0, 0x08)                                      # 8 rows of bitplanes 0 & 1
    a.label("cbu_bp01")
    a.long24(0xBF, "tbl_cb_chr"); a.imm8(0x85, 0x18); a.op(0xE8)
    a.long24(0xBF, "tbl_cb_chr"); a.imm8(0x85, 0x19); a.op(0xE8)
    a.op(0x88); a.rel8(0xD0, "cbu_bp01")
    a.imm8(0xA0, 0x08)                                      # 8 rows of bitplanes 2 & 3 = 0 (colors 0..3)
    a.label("cbu_bp23")
    a.imm8(0x64, 0x18); a.imm8(0x64, 0x19)
    a.op(0x88); a.rel8(0xD0, "cbu_bp23")
    a.imm8(0xE0, 160); a.rel8(0xD0, "cbu_tile_lp")
    a.op(0x2B); a.op(0xAB); a.op(0x60)                      # PLD; PLB; RTS


def emit_cyber_buster_ai_65816(a) -> None:
    """Emit compact sub_cb_tick: 60-FPS Cyber-Buster Boss AI, collision, 3-shot Plasma Buster & 8-way OAM.

    Precondition: DBR=$7F, SEP #$30 (8-bit A/X/Y).
    Writes OAM directly to $7E:0380..$7E:03BF (slots 96..111) + high table $7E:0418..$7E:041B.
    """
    # Shared OAM emitter helper: writes ($B0C8=X, $B0C9=Y, A=tile, $B0CB=attr) into $7E:0380+X; X += 4!
    a.label("sub_cb_oam")
    a.long24(0x9F, 0x7E0382)                                        # tile
    a.abs16(0xAD, 0xB0C8); a.long24(0x9F, 0x7E0380)                 # X
    a.abs16(0xAD, 0xB0C9); a.long24(0x9F, 0x7E0381)                 # Y
    a.abs16(0xAD, 0xB0CB); a.long24(0x9F, 0x7E0383)                 # attr
    a.op(0xE8); a.op(0xE8); a.op(0xE8); a.op(0xE8); a.op(0x60)

    # Helper: A = base + sign_dir * ($B0CA) where Y = sign byte (0, 1, 255)
    a.label("sub_cb_ofs")
    a.op(0x98); a.rel8(0xF0, "sco_0"); a.rel8(0x30, "sco_m")
    a.abs16(0xAD, 0xB0CC); a.op(0x18); a.abs16(0x6D, 0xB0CA); a.op(0x60)
    a.label("sco_m")
    a.abs16(0xAD, 0xB0CC); a.op(0x38); a.abs16(0xED, 0xB0CA); a.op(0x60)
    a.label("sco_0")
    a.abs16(0xAD, 0xB0CC); a.op(0x60)

    # Helper: hurt Mario via native SMW damage/death state ($1497 / $0019 / $0071)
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
    # Hide our 16 OAM slots ($0380..$03BF -> Y=$F0) & clear high OAM ($0418..$041B = 0)
    a.imm8(0xA2, 0x00); a.imm8(0xA9, 0xF0)
    a.label("cbt_clr_oam")
    a.long24(0x9F, 0x7E0381)
    a.op(0xE8); a.op(0xE8); a.op(0xE8); a.op(0xE8)
    a.imm8(0xE0, 64); a.rel8(0xD0, "cbt_clr_oam")
    a.imm8(0xA2, 3); a.imm8(0xA9, 0x00)
    a.label("cbt_clr_hi")
    a.long24(0x9F, 0x7E0418); a.op(0xCA); a.rel8(0x10, "cbt_clr_hi")

    a.abs16(0xAD, CB_STATE); a.rel8(0xD0, "cbt_run")
    a.op(0x60)

    a.label("cbt_run")
    a.imm8(0xC9, 0x02); a.rel8(0xD0, "cbt_active")

    # --- STATE 2: 40-frame iconic 8-way expanding energy-orb explosion! ---
    a.abs16(0xEE, CB_TIMER); a.abs16(0xAD, CB_TIMER)
    a.imm8(0xC9, 40); a.rel8(0x90, "cbt_exp_draw")
    a.abs16(0x9C, CB_STATE); a.op(0x60)
    a.label("cbt_exp_draw")
    a.imm8(0xC2, 0x20)
    a.abs16(0xAD, CB_X_LO); a.op(0x38); a.long24(0xEF, 0x7E001A)
    a.imm16(0xC9, 240); a.rel8(0x90, "cbt_exp_ok")
    a.imm8(0xE2, 0x20); a.op(0x60)
    a.label("cbt_exp_ok")
    a.imm8(0xE2, 0x20); a.abs16(0x8D, 0xB0CD)                       # center sx
    a.abs16(0xAD, CB_Y_LO); a.op(0x38); a.long24(0xEF, 0x7E001C); a.abs16(0x8D, 0xB0CE)  # center sy
    a.abs16(0xAD, CB_TIMER); a.op(0x0A); a.abs16(0x8D, 0xB0CA)      # r = timer * 2
    a.imm8(0xA9, 0x3B); a.abs16(0x8D, 0xB0CB)                       # attr
    a.imm8(0xA2, 0x00); a.abs16(0x9C, 0xB0CF)                       # X=OAM_off, $B0CF=orb_idx (0..7)
    a.label("cbt_orb_lp")
    a.op(0xDA); a.abs16(0xAE, 0xB0CF)
    a.abs16(0xAD, 0xB0CD); a.abs16(0x8D, 0xB0CC)
    a.long24(0xBF, "tbl_cb_dx"); a.op(0xA8); a.abs16(0x20, "sub_cb_ofs"); a.abs16(0x8D, 0xB0C8)
    a.abs16(0xAD, 0xB0CE); a.abs16(0x8D, 0xB0CC)
    a.long24(0xBF, "tbl_cb_dy"); a.op(0xA8); a.abs16(0x20, "sub_cb_ofs"); a.abs16(0x8D, 0xB0C9)
    a.op(0xFA); a.imm8(0xA9, 0xFF); a.abs16(0x20, "sub_cb_oam")
    a.abs16(0xEE, 0xB0CF); a.abs16(0xAD, 0xB0CF); a.imm8(0xC9, 8); a.rel8(0xD0, "cbt_orb_lp")
    a.op(0x60)

    # --- STATE 1: ACTIVE CYBER-BUSTER BOSS ---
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

    # Hop physics (y=$0170 ground; leap vy=-5 every 64 frames!)
    a.abs16(0xAD, CB_Y_LO); a.op(0x18); a.abs16(0x6D, CB_VY); a.abs16(0x8D, CB_Y_LO)
    a.imm8(0xC9, 0x70); a.rel8(0x90, "cbt_in_air")
    a.imm8(0xA9, 0x70); a.abs16(0x8D, CB_Y_LO); a.abs16(0x9C, CB_VY)
    a.abs16(0xAD, CB_TIMER); a.imm8(0x29, 0x3F); a.rel8(0xD0, "cbt_fire")
    a.imm8(0xA9, 0xFB); a.abs16(0x8D, CB_VY); a.rel8(0x80, "cbt_fire")
    a.label("cbt_in_air")
    a.abs16(0xAD, CB_TIMER); a.imm8(0x29, 0x03); a.rel8(0xD0, "cbt_fire")
    a.abs16(0xEE, CB_VY)

    # Fire 3-shot Plasma Buster burst (timers 16, 30, 44 mod 128)
    a.label("cbt_fire")
    a.abs16(0xAD, CB_TIMER); a.imm8(0x29, 0x7F)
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
    a.abs16(0xAD, CB_Y_LO); a.op(0x18); a.imm8(0x69, 6); a.abs16(0x9D, CB_SHOTS + 3)
    a.imm8(0xA9, 0x06); a.long24(0x8F, 0x7E1DFC)

    # Update & draw 3 Plasma Buster shots (OAM slots 100..102 = $0390..$039B)
    a.label("cbt_upd_shots")
    a.imm8(0xA9, 0x3B); a.abs16(0x8D, 0xB0CB)
    a.imm8(0xA2, 0x10); a.abs16(0x9C, 0xB0CF)                       # X=OAM_off, $B0CF=shot_off (0,4,8)
    a.label("cbt_sh_lp")
    a.op(0xDA); a.abs16(0xAE, 0xB0CF)
    a.abs16(0xBD, CB_SHOTS); a.rel8(0xF0, "cbt_sh_nx")
    a.imm8(0xC9, 0x01); a.rel8(0xD0, "cbt_sh_r")
    a.imm8(0xC2, 0x20); a.abs16(0xBD, CB_SHOTS + 1); a.op(0x38); a.imm16(0xE9, 2); a.rel8(0x80, "cbt_sh_mv")
    a.label("cbt_sh_r")
    a.imm8(0xC2, 0x20); a.abs16(0xBD, CB_SHOTS + 1); a.op(0x18); a.imm16(0x69, 2)
    a.label("cbt_sh_mv")
    a.abs16(0x9D, CB_SHOTS + 1)
    a.op(0x38); a.long24(0xEF, 0x7E001A); a.imm16(0xC9, 248); a.rel8(0x90, "cbt_sh_vis")
    a.imm8(0xE2, 0x20); a.abs16(0x9E, CB_SHOTS); a.rel8(0x80, "cbt_sh_nx")
    a.label("cbt_sh_vis")
    a.imm8(0xE2, 0x20); a.abs16(0x8D, 0xB0C8)
    a.abs16(0xBD, CB_SHOTS + 3); a.op(0x38); a.long24(0xEF, 0x7E001C); a.abs16(0x8D, 0xB0C9)
    a.imm8(0xC9, 224); a.rel8(0xB0, "cbt_sh_nx")                    # Clip offscreen vertical wrap!
    # Check Plasma Shot <-> Mario hitbox (X within 12 px, Y within 10 px of body)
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

    # Mario <-> Cyber-Buster Stomp / Damage Hitbox
    a.imm8(0xC2, 0x20)
    a.long24(0xAF, 0x7E0094); a.op(0x38); a.abs16(0xED, CB_X_LO)
    a.op(0x18); a.imm16(0x69, 14); a.imm16(0xC9, 28); a.rel8(0xB0, "cbt_draw_body")
    a.long24(0xAF, 0x7E0096); a.op(0x38); a.abs16(0xED, CB_Y_LO)
    a.op(0x18); a.imm16(0x69, 24); a.imm16(0xC9, 36); a.rel8(0xB0, "cbt_draw_body")
    a.imm8(0xE2, 0x20)
    a.long24(0xAF, 0x7E007D); a.rel8(0xF0, "cbt_hurt_m"); a.rel8(0x30, "cbt_hurt_m")
    # STOMP!
    a.imm8(0xA9, 0xC0); a.long24(0x8F, 0x7E007D)
    a.abs16(0xAD, CB_INVULN); a.rel8(0xD0, "cbt_draw_body8")
    a.imm8(0xA9, 28); a.abs16(0x8D, CB_INVULN)
    a.imm8(0xA9, 0x02); a.long24(0x8F, 0x7E1DF9)
    a.abs16(0xCE, CB_HP); a.rel8(0xD0, "cbt_draw_body8")
    a.imm8(0xA9, 0x02); a.abs16(0x8D, CB_STATE); a.abs16(0x9C, CB_TIMER)
    a.imm8(0xA9, 0x29); a.long24(0x8F, 0x7E1DFC); a.op(0x60)

    a.label("cbt_hurt_m")
    a.abs16(0x20, "sub_cb_hurt_mario")

    # Rolled 4-tile 16x16 Cyber-Buster OAM renderer (slots 96..99 = $0380..$038F)
    a.label("cbt_draw_body")
    a.imm8(0xE2, 0x20)
    a.label("cbt_draw_body8")
    a.abs16(0xAD, CB_INVULN); a.imm8(0x29, 0x04); a.rel8(0xF0, "cbt_vis_chk")
    a.op(0x60)
    a.label("cbt_vis_chk")
    a.imm8(0xC2, 0x20)
    a.abs16(0xAD, CB_X_LO); a.op(0x38); a.long24(0xEF, 0x7E001A)
    a.imm16(0xC9, 240); a.rel8(0x90, "cbt_do_draw")
    a.imm8(0xE2, 0x20); a.op(0x60)
    a.label("cbt_do_draw")
    a.imm8(0xE2, 0x20); a.abs16(0x8D, 0xB0CD)                       # sx
    a.abs16(0xAD, CB_Y_LO); a.op(0x38); a.long24(0xEF, 0x7E001C); a.abs16(0x8D, 0xB0CE)  # sy
    a.imm8(0xC9, 224); a.rel8(0x90, "cbt_y_ok")
    a.op(0x60)
    a.label("cbt_y_ok")
    a.abs16(0xAD, CB_Y_LO); a.imm8(0xC9, 0x70); a.rel8(0xB0, "cbt_tb")
    a.imm8(0xA9, 0xFA); a.rel8(0x80, "cbt_tb_s")
    a.label("cbt_tb"); a.imm8(0xA9, 0xF6)
    a.label("cbt_tb_s"); a.abs16(0x8D, 0xB0CA)                      # base tile ($F6 or $FA)
    a.imm8(0xA9, 0x3B); a.abs16(0xAD, CB_DIR); a.rel8(0xF0, "cbt_at_s"); a.imm8(0xA9, 0x7B)
    a.label("cbt_at_s"); a.abs16(0x8D, 0xB0CB)                      # attr
    a.imm8(0xA2, 0x00); a.abs16(0x9C, 0xB0CF)                       # X=OAM_off (0..12), $B0CF=idx (0..3)
    a.label("cbt_b_lp")
    # ox = ((idx ^ dir) & 1) ? 8 : 0; oy = (idx & 2) ? 8 : 0
    a.abs16(0xAD, 0xB0CF); a.abs16(0x4D, CB_DIR); a.imm8(0x29, 0x01); a.rel8(0xF0, "cbt_bx0")
    a.imm8(0xA9, 8)
    a.label("cbt_bx0"); a.op(0x18); a.abs16(0x6D, 0xB0CD); a.abs16(0x8D, 0xB0C8)
    a.abs16(0xAD, 0xB0CF); a.imm8(0x29, 0x02); a.rel8(0xF0, "cbt_by0")
    a.imm8(0xA9, 8)
    a.label("cbt_by0"); a.op(0x18); a.abs16(0x6D, 0xB0CE); a.abs16(0x8D, 0xB0C9)
    a.abs16(0xAD, 0xB0CA); a.op(0x18); a.abs16(0x6D, 0xB0CF)
    a.abs16(0x20, "sub_cb_oam")
    a.abs16(0xEE, 0xB0CF); a.abs16(0xAD, 0xB0CF); a.imm8(0xC9, 4); a.rel8(0xD0, "cbt_b_lp")
    a.op(0x60)

    a.label("tbl_cb_dx"); a.raw([1, 1, 0, 255, 255, 255, 0, 1])
    a.label("tbl_cb_dy"); a.raw([0, 255, 255, 255, 0, 1, 1, 1])
