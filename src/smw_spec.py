# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Clean-room hardware, WRAM, and Map16 specification for Super Mario World (USA/JP/PAL).

All addresses and tile IDs are derived from public SNESdev hardware documentation
and public SMW Map16 references. Zero copyrighted Nintendo ROM bytes, graphics,
audio, or level data exist in this repository.
"""

from __future__ import annotations

# Stock 512 KiB Slow LoROM metadata (USA Rev 0 is the ACE reference target;
# Mode 2 dynamic signature patcher supports USA, Japan, and Europe/PAL Rev 0/1)
SMW_ROM_SIZE: int = 524_288
SMW_HEADER_TITLE: bytes = b"SUPER MARIOWORLD     "
SMW_USA_SHA1: str = "6b47bb75d16514b6a476aa0c73a683a2a4c18765"
SMW_USA_MD5: str = "cdd3c8c37322978ca8669b34bc89c804"
SMW_USA_CRC32: int = 0xB19ED489

# SNES Ricoh 5A22 Hardware Multiplier Registers (8x8 unsigned -> 16-bit product in 8 cycles)
SNES_WRMPYA: int = 0x4202  # Multiplicand A (8-bit)
SNES_WRMPYB: int = 0x4203  # Multiplier B (8-bit; write starts 8-cycle multiply)
SNES_RDMPYL: int = 0x4216  # Product low byte
SNES_RDMPYH: int = 0x4217  # Product high byte

# Verified SMW WRAM addresses ($7E0000-$7FFFFF, invariant across USA/JP/PAL)
SMW_FRAME_COUNTER: int = 0x0013       # $7E:0013 (incremented every frame)
SMW_NUM_SCREENS: int = 0x005D         # $7E:005D (number of screens in current level)
SMW_SPRITE_PTR_LO: int = 0x00CE       # $7E:00CE..$00D0 (24-bit pointer to level sprite list)
SMW_GAME_MODE: int = 0x0100           # $7E:0100 ($0B=LoadOW, $0E=OW, $11=LoadLvl, $12=PrepLvl, $14=InLvl)
SMW_MUSIC_BACKUP: int = 0x0DDA        # $7E:0DDA (SMW current music track ID)
SMW_BONUS_STARS: int = 0x0F48         # $7E:0F48 (Status bar Star counter -> live Neural Stage #)
SMW_TRANSLEVEL: int = 0x13BF          # $7E:13BF (overworld translevel number; $2A = Yoshi's Island 2)
SMW_MUSIC_PORT: int = 0x1DFB          # $7E:1DFB (APU music: $02=OW, $01=Athletic, $08=Bonus, $06=Cave, $12=Boss)
SMW_SFX_1DFC: int = 0x1DFC            # $7E:1DFC (APU SFX channel 3: $05 = 1-UP / Ready chime)
SMW_MUSIC_BOSS: int = 0x12            # Verified in-bank SMW Boss Battle music (Koopaling/Reznor/Big Boo)

# SMW Horizontal Level Map16 WRAM Buffers (27 rows x 16 cols = 0x1B0 bytes per screen)
SMW_MAP16_LO_BASE: int = 0x7EC800     # Low bytes of Map16 tiles
SMW_MAP16_HI_BASE: int = 0x7FC800     # High bytes (page 0/1) of Map16 tiles
SMW_SCREEN_STRIDE: int = 0x01B0       # 27 * 16 = 432 bytes per horizontal screen
SMW_SCREEN_COLS: int = 16
SMW_SCREEN_ROWS: int = 27
SMW_FLOOR_ROW: int = 24               # Row 24 = grass top, Rows 25..26 = dirt fill

# 15-screen neural stage layout (Screens 0..14, safely inside YI2's 20 screens):
#   Screen 0     : Safe grass spawn pad (Mario enters & player takes control)
#   Screens 1..12: 12 phase-free per-tile neural screens (192 cols x 10 playable rows = 1,920
#                  direct neural tile+enemy inferences + 384 auto-dirt rows 25..26 = 2,304 Map16 tiles)
#                  with a guaranteed Screen-12 Power-Up (col 179) & 1v1 Mini-Boss Chuck (col 184)
#   Screen 13    : Authentic SMW Giant Goal Gate ($039/$03A/$03C/$03D) + moving Goal Tape ($7B)
#   Screen 14    : Flat victory walkout runway after Goal Tape
SMW_FORGE_FIRST_SCREEN: int = 1
SMW_FORGE_NUM_SCREENS: int = 12
SMW_GOAL_SCREEN: int = 13
SMW_TOTAL_PLAY_SCREENS: int = 15
SMW_FORGE_COLS: int = SMW_FORGE_NUM_SCREENS * SMW_SCREEN_COLS  # 192 columns
SMW_FORGE_ROW_MIN: int = 15           # Rows 15..24 (10 playable rows predicted directly per tile)
SMW_FORGE_ROW_MAX: int = 24           # Row 24 = ground/pit floor; rows 25..26 auto-fill dirt under ground
SMW_FORGE_PLAY_ROWS: int = SMW_FORGE_ROW_MAX - SMW_FORGE_ROW_MIN + 1  # 10 rows
SMW_FORGE_WRITE_ROWS: int = 12        # Rows 15..26 written to Map16 WRAM (2,304 tiles = 4,608 B)
SMW_TOTAL_NEURAL_TILES: int = SMW_FORGE_COLS * SMW_FORGE_PLAY_ROWS    # 1,920 direct neural inferences

# Persistent untouched WRAM region (empirically verified 0-write $7FA000-$7FC7FF = 10 KiB)
SMW_WRAM_CODE_BASE: int = 0x7FA000    # $7FA000-$7FAFFF: 65C816 code + weights (<= 4,096 B)
SMW_WRAM_STATE_BASE: int = 0x7FB000   # $7FB000-$7FB0FF: persistent LFSR, stage count, scratch
SMW_WRAM_SPRITE_BUF: int = 0x7FB100   # $7FB100-$7FB1FF: generated terrain-matched SMW sprite list + Goal Tape
SMW_WRAM_LFSR_LO: int = 0x7FB000
SMW_WRAM_LFSR_HI: int = 0x7FB001
SMW_WRAM_STAGE_CNT: int = 0x7FB002
SMW_WRAM_MAGIC_0: int = 0x7FB003      # 'S' (0x53)
SMW_WRAM_MAGIC_1: int = 0x7FB004      # 'M' (0x4D)
SMW_WRAM_LAST_SEED_LO: int = 0x7FB005
SMW_WRAM_LAST_SEED_HI: int = 0x7FB006

# Empirically verified SMW Overworld / Yoshi's Island 2 Map16 Tile IDs (16-bit: hi<<8 | lo)
TILE_SKY: int = 0x0025                # Empty air / pit
TILE_GRASS_TOP: int = 0x0100          # Top-solid flat grass ground top (ALWAYS used on Row 24)
TILE_DIRT_FILL: int = 0x003F          # Passable dirt fill (ONLY interior of sealed hills & Rows 25..26)
TILE_HILL_TL: int = 0x0145            # 4-side-solid foreground hill top-left corner
TILE_HILL_TR: int = 0x0148            # 4-side-solid foreground hill top-right corner
TILE_HILL_L: int = 0x014B             # 4-side-solid foreground hill left wall
TILE_HILL_R: int = 0x014C             # 4-side-solid foreground hill right wall
TILE_COIN: int = 0x002B               # Verified stock YI2 collectible gold coin
TILE_TURN_BLOCK: int = 0x011E         # Rotating turn block
TILE_Q_POWERUP: int = 0x011F          # Power-Up Block (Super Mushroom / Fire Flower; $0126 is Yoshi Egg!)
TILE_Q_COIN: int = 0x0124             # ?-Block (Coin)
TILE_CEMENT: int = 0x0130             # 4-side-solid cement block ($012F is Muncher!)
TILE_PIPE_TL: int = 0x0133            # Vertical pipe top-left
TILE_PIPE_TR: int = 0x0134            # Vertical pipe top-right
TILE_PIPE_BL: int = 0x0135            # Vertical pipe body-left
TILE_PIPE_BR: int = 0x0136            # Vertical pipe body-right
TILE_GOAL_LT: int = 0x0039            # Giant Goal Gate left post top (row 15, col 13)
TILE_GOAL_LB: int = 0x003A            # Giant Goal Gate left post body (rows 16..23, col 13)
TILE_GOAL_RT: int = 0x003C            # Giant Goal Gate right post top (row 15, col 15)
TILE_GOAL_RB: int = 0x003D            # Giant Goal Gate right post body (rows 16..23, col 15)

# Authentic SMW Sprite IDs verified 100% clean GFX in stock Yoshi's Island 2 ($1931=$00)
SPR_GREEN_KOOPA: int = 0x04
SPR_RED_KOOPA: int = 0x05
SPR_BLUE_KOOPA: int = 0x06
SPR_YELLOW_KOOPA: int = 0x07
SPR_FLYING_PARA: int = 0x08
SPR_BOUNCING_PARA: int = 0x09
SPR_GOOMBA: int = 0x0F
SPR_SLIDING_KOOPA: int = 0xBD
SPR_GOAL_TAPE: int = 0x7B
# Verified 100% clean 3-HP SMW Mini-Boss / World-Boss sprites in stock YI2 ($1931=$00)
SPR_CHARGIN_CHUCK: int = 0x91
SPR_SPLITTIN_CHUCK: int = 0x92
SPR_BOUNCIN_CHUCK: int = 0x93
SPR_CLAPIN_CHUCK: int = 0x95
SPR_PITCHIN_CHUCK: int = 0x97
SPR_PUNTIN_CHUCK: int = 0x98

# World cadence (4 stages per world) & Boss encounters:
#   - Every stage: guaranteed solid Screen-12 approach (cols 178..191), Power-Up (col 179),
#     and clean 1v1 rotating 3-HP Mini-Boss Chuck (col 184) right before Screen-13 Goal Gate.
#   - Every 4th stage (x-4 World Boss): adds 3 extra Power-Ups + 4 extra Boss bays (5 Bosses total),
#     100% solid arena floor, and SMW Boss Battle music ($12).
SMW_BOSS_INTERVAL: int = 4
SMW_MINIBOSS_FLOOR_COL: int = 178
SMW_MINIBOSS_POWERUP_COL: int = 179
SMW_MINIBOSS_SPAWN_COL: int = 184
SMW_BOSS_EXTRA_POWERUP_COLS: tuple[int, ...] = (11, 67, 123)
SMW_BOSS_EXTRA_SPAWN_COLS: tuple[int, ...] = (36, 73, 110, 147)
SMW_BOSS_POWERUP_COLS: tuple[int, ...] = (11, 67, 123, 179)
SMW_BOSS_SPAWN_COLS: tuple[int, ...] = (36, 73, 110, 147, 184)

# 10 Direct Per-Tile Neural Output Classes (ZERO column templates, ZERO col_phase!)
TILE_CLASS_NAMES: tuple[str, ...] = (
    "sky",         # 0: $0025 Air / Pit
    "ground",      # 1: $0100 Grass Top (if above != ground) else $003F Dirt Fill
    "turn_block",  # 2: $011E Rotating Turn Block
    "q_coin",      # 3: $0124 Coin ?-Block
    "q_powerup",   # 4: $011F Power-Up Block (Super Mushroom / Fire Flower)
    "cement",      # 5: $0130 Solid Cement Block (variable stairs / plinths)
    "coin",        # 6: $002B Collectible Gold Coin
    "pipe_l",      # 7: $0133 Pipe Top-Left (if above != pipe_l) else $0135 Pipe Body-Left
    "pipe_r",      # 8: $0134 Pipe Top-Right (if above != pipe_r) else $0136 Pipe Body-Right
    "enemy_spot",  # 9: $0025 Air + Neural Enemy Spawn at (row, col) (ground OR elevated platform!)
)
CLS_SKY: int = 0
CLS_GROUND: int = 1
CLS_TURN: int = 2
CLS_Q_COIN: int = 3
CLS_Q_PWR: int = 4
CLS_CEMENT: int = 5
CLS_COIN: int = 6
CLS_PIPE_L: int = 7
CLS_PIPE_R: int = 8
CLS_ENEMY: int = 9
NUM_TILE_CLASSES: int = len(TILE_CLASS_NAMES)  # 10 direct Map16 + neural enemy classes

# Phase-Free Gravity-Aligned Bottom-to-Top 2D Causal Neural Network (16 -> 24 ReLU -> 10, 658 B)
#   Scanned bottom-to-top (r = 9 floor -> r = 0 sky) so every tile sees real gravity support!
#   Input x[16] in {0, 1} (ZERO col & 3 phase counter!):
#     x[0..3]  : 4-bit row index r in 9..0 (SMW rows 24..15)
#     x[4]     : is_floor_row (1 iff r == 9)
#     x[5]     : below_is_pipe_l   (r < 9 and grid[r+1, col] == CLS_PIPE_L -> pipes grow upward!)
#     x[6]     : below_is_pipe_r   (r < 9 and grid[r+1, col] == CLS_PIPE_R)
#     x[7]     : left_is_pipe_l    (grid[r, col-1] == CLS_PIPE_L)
#     x[8]     : left_is_solid     (grid[r, col-1] in {GROUND, TURN, Q_COIN, Q_PWR, CEMENT})
#     x[9]     : left_below_solid  (grid[r+1, col-1] in {GROUND, CEMENT} -> diagonal stairs/hills!)
#     x[10]    : below_is_solid    (r < 9 and grid[r+1, col] in SOLID_CLASSES -> gravity support!)
#     x[11]    : left_floor_pit    (grid[9, col-1] == CLS_SKY -> causal pit-width awareness!)
#     x[12..13]: 2-bit micro-latent (refreshed every column from LFSR -> arbitrary column triggers!)
#     x[14..15]: 2-bit macro-mood   (stochastic geometric duration ~4-6 cols -> variable-width zones!)
NN_IN_DIM: int = 16
NN_HID_DIM: int = 24
NN_OUT_DIM: int = NUM_TILE_CLASSES  # 10
NN_W1_SCALE: int = 63    # Layer 1 weights in [-63..+63] (binary x[i] -> pure add/sub, no multiply!)
NN_B1_SCALE: int = 120   # Layer 1 bias in [-120..+120]
NN_SHIFT1: int = 3       # Hidden right-shift (>> 3), clamped to [0..15]
NN_W2_SCALE: int = 15    # Layer 2 weights in [-15..+15] (multiplied on Ricoh 5A22 $4202/$4203!)
NN_B2_SCALE: int = 120   # Layer 2 bias in [-120..+120]
