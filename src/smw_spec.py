# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Clean-room hardware, WRAM, and Map16 specification for Super Mario World (USA).

All addresses and tile IDs are derived from public SNESdev hardware documentation
and public SMW Map16 references. Zero copyrighted Nintendo ROM bytes, graphics,
audio, or level data exist in this repository.
"""

from __future__ import annotations

# Target unmodified ROM metadata (Super Mario World, USA Rev 0, Slow LoROM 512 KiB)
SMW_ROM_SIZE: int = 524_288
SMW_USA_SHA1: str = "6b47bb75d16514b6a476aa0c73a683a2a4c18765"
SMW_USA_MD5: str = "cdd3c8c37322978ca8669b34bc89c804"
SMW_USA_CRC32: int = 0xB19ED489

# SNES Ricoh 5A22 Hardware Multiplier Registers (8x8 unsigned -> 16-bit product in 8 cycles)
SNES_WRMPYA: int = 0x4202  # Multiplicand A (8-bit)
SNES_WRMPYB: int = 0x4203  # Multiplier B (8-bit; write starts 8-cycle multiply)
SNES_RDMPYL: int = 0x4216  # Product low byte
SNES_RDMPYH: int = 0x4217  # Product high byte

# Verified SMW WRAM addresses ($7E0000-$7FFFFF)
SMW_FRAME_COUNTER: int = 0x0013       # $7E:0013 (incremented every frame)
SMW_NUM_SCREENS: int = 0x005D         # $7E:005D (number of screens in current level)
SMW_GAME_MODE: int = 0x0100           # $7E:0100 ($0E=OW, $11=LoadLvl, $12=PrepLvl, $13=FadeIn, $14=InLvl)
SMW_TRANSLEVEL: int = 0x13BF          # $7E:13BF (overworld translevel number; $2A = Yoshi's Island 2)

# SMW Horizontal Level Map16 WRAM Buffers (27 rows x 16 cols = 0x1B0 bytes per screen)
SMW_MAP16_LO_BASE: int = 0x7EC800     # Low bytes of Map16 tiles
SMW_MAP16_HI_BASE: int = 0x7FC800     # High bytes (page 0/1) of Map16 tiles
SMW_SCREEN_STRIDE: int = 0x01B0       # 27 * 16 = 432 bytes per horizontal screen
SMW_SCREEN_COLS: int = 16
SMW_SCREEN_ROWS: int = 27
SMW_FLOOR_ROW: int = 24               # Row 24 = grass top, Rows 25..26 = dirt fill

# Neural forge range inside horizontal SMW levels (Screens 1..14 = 14 screens = 224 cols)
# Screen 0 (Mario spawn) and Screen 15+ (Goal Gate) are preserved intact!
SMW_FORGE_FIRST_SCREEN: int = 1
SMW_FORGE_NUM_SCREENS: int = 14
SMW_CHUNKS_PER_SCREEN: int = 4        # 4 chunks x 4 cols = 16 cols per screen
SMW_TOTAL_CHUNKS: int = SMW_FORGE_NUM_SCREENS * SMW_CHUNKS_PER_SCREEN  # 56 autoregressive steps
SMW_FORGE_ROW_MIN: int = 16           # Rows 16..26 (11 rows) are written per chunk
SMW_FORGE_ROW_MAX: int = 26

# Persistent untouched WRAM region for Mode 1 (empirically verified 0-write $7FA000-$7FC7FF)
SMW_WRAM_CODE_BASE: int = 0x7FA000    # $7FA000-$7FA7FF: 65C816 code + weights + tables (< 2 KiB)
SMW_WRAM_STATE_BASE: int = 0x7FA800   # $7FA800-$7FA8FF: persistent LFSR, stage count, scratch
SMW_WRAM_LFSR_LO: int = 0x7FA800
SMW_WRAM_LFSR_HI: int = 0x7FA801
SMW_WRAM_STAGE_CNT: int = 0x7FA802
SMW_WRAM_MAGIC_0: int = 0x7FA803      # 'S' (0x53)
SMW_WRAM_MAGIC_1: int = 0x7FA804      # 'M' (0x4D)
SMW_WRAM_LAST_SEED_LO: int = 0x7FA805
SMW_WRAM_LAST_SEED_HI: int = 0x7FA806

# Empirically verified SMW Overworld / Yoshi's Island 2 Map16 Tile IDs (16-bit: hi<<8 | lo)
TILE_SKY: int = 0x0025                # Empty air / pit
TILE_GRASS_TOP: int = 0x0100          # Solid flat grass ground top
TILE_DIRT_FILL: int = 0x003F          # Solid dirt ground fill
TILE_COIN: int = 0x002B               # Collectible coin
TILE_TURN_BLOCK: int = 0x011E         # Rotating turn block
TILE_Q_POWERUP: int = 0x0126          # ?-Block (Super Mushroom / Fire Flower, verified in YI2)
TILE_Q_COIN: int = 0x0124             # ?-Block (Coin)
TILE_CEMENT: int = 0x012F             # Solid cement block
TILE_PIPE_TL: int = 0x0133            # Green vertical pipe top-left
TILE_PIPE_TR: int = 0x0134            # Green vertical pipe top-right
TILE_PIPE_BL: int = 0x0135            # Green vertical pipe body-left
TILE_PIPE_BR: int = 0x0136            # Green vertical pipe body-right

# 8 SMW 4-column neural archetypes (each emits 4 cols x 11 rows [rows 16..26] into Map16 WRAM)
ARCHETYPE_NAMES: tuple[str, ...] = (
    "flat_run",        # 0: Grass floor + open sky
    "coin_arc",        # 1: Grass floor + 4-coin jump arc (rows 20..21)
    "q_coin_row",      # 2: Grass floor + Turn / ?(Coin) / Turn blocks (row 20)
    "q_powerup",       # 3: Grass floor + Turn / ?(PowerUp) / Turn blocks (row 20)
    "pipe_low",        # 4: Grass floor + 2-tile-wide Green Pipe (height 2, rows 22..23)
    "pipe_tall",       # 5: Grass floor + 2-tile-wide Green Pipe (height 3, rows 21..23)
    "elevated_ledge",  # 6: Raised grass platform (row 21) + dirt fill + 2 coins above
    "pit_gap",         # 7: 2-tile bottomless pit (cols 1..2 open) with solid takeoff/landing cols 0 & 3
)
NUM_CLASSES: int = len(ARCHETYPE_NAMES)
PIT_CLASS_ID: int = 7

# Neural network dimensions (2-layer INT8/UINT4 MLP using real SNES $4202/$4203 multiplier)
NN_IN_DIM: int = 16       # 8 latent bits (0 or 15) + 8 one-hot prev_cls (0 or 15)
NN_HID_DIM: int = 16      # 16 ReLU hidden units (uint4 [0..15])
NN_OUT_DIM: int = 8       # 8 SMW archetype logits
NN_W_SCALE: int = 15      # Weight magnitude clamped to [-15..+15] (4-bit magnitude + sign)
NN_SHIFT1: int = 4        # Hidden right-shift (>> 4)
