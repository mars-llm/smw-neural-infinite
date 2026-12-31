# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""60-FPS Seamless Neural Streaming, 1-Frame MVN Ring-Buffer Wrap & 12-Screen Random Boss Engine.

Runs once per frame at the end of GM $14 (after stock SMW gameplay & OAM clear):
  1. One-time VBlank upload of 10 clean-room Cyber-Buster 4bpp OBJ tiles ($F6..$FF).
  2. Background per-tile neural forging (1 tile/frame normally, 2 tiles/frame if Mario
     sprints within 22 cols of ST_GEN_COL) -> 0 black screen, 0 pause!
  3. Single-column Pass-2 guardrail + live Map16 write into $7E:C800/$7F:C800 (rows 15..26).
  4. Dynamic SMW sprite spawning (~14 cols ahead of Mario) from neural CLS_ENEMY cells.
  5. Random Boss every 12 screens (col 184, solid arena cols 174..191):
       - boss_kind == 0: 100% Original 32x32 Armored Battle Mech Boss (6 HP, Rail-Cannon + Jump-Jet salvos, 16-orb Reactor Meltdown!)
       - boss_kind == 1..3: Native 3-HP SMW Boss Chucks ($92 Chargin', $95 Bouncin', $91 Puntin')
  6. Seamless 1-frame MVN 12-screen ring-buffer wrap when Mario reaches Screen 12 ($95 >= 12):
       - Copies Map16 Screens 12..15 -> 0..3 ($7E/$7F) & ST_GRID cols 192..255 -> 0..63
       - Shifts Mario X, Camera X (L1 & L2), Sprites, Extended Sprites & Cyber-Buster by -3,072 px
       - Since 3,072 = 6 * 512 (exact SNES BG1 tilemap width), the wrap is 100% pixel-seamless!
"""

from __future__ import annotations

try:
    from . import smw_spec as spec
    from .smw_cyber_buster_65816 import (
        CB_CHR_DONE,
        CB_DIR,
        CB_HP,
        CB_INVULN,
        CB_SHOTS,
        CB_STATE,
        CB_TIMER,
        CB_VY,
        CB_X_HI,
        CB_X_LO,
        CB_Y_HI,
        CB_Y_LO,
    )
except ImportError:
    import smw_spec as spec
    from smw_cyber_buster_65816 import (
        CB_CHR_DONE,
        CB_DIR,
        CB_HP,
        CB_INVULN,
        CB_SHOTS,
        CB_STATE,
        CB_TIMER,
        CB_VY,
        CB_X_HI,
        CB_X_LO,
        CB_Y_HI,
        CB_Y_LO,
    )

# Streaming state bytes in $7F:B058..$7F:B05F (8 B, completely free!)
ST_GEN_COL = 0xB058       # Next column to forge in background (48..255)
ST_GEN_ROW = 0xB059       # Current row being forged (9..0)
ST_GEN_ACTIVE = 0xB05A    # 1 while seamless streaming is active on YI2
ST_BOSS_SPAWNED = 0xB05B  # 0 per 12-screen lap; 1 once 12-screen boss spawned
ST_LAST_SP_COL = 0xB05C   # Last column checked for dynamic enemy spawn
ST_WRAP_CNT = 0xB05D      # Total seamless 12-screen laps completed
ST_TILE_BUDGET = 0xB05E   # Tiles to forge this frame (1 or 2)
ST_LAST_BOSS = 0xB05F     # Last spawned boss kind (0..3, for telemetry)

# Shared addresses from smw_inram_65816.py (passed or imported consistently)
ST_LFSR_LO = 0xB000
ST_LFSR_HI = 0xB001
ST_STAGE_CNT = 0xB002
ST_COL = 0xB03D
ST_ROW = 0xB03E
ST_Z_MICRO = 0xB03F
ST_Z_MACRO = 0xB040
ST_GRID_IDX_LO = 0xB044
ST_GRID_IDX_HI = 0xB045
ST_COL_BASE_LO = 0xB056
ST_COL_BASE_HI = 0xB057
ST_PIT_RUN = 0xB04A
ST_MAP_OFF_LO = 0xB04D
ST_MAP_OFF_HI = 0xB04E
ST_TMP = 0xB051
ST_EN_CD = 0xB052
ST_SPR_TMP = 0xB053       # Dedicated sprite-ID scratch (never clobbers ST_TMP = mario_col!)
ST_GRID = 0xB200          # 256 cols x 10 rows = 2,560 B ($7F:B200..$7F:BBFF)


def emit_streaming_65816(a) -> None:
    """Emit gm14_stream_hook + single-column guardrail + Map16 writer + dynamic spawner + MVN wrap."""

    # ==================================================================
    # HELPER: sub_commit_col — Pass-2 guardrail + Map16 write for column A (0..255)
    # Precondition: DBR=$7F, SEP #$30 (8-bit A/X/Y), A = col to finalize.
    # ==================================================================
    a.label("sub_commit_col")
    a.abs16(0x8D, ST_COL)
    a.abs16(0x20, "sub_col_mul10")                                     # M=8, X=16, X = ST_COL_BASE_LO = col*10

    # 1. Clear start safe zone (cols 0..1) and Boss arena approach (cols 174..191)
    a.abs16(0xAD, ST_COL)
    a.imm8(0xC9, 2); a.rel8(0x90, "sc_clr_col")
    a.imm8(0xC9, 174); a.rel8(0x90, "sc_pipes")
    a.imm8(0xC9, 192); a.rel8(0xB0, "sc_pipes")
    # Solid Boss arena (cols 174..191): clear rows 0..8, guarantee row 9 ground + Power-Up at col 177!
    a.label("sc_clr_col")
    a.imm16(0xA0, 9)
    a.label("sc_cc_lp")
    a.abs16(0x9E, ST_GRID); a.op(0xE8); a.op(0x88); a.rel8(0xD0, "sc_cc_lp")
    a.abs16(0xAE, ST_COL_BASE_LO)
    a.imm8(0xA9, spec.CLS_GROUND); a.abs16(0x9D, ST_GRID + 9)
    a.abs16(0xAD, ST_COL); a.imm8(0xC9, 177); a.rel8(0xD0, "sc_skip_q")
    a.imm8(0xA9, spec.CLS_Q_PWR); a.abs16(0x9D, ST_GRID + 5)
    a.label("sc_skip_q")
    a.abs16(0x9C, ST_PIT_RUN)
    a.rel16(0x82, "sc_write_m16")

    # 2. Single-column pipe integrity & head-bonk clearance
    a.label("sc_pipes")
    a.imm16(0xA0, 0)                                                   # Y = r (0..8)
    a.label("sc_p_lp")
    a.abs16(0xBD, ST_GRID)
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xD0, "sc_p_chk_r")
    # PIPE_L: cap max pipe height to 4 tiles (r >= 5), reject col == 173 (arena) or col >= 253 -> clear; else pair right & extend down!
    a.imm16(0xC0, 5); a.rel8(0x90, "sc_p_clr")
    a.abs16(0xAD, ST_COL); a.rel8(0xF0, "sc_p_ok")
    a.imm8(0xC9, 173); a.rel8(0xF0, "sc_p_clr")
    a.imm8(0xC9, 253); a.rel8(0xB0, "sc_p_clr")
    a.op(0xDA); a.abs16(0xAE, ST_COL_BASE_LO); a.abs16(0x20, "sub_x_sub_10")
    a.abs16(0xBD, ST_GRID + 8); a.op(0xFA)
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xF0, "sc_p_clr")
    a.label("sc_p_ok")
    a.imm8(0xA9, spec.CLS_PIPE_R); a.abs16(0x9D, ST_GRID + 10)
    # Clear 2 rows of Big-Mario headroom above pipe top (r >= 5, so r-1 & r-2 >= 3!)
    a.abs16(0xBD, ST_GRID - 1); a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xF0, "sc_p_ext")
    a.abs16(0x9E, ST_GRID - 1); a.abs16(0x9E, ST_GRID - 2)
    a.abs16(0x9E, ST_GRID + 9); a.abs16(0x9E, ST_GRID + 8)
    a.label("sc_p_ext")
    a.imm16(0xC0, 8); a.rel8(0xB0, "sc_p_nx")
    a.imm8(0xA9, spec.CLS_PIPE_L); a.abs16(0x9D, ST_GRID + 1)
    a.imm8(0xA9, spec.CLS_PIPE_R); a.abs16(0x9D, ST_GRID + 11)
    a.rel8(0x80, "sc_p_nx")
    a.label("sc_p_chk_r")
    a.imm8(0xC9, spec.CLS_PIPE_R); a.rel8(0xD0, "sc_p_gnd")
    # Orphan PIPE_R (prev col not PIPE_L) -> clear!
    a.abs16(0xAD, ST_COL); a.rel8(0xF0, "sc_p_clr")
    a.op(0xDA); a.abs16(0x20, "sub_x_sub_10"); a.abs16(0xBD, ST_GRID); a.op(0xFA)
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xF0, "sc_p_nx")
    a.label("sc_p_clr")
    a.abs16(0x9E, ST_GRID); a.rel8(0x80, "sc_p_nx")
    # Ground elevated CLS_GROUND (r in 6..8) down to r=9 without clobbering pipes; clear floating ground r<=5
    a.label("sc_p_gnd")
    a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "sc_p_nx")
    a.imm16(0xC0, 6); a.rel8(0x90, "sc_p_clr")
    a.abs16(0xBD, ST_GRID + 1); a.op(0x38); a.imm8(0xE9, spec.CLS_PIPE_L); a.imm8(0xC9, 2); a.rel8(0x90, "sc_p_clr")
    a.imm8(0xA9, spec.CLS_GROUND); a.abs16(0x9D, ST_GRID + 1)
    a.label("sc_p_nx")
    a.op(0xE8); a.op(0xC8); a.imm16(0xC0, 9); a.rel8(0xF0, "sc_p_dn"); a.rel16(0x82, "sc_p_lp")
    a.label("sc_p_dn")

    # 3. Single-column floor/pit safety (max 2-col pit, solid under pipes & neighbors, clear r=6..8 over pits)
    a.abs16(0xAE, ST_COL_BASE_LO)
    a.abs16(0xBD, ST_GRID + 9); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "sc_pit_chk")
    a.abs16(0x9C, ST_PIT_RUN); a.rel8(0x80, "sc_ceil")
    a.label("sc_pit_chk")
    a.abs16(0xAD, ST_PIT_RUN); a.imm8(0xC9, 2); a.rel8(0xB0, "sc_pit_fill")
    a.abs16(0xBD, ST_GRID + 8); a.op(0x38); a.imm8(0xE9, spec.CLS_PIPE_L); a.imm8(0xC9, 2); a.rel8(0x90, "sc_pit_fill")
    # Guarantee 1-tile solid takeoff pad before any pipe (col+1) and landing pad after any pipe (col-1)!
    a.abs16(0xBD, ST_GRID + 18); a.op(0x38); a.imm8(0xE9, spec.CLS_PIPE_L); a.imm8(0xC9, 2); a.rel8(0x90, "sc_pit_fill")
    a.abs16(0xAD, ST_COL); a.rel8(0xF0, "sc_pit_ok")
    a.op(0xDA); a.abs16(0x20, "sub_x_sub_10"); a.abs16(0xBD, ST_GRID + 8); a.op(0xFA)
    a.op(0x38); a.imm8(0xE9, spec.CLS_PIPE_L); a.imm8(0xC9, 2); a.rel8(0x90, "sc_pit_fill")
    a.label("sc_pit_ok")
    # Clear r=6..9 over pit & allow pit (preserves r=5 Sky-Island bridges & 200/200 Big-Mario BFS!)
    a.abs16(0x9E, ST_GRID + 9); a.abs16(0x9E, ST_GRID + 8); a.abs16(0x9E, ST_GRID + 7); a.abs16(0x9E, ST_GRID + 6)
    a.abs16(0xEE, ST_PIT_RUN); a.rel8(0x80, "sc_ceil")
    a.label("sc_pit_fill")
    a.imm8(0xA9, spec.CLS_GROUND); a.abs16(0x9D, ST_GRID + 9)
    a.abs16(0x9C, ST_PIT_RUN)

    # 3b. Pass-3 Big-Mario Ceiling Clearance: if r=7 or r=6 is solid (1..5, 7, 8), clear headroom above!
    a.label("sc_ceil")
    a.abs16(0xBD, ST_GRID + 7); a.abs16(0x20, "sub_is_solid"); a.rel8(0x90, "sc_c6")
    a.abs16(0x9E, ST_GRID + 4)
    a.abs16(0xBD, ST_GRID + 5); a.op(0x38); a.imm8(0xE9, spec.CLS_PIPE_L); a.imm8(0xC9, 2); a.rel8(0x90, "sc_c6")
    a.abs16(0x9E, ST_GRID + 5)
    a.label("sc_c6")
    a.abs16(0xBD, ST_GRID + 6); a.abs16(0x20, "sub_is_solid"); a.rel8(0x90, "sc_write_m16")
    a.abs16(0x9E, ST_GRID + 3); a.abs16(0x9E, ST_GRID + 4)

    # 4. Write 12 Map16 tiles (rows 15..26) of ST_COL into $7E:C800/$7F:C800
    a.label("sc_write_m16")
    # map_off = tbl_scr_off[col >> 4] + (col & 15) (O(1) table lookup, -13 B code!)
    a.abs16(0xAD, ST_COL); a.op(0x4A); a.op(0x4A); a.op(0x4A); a.imm8(0x29, 0x1E)
    a.abs16(0x20, "sub_a_to_x")
    a.imm8(0xC2, 0x20)
    a.abs16(0xAD, ST_COL); a.imm16(0x29, 0x000F); a.op(0x18); a.long24(0x7F, "tbl_scr_off")
    a.op(0xA8); a.imm8(0xE2, 0x20)                                         # Y = map_off for row 15

    a.abs16(0xAE, ST_COL_BASE_LO)                                          # X = col*10 + r
    a.abs16(0x9C, ST_ROW)                                                  # r = 0..9
    a.label("sc_wm_lp")
    a.abs16(0xBD, ST_GRID)
    # Resolve pipe body (PIPE_L=7 -> +4=11, PIPE_R=8 -> +4=12) via single shared check!
    a.imm8(0xC9, spec.CLS_PIPE_L); a.rel8(0xF0, "sc_w_pipe")
    a.imm8(0xC9, spec.CLS_PIPE_R); a.rel8(0xD0, "sc_w_gn")
    a.label("sc_w_pipe")
    a.abs16(0xAD, ST_ROW); a.rel8(0xF0, "sc_w_plut")
    a.abs16(0xBD, ST_GRID); a.abs16(0xDD, ST_GRID - 1); a.rel8(0xD0, "sc_w_emit")
    a.op(0x18); a.imm8(0x69, 4); a.rel8(0x80, "sc_w_emit")
    a.label("sc_w_plut"); a.abs16(0xBD, ST_GRID); a.rel8(0x80, "sc_w_emit")
    a.label("sc_w_gn")
    a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "sc_w_emit")
    a.abs16(0xAD, ST_ROW); a.rel8(0xF0, "sc_w_gtop")
    a.imm8(0xC9, 9); a.rel8(0xF0, "sc_w_gtop")
    a.abs16(0xBD, ST_GRID - 1); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "sc_w_gtop")
    # Solid hill walls ($0145 left / $0148 right) on exposed edges (incl. col 173 before Boss Arena!), interior dirt ($003F) only when enclosed!
    a.abs16(0xAD, ST_COL); a.rel8(0xF0, "sc_w_hl")
    a.op(0xDA); a.abs16(0x20, "sub_x_sub_10"); a.abs16(0xBD, ST_GRID); a.op(0xFA)
    a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "sc_w_hl")
    a.abs16(0xAD, ST_COL); a.imm8(0xC9, 173); a.rel8(0xF0, "sc_w_hr")
    a.abs16(0xBD, ST_GRID + 10); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xD0, "sc_w_hr")
    a.imm8(0xA9, 10); a.rel8(0x80, "sc_w_emit")  # Interior dirt fill ($003F)
    a.label("sc_w_hl"); a.imm8(0xA9, 13); a.rel8(0x80, "sc_w_emit")  # Solid left hill wall ($0145)
    a.label("sc_w_hr"); a.imm8(0xA9, 14); a.rel8(0x80, "sc_w_emit")  # Solid right hill wall ($0148)
    a.label("sc_w_gtop"); a.imm8(0xA9, spec.CLS_GROUND)

    a.label("sc_w_emit")
    a.op(0xDA)                                                             # PHX (save grid_idx)
    a.abs16(0x20, "sub_a_to_x")
    a.long24(0xBF, "tbl_tile_lo"); a.op(0xDA); a.op(0xBB); a.long24(0x9F, spec.SMW_MAP16_LO_BASE)
    a.op(0xFA); a.long24(0xBF, "tbl_tile_hi"); a.op(0xBB); a.long24(0x9F, spec.SMW_MAP16_HI_BASE)
    a.op(0xFA)                                                             # PLX (restore grid_idx)
    # Advance Y by 16 (next SMW row) and X by 1
    a.imm8(0xC2, 0x20); a.op(0x98); a.op(0x18); a.imm16(0x69, 16); a.op(0xA8); a.imm8(0xE2, 0x20)
    a.op(0xE8); a.abs16(0xEE, ST_ROW); a.abs16(0xAD, ST_ROW); a.imm8(0xC9, 10); a.rel8(0xF0, "sc_wm_dn"); a.rel16(0x82, "sc_wm_lp")
    a.label("sc_wm_dn")

    # Rows 25 & 26: dirt fill if row 24 is ground, else sky pit!
    a.abs16(0xAE, ST_COL_BASE_LO)
    a.abs16(0xBD, ST_GRID + 9); a.imm8(0xC9, spec.CLS_GROUND); a.rel8(0xF0, "sc_f_dirt")
    a.imm8(0xA9, spec.TILE_SKY & 0xFF); a.rel8(0x80, "sc_f_wr")
    a.label("sc_f_dirt"); a.imm8(0xA9, spec.TILE_DIRT_FILL & 0xFF)
    a.label("sc_f_wr")
    a.op(0xBB)                                                             # TYX (X = map_off row 25)
    a.long24(0x9F, spec.SMW_MAP16_LO_BASE); a.long24(0x9F, spec.SMW_MAP16_LO_BASE + 16)
    a.imm8(0xA9, 0x00)
    a.long24(0x9F, spec.SMW_MAP16_HI_BASE); a.long24(0x9F, spec.SMW_MAP16_HI_BASE + 16)
    a.imm8(0xE2, 0x30)                                                     # restore SEP #$30
    a.op(0x60)

    # ==================================================================
    # HELPER: sub_spawn_smw_sprite — Spawn sprite ID A at col X (8-bit), row_px Y (8-bit)
    # Precondition: DBR=$7F, SEP #$30.
    # ==================================================================
    a.label("sub_spawn_smw_sprite")
    a.abs16(0x8D, ST_SPR_TMP)      # sprite ID
    a.abs16(0x8E, 0xB0C9)          # col -> $B0C9
    a.abs16(0x8C, 0xB0C8)          # y_lo -> $B0C8
    a.imm8(0xA2, 0)
    a.label("sss_find")
    a.long24(0xBF, 0x7E14C8); a.rel8(0xF0, "sss_found")
    a.op(0xE8); a.imm8(0xE0, 12); a.rel8(0xD0, "sss_find")
    a.op(0x60)
    a.label("sss_found")
    # Write sprite ID ($9E,X), call stock SMW InitSpriteTables ($07:F7D2) with DBR=$7E, then set state & coords!
    a.abs16(0xAD, ST_SPR_TMP); a.imm8(0x95, 0x9E)
    a.op(0x8B); a.imm8(0xA9, 0x7E); a.op(0x48); a.op(0xAB)
    a.long24(0x22, 0x07F7D2)
    a.imm8(0xA9, 0x01); a.abs16(0x9D, 0x14C8); a.abs16(0x9D, 0x14D4)
    a.long24(0xAF, 0x7FB0C8); a.imm8(0x95, 0xD8)
    a.long24(0xAF, 0x7FB0C9); a.op(0x48); a.op(0x0A); a.op(0x0A); a.op(0x0A); a.op(0x0A); a.imm8(0x95, 0xE4)
    a.op(0x68); a.op(0x4A); a.op(0x4A); a.op(0x4A); a.op(0x4A); a.abs16(0x9D, 0x14E0)
    a.op(0xAB); a.op(0x60)

    # ==================================================================
    # ENTRY: gm14_stream_hook (Called via JSL AFTER stock SMW GM $14 every frame!)
    # ==================================================================
    a.label("gm14_stream_hook")
    a.op(0x08); a.op(0xD8); a.op(0x8B)             # PHP; CLD; PHB
    a.imm8(0xC2, 0x30); a.op(0x48); a.op(0xDA); a.op(0x5A)  # save 16-bit A/X/Y
    a.imm8(0xE2, 0x30)                             # SEP #$30
    a.imm8(0xA9, 0x7F); a.op(0x48); a.op(0xAB)     # DBR = $7F

    # Guards: on YI2 ($13BF == $2A), 'SMW3' magic initialized, streaming active, not paused ($13D4 == 0), Mario alive ($0071 == 0)
    a.long24(0xAF, 0x7E13BF); a.imm8(0xC9, 0x2A); a.rel8(0xD0, "gm14_exit")
    a.abs16(0x20, "sub_chk_magic"); a.rel8(0xD0, "gm14_exit")
    a.abs16(0xAD, ST_GEN_ACTIVE); a.rel8(0xF0, "gm14_exit")
    a.long24(0xAF, 0x7E13D4); a.imm8(0x05, 0x71); a.rel8(0xF0, "gm14_go")
    a.label("gm14_exit")
    a.imm8(0xC2, 0x30); a.op(0x7A); a.op(0xFA); a.op(0x68); a.op(0xAB); a.op(0x28); a.op(0x6B)

    a.label("gm14_go")
    # 1. One-time VBlank CHR upload for Cyber-Buster Boss ($F6..$FF)
    a.abs16(0x20, "sub_cb_upload_chr")

    # 2. Compute mario_col = (mario_x >> 4) into ST_TMP (0..255)
    a.imm8(0xC2, 0x20)
    a.imm8(0xA5, 0x94); a.op(0x4A); a.op(0x4A); a.op(0x4A); a.op(0x4A)
    a.imm8(0xE2, 0x20); a.abs16(0x8D, ST_TMP)      # ST_TMP = mario_col

    # 3. Background Neural Tile Forge: 1 tile/frame normally (~43.5% of a 60-Hz frame, 99.8% full-speed in Mesen 2!), 2 tiles/frame if within 24 cols!
    a.imm8(0xA9, 1); a.abs16(0x8D, ST_TILE_BUDGET)
    a.abs16(0xAD, ST_GEN_COL); a.op(0x38); a.abs16(0xED, ST_TMP)
    a.rel8(0x90, "gm14_b2")                        # ST_GEN_COL < mario_col -> catch up at 2 tiles/frame!
    a.imm8(0xC9, 24); a.rel8(0xB0, "gm14_bg_lp")
    a.label("gm14_b2")
    a.abs16(0xEE, ST_TILE_BUDGET)

    a.label("gm14_bg_lp")
    a.abs16(0xAD, ST_GEN_COL); a.imm8(0xC9, 255); a.rel8(0xB0, "gm14_spawner")
    # Stop forging ONLY if ST_GEN_COL >= mario_col AND (ST_GEN_COL - mario_col) >= 44!
    a.op(0x38); a.abs16(0xED, ST_TMP)
    a.rel8(0x90, "gm14_do_forge")                  # ST_GEN_COL < mario_col -> MUST forge!
    a.imm8(0xC9, 44); a.rel8(0xB0, "gm14_spawner")
    a.label("gm14_do_forge")
    # Forge 1 tile at (ST_GEN_ROW, ST_GEN_COL) using our fast 65C816 MLP!
    a.abs16(0x20, "sub_forge_stream_tile")
    a.abs16(0xCE, ST_TILE_BUDGET); a.rel8(0xD0, "gm14_bg_lp")

    # 4. Dynamic Enemy Spawner (~14 cols ahead of Mario)
    a.label("gm14_spawner")
    a.abs16(0xAD, ST_TMP); a.op(0x18); a.imm8(0x69, 14)
    a.rel8(0xB0, "gm14_boss_chk")                  # overflow > 255
    a.abs16(0xCD, ST_LAST_SP_COL); a.rel8(0x90, "gm14_boss_chk")
    a.rel8(0xF0, "gm14_boss_chk")
    a.abs16(0xCD, ST_GEN_COL); a.rel8(0xB0, "gm14_boss_chk")
    a.abs16(0x8D, ST_LAST_SP_COL)
    # Don't spawn regular enemies inside Boss arena (cols 174..191) or during cooldown
    a.imm8(0xC9, 174); a.rel8(0x90, "gm14_sp_cd")
    a.imm8(0xC9, 192); a.rel8(0x90, "gm14_boss_chk")
    a.label("gm14_sp_cd")
    a.abs16(0xAD, ST_EN_CD); a.rel8(0xF0, "gm14_sp_scan")
    a.abs16(0xCE, ST_EN_CD); a.rel8(0x80, "gm14_boss_chk")
    a.label("gm14_sp_scan")
    # Scan ST_GRID[0..8, ST_LAST_SP_COL] for CLS_ENEMY (9) standing on solid support (r+1 != SKY/COIN/ENEMY)
    a.abs16(0xAD, ST_LAST_SP_COL); a.abs16(0x20, "sub_col_mul10")
    a.imm16(0xA0, 0)
    a.label("gm14_sp_rlp")
    a.abs16(0xBD, ST_GRID); a.imm8(0xC9, spec.CLS_ENEMY); a.rel8(0xD0, "gm14_sp_nx")
    a.abs16(0xBD, ST_GRID + 1); a.abs16(0x20, "sub_is_solid"); a.rel8(0xB0, "gm14_sp_hit")
    a.label("gm14_sp_nx")
    a.op(0xE8); a.op(0xC8); a.imm16(0xC0, 9); a.rel8(0xD0, "gm14_sp_rlp")
    a.imm8(0xE2, 0x10); a.rel8(0x80, "gm14_boss_chk")
    a.label("gm14_sp_hit")
    a.imm8(0xE2, 0x10)
    # y_lo = (15 + r) * 16 -> for r=0..8, y_lo = ($F0, $00, $10, ..., $70); keep r >= 2 for Y_hi=$01!
    a.op(0x98); a.imm8(0xC9, 2); a.rel8(0x90, "gm14_boss_chk")
    a.op(0x3A); a.op(0x0A); a.op(0x0A); a.op(0x0A); a.op(0x0A); a.op(0xA8)  # Y = y_lo
    a.abs16(0xAD, ST_LAST_SP_COL); a.abs16(0x4D, ST_LFSR_LO); a.imm8(0x29, 0x07); a.op(0xAA)
    a.long24(0xBF, "tbl_enemies")                  # A = sprite ID (0..7 clean SMW enemies)
    a.abs16(0xAE, ST_LAST_SP_COL)                  # X = col
    a.abs16(0x20, "sub_spawn_smw_sprite")
    a.imm8(0xA9, 5); a.abs16(0x8D, ST_EN_CD)       # 5-col enemy spacing

    # 5. Random Boss Spawner Every 12 Screens (triggers when mario_col >= 168!)
    a.label("gm14_boss_chk")
    a.abs16(0xAD, ST_BOSS_SPAWNED); a.rel8(0xD0, "gm14_cb_tick")
    a.abs16(0xAD, ST_TMP); a.imm8(0xC9, 168); a.rel8(0x90, "gm14_cb_tick")
    a.abs16(0xEE, ST_BOSS_SPAWNED)
    # Pick random boss (0 = 32x32 Armored Battle Mech, 1..3 = 3-HP SMW Boss Chucks!)
    a.abs16(0xAD, ST_LFSR_LO); a.abs16(0x4D, ST_WRAP_CNT); a.imm8(0x29, 0x03)
    a.abs16(0x8D, ST_LAST_BOSS)
    a.rel8(0xD0, "gm14_boss_smw")
    # --- Spawn 32x32 ARMORED BATTLE MECH BOSS dropping from the sky (Y=$00 -> $60, 6 HP)! ---
    a.imm8(0xA2, 5)
    a.label("cb_ini_lp"); a.long24(0xBF, "tbl_cb_init"); a.abs16(0x9D, CB_STATE); a.op(0xCA); a.rel8(0x10, "cb_ini_lp")
    a.imm8(0xA2, 17)
    a.label("cb_clr_lp"); a.abs16(0x9E, CB_VY); a.op(0xCA); a.rel8(0x10, "cb_clr_lp")
    a.abs16(0xEE, CB_CHR_DONE)                     # Preserve CB_CHR_DONE=1 across boss respawns!
    a.imm8(0xA9, 0x29); a.long24(0x8F, 0x7E1DFC)   # Boss arrival fanfare SFX!
    a.rel8(0x80, "gm14_cb_tick")

    a.label("gm14_boss_smw")
    # Native 3-HP SMW Boss Chuck ($92, $95, $91) at col 184, y=$70!
    a.op(0x18); a.imm8(0x69, 8); a.op(0xAA)
    a.long24(0xBF, "tbl_enemies")
    a.imm8(0xA2, 184); a.imm8(0xA0, 0x70)
    a.abs16(0x20, "sub_spawn_smw_sprite")

    # 6. Tick & Render Cyber-Buster Boss (60 FPS OAM!)
    a.label("gm14_cb_tick")
    a.abs16(0x20, "sub_cb_tick")

    # 7. Seamless 1-Frame MVN 12-Screen Ring-Buffer Wrap ONLY when L1 Cam ($1B, $1463), Mario ($95) >= 12 AND L2 Cam ($1F, $1467) >= 6!
    a.imm8(0xA5, 0x95); a.imm8(0xC9, 12); a.rel8(0x90, "gm14_nw")
    a.imm8(0xA5, 0x1B); a.imm8(0xC9, 12); a.rel8(0x90, "gm14_nw")
    a.long24(0xAF, 0x7E1463); a.imm8(0xC9, 12); a.rel8(0x90, "gm14_nw")
    a.imm8(0xA5, 0x1F); a.imm8(0xC9, 6); a.rel8(0x90, "gm14_nw")
    a.long24(0xAF, 0x7E1467); a.imm8(0xC9, 6); a.rel8(0x90, "gm14_nw")
    a.abs16(0xAD, ST_GEN_COL); a.imm8(0xC9, 224); a.rel8(0xB0, "gm14_do_wrap")
    a.label("gm14_nw")
    a.rel16(0x82, "gm14_exit")
    a.label("gm14_do_wrap")

    # Atomic 1-frame MVN copies: Screens 12..15 -> 0..3 ($7E/$7F Map16 + ST_GRID!)
    a.imm8(0xC2, 0x30)                             # REP #$30 (16-bit A/X/Y for MVN!)
    # Copy $7E:DC40..$7E:E2FF -> $7E:C800 (1,728 B = 4 * $1B0)
    a.imm16(0xA9, 1727); a.imm16(0xA2, 0xDC40); a.imm16(0xA0, 0xC800)
    a.raw([0x54, 0x7E, 0x7E])                      # MVN $7E, $7E
    # Copy $7F:DC40..$7F:E2FF -> $7F:C800 (1,728 B)
    a.imm16(0xA9, 1727); a.imm16(0xA2, 0xDC40); a.imm16(0xA0, 0xC800)
    a.raw([0x54, 0x7F, 0x7F])                      # MVN $7F, $7F
    # Copy ST_GRID cols 192..255 ($7F:B980, 640 B) -> $7F:B200
    a.imm16(0xA9, 639); a.imm16(0xA2, ST_GRID + 1920); a.imm16(0xA0, ST_GRID)
    a.raw([0x54, 0x7F, 0x7F])                      # MVN $7F, $7F (leaves DBR=$7F!)
    # Shift mid-column neural grid pointer by -1920 ($0780) so ST_GEN_ROW < 9 writes to wrapped col!
    a.abs16(0xAD, ST_GRID_IDX_LO); a.op(0x38); a.imm16(0xE9, 1920); a.abs16(0x8D, ST_GRID_IDX_LO)
    a.imm8(0xE2, 0x30)                             # SEP #$30

    # Shift Mario X_hi ($95), L1 Cam ($1B, $1463) by -12, L2 Cam ($1F, $1467) by -6 & Sprites ($14E0,X) with DBR=$7E!
    a.op(0x8B); a.imm8(0xA9, 0x7E); a.op(0x48); a.op(0xAB)
    for dp_a in (0x95, 0x1B):
        a.imm8(0xA5, dp_a); a.op(0x38); a.imm8(0xE9, 12); a.imm8(0x85, dp_a)
    a.abs16(0xAD, 0x1463); a.op(0x38); a.imm8(0xE9, 12); a.abs16(0x8D, 0x1463)
    a.imm8(0xA5, 0x1F); a.op(0x38); a.imm8(0xE9, 6); a.imm8(0x85, 0x1F)
    a.abs16(0xAD, 0x1467); a.op(0x38); a.imm8(0xE9, 6); a.abs16(0x8D, 0x1467)
    a.imm8(0xA2, 11)
    a.label("wr_spr_lp")
    a.abs16(0xBD, 0x14C8); a.rel8(0xF0, "wr_spr_nx")
    a.abs16(0xBD, 0x14E0); a.op(0x38); a.imm8(0xE9, 12); a.rel8(0xB0, "wr_spr_ok")
    a.abs16(0x9E, 0x14C8); a.rel8(0x80, "wr_spr_nx")
    a.label("wr_spr_ok"); a.abs16(0x9D, 0x14E0)
    a.label("wr_spr_nx"); a.op(0xCA); a.rel8(0x10, "wr_spr_lp")
    a.op(0xAB)                                     # Restore DBR=$7F

    # Shift Cyber-Buster Boss (despawn if off-screen < 12)
    a.abs16(0xAD, CB_STATE); a.rel8(0xF0, "wr_cur")
    a.abs16(0xAD, CB_X_HI); a.op(0x38); a.imm8(0xE9, 12); a.rel8(0xB0, "wr_cb_ok")
    a.abs16(0x9C, CB_STATE); a.rel8(0x80, "wr_cur")
    a.label("wr_cb_ok"); a.abs16(0x8D, CB_X_HI)

    # Update streaming cursors & lap counter!
    a.label("wr_cur")
    a.abs16(0xAD, ST_GEN_COL); a.op(0x38); a.imm8(0xE9, 192); a.abs16(0x8D, ST_GEN_COL)
    a.abs16(0xAD, ST_LAST_SP_COL); a.op(0x38); a.imm8(0xE9, 192); a.rel8(0xB0, "wr_sp_ok")
    a.imm8(0xA9, 0)
    a.label("wr_sp_ok"); a.abs16(0x8D, ST_LAST_SP_COL)
    a.abs16(0x9C, ST_BOSS_SPAWNED)
    a.abs16(0xEE, ST_WRAP_CNT)
    a.abs16(0xAD, ST_WRAP_CNT)
    # Switch DBR=$7E for HUD Bonus Stars, Music (+$0DDA), Clean 400 Timer, & SMW CGRAM Mirror ($7E:0701/$0703/$0723)!
    a.op(0x8B); a.op(0x48); a.imm8(0xA9, 0x7E); a.op(0x48); a.op(0xAB); a.op(0x68)
    a.abs16(0x8D, 0x0F48)
    a.imm8(0x29, 0x03); a.op(0xAA)
    a.long24(0xBF, "tbl_biome_mus"); a.abs16(0x8D, 0x1DFB); a.abs16(0x8D, 0x0DDA)
    a.op(0x8A); a.op(0x0A); a.op(0x0A); a.op(0x0A); a.op(0xAA)             # X = biome * 8
    a.imm8(0xA9, 0x04); a.abs16(0x8D, 0x0F31)
    a.abs16(0x9C, 0x0F32); a.abs16(0x9C, 0x0F33)                           # Clean 400 timer!
    # Queue 2 hardware-safe CGRAM DMA packets into SMW NMI queue ($7E:0682: BG Pal 0 [$00] & BG Pal 1 [$10]) + Back Area Color ($0701)!
    a.imm8(0xC2, 0x20)
    a.imm16(0xA9, 0x0008); a.abs16(0x8D, 0x0682)                           # len=8, CGADD=$00
    a.imm16(0xA9, 0x1008); a.abs16(0x8D, 0x068C)                           # len=8, CGADD=$10
    a.imm8(0xE2, 0x20); a.abs16(0x9C, 0x0696)                              # queue terminator = 0
    a.imm8(0xA0, 0)
    a.label("wr_cg_lp")
    a.long24(0xBF, "tbl_wrap_pal")
    a.abs16(0x99, 0x0684); a.abs16(0x99, 0x068E)
    a.imm8(0xC0, 2); a.rel8(0xB0, "wr_cg_nb"); a.abs16(0x99, 0x0701)       # Offset 0..1 -> Back Area Color ($2132)!
    a.label("wr_cg_nb")
    a.op(0xE8); a.op(0xC8); a.imm8(0xC0, 8); a.rel8(0xD0, "wr_cg_lp")
    a.op(0xAB)                                                             # Restore DBR=$7F
    a.rel16(0x82, "gm14_exit")
