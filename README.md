<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# SMW Neural Infinite

Clean-room 65C816 neural level generator for a legally dumped 1990 *Super Mario World* (USA, `524,288 B` LoROM) SNES cartridge.

## Overview

This repository provides **three clean-room 65C816 delivery modes** for *Super Mario World*:

1. **Mode 1 — Unmodified-ROM In-WRAM 65C816 Engine (`src/smw_mesen_runner.py`, `0 / 524,288 B` ROM patched):** Loads our self-contained `2,021 B` NMI-masked 65C816 neural engine into empirically verified zero-write SNES WRAM (`$7F:A000–$7F:A7E4`, 4-byte magic `'S','M','W','1'` + state at `$7F:A800–$7F:A8FF`) and invokes `JSL $7FA000` at `GameMode $12` (`$00:A59C`, right after SMW's `LoadLevel` fills `$7EC800/$7FC800` and before `PrepareLevel` uploads Screen 0..1 to PPU VRAM). Verified 100% exact-seed parity in cycle-accurate Mesen 2 SNES.
2. **Mode 2 — Clean-Room 2-Byte Surgical LoROM Patcher (`src/patch_smw.py`):** Places the same `2,021 B` 65C816 neural engine into verified unused `$FF` space in Bank `$0F` (`$0F:EF90`), writes a 7-byte trampoline (`JSL $0FEF90; JMP $A59C`) into unused Bank `$00` `$FF` space (`$00:BA4D`), updates only the 2-byte `GameMode $12` pointer at `$00:934D`, and recomputes the SNES LoROM header checksum. The output stays an exact `524,288 B` stock 1990 LoROM cartridge playable directly in Mesen 2, bsnes, Snes9x, or real SNES flash cartridges.
3. **Mode 3 — Pure-Controller-Input `.r16m` SMW ACE Movie Compiler (`src/build_smw_pure_ace_r16m.py`):** Concatenates the MIT-licensed Yoshi's Island 2 `$4218` ACE prefix (`data/smw_ace_prefix.r16m` from `tewtal/snes-pcm-streaming`), a Stage-1 `$4218–$421F` controller-register bootloader (`$00:1E00`), and a Stage-2 `$4016` serial stream that loads our `2,021 B` 65C816 neural engine directly into `$7F:A000` and enters `GameMode $12` (`$00:A59C`) on an unmodified ROM (`lsnes` / real SNES TASBot replay format; physical SNES hardware testing not yet published).

---

## Verified Specifications

| Metric | Verified Value (`Super Mario World (USA).sfc`, Mesen 2 SNES) |
| --- | --- |
| Neural Architecture | 2-layer INT8/UINT4 MLP (`FC1 16 -> 16 ReLU >> 4` + `FC2 16 -> 8 Argmax`), **`408` quantized parameters (`408 B`)** |
| Hardware Arithmetic | Real SNES Ricoh 5A22 8×8 unsigned hardware multiplier (`$4202` × `$4203` -> `$4216/$4217` with 8-cycle wait) |
| Training Quality (all 2,048 states) | **`39.7%`** exact match (vs `12.5%` uniform / `18.8%` majority baselines), **`8/8`** classes, **`2.86b / 3.00b`** entropy, **`0/256`** raw double-pit violations |
| 65C816 Engine Footprint | **`2,021 B`** (`909 B` NMI-masked 65C816 code + `408 B` weights + `704 B` Map16 templates) |
| Stage Seed Space | 16-bit Galois LFSR (`$B400` poly) mixed with `$7E:0013` + stage count, forced odd -> `32,768` distinct starting seeds |
| Forged Stage Size | **14 full SMW screens** (Screens 1..14 = `224` columns × `11` rows = **`2,464` Map16 tiles = `4,928 B`** written directly into `$7EC800/$7FC800`; Screen 0 spawn and Goal Gate preserved) |
| Forge Time (Mesen 2 SNES) | **`80.8 ms – 84.4 ms`** (`1.74M–1.81M` 21.48 MHz master clocks ≈ 5 frames, during level-load blackout) |
| Python ↔ 65C816 Parity | **`100.000%`** exact-seed (zero brute-force) bit parity across all `2,464` Map16 tiles (`4,928 B`) + final 16-bit Galois LFSR across multiple unique stages |
| SMW Low-WRAM Safety | **`0` bytes** of `$7E:0000–$7E:1FFF` modified; full `P/DBR/A16/X16/Y16` context preserved |

---

## Quickstart

Place your legally dumped headerless `Super Mario World (USA).sfc` (`524,288 B`, SHA-1 `6b47bb75d16514b6a476aa0c73a683a2a4c18765`) inside the gitignored `roms/` directory.

### Prerequisites
- `python3`, `numpy`, `torch` (for training/verification)
- Mesen 2 (`/Applications/Mesen.app/Contents/MacOS/Mesen` or `MESEN_BIN=...`)

### Commands

```bash
# 1. Retrain the 408-byte 2-layer 65C816 neural network from scratch
python3 src/train_smw_neural.py

# 2. Mode 1: Verify unmodified-ROM In-WRAM 65C816 execution in Mesen 2 SNES
python3 src/smw_mesen_runner.py --rom "roms/Super Mario World (USA).sfc"

# 3. Mode 2: Build a standalone playable 512 KiB LoROM cartridge for Mesen 2 / real SNES
python3 src/patch_smw.py \
  --base-rom "roms/Super Mario World (USA).sfc" \
  --out "roms/smw_neural_infinite.sfc"

# 4. Build pure-controller .r16m SMW ACE movie (lsnes / TASBot replay format)
python3 src/build_smw_pure_ace_r16m.py --out roms/smw_pure_ace_neural.r16m

# 5. Record 1280x720 H.264 showcase video from cycle-accurate Mesen 2 SNES
python3 scripts/record_smw_showcase.py --out roms/smw_neural_x_60s.mp4

# 6. Run full 6-stage from-scratch clean-room verification
bash scripts/verify_from_scratch.sh
```

---

## Clean-Room Legal Notice

This repository contains **zero copyrighted Nintendo ROM bytes, tiles, sprites, music, or level data**. Users must supply their own legally dumped `Super Mario World (USA).sfc` locally.

Licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 Marsmensch`). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for third-party TAS input attribution.
