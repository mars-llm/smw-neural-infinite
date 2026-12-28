<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# SMW Neural Infinite

Clean-room 65C816 neural level generator for a legally dumped 1990 *Super Mario World* (USA, `524,288 B` LoROM) SNES cartridge.

## Overview

Every time Mario enters a horizontal stage, the SNES 65C816 CPU runs a 2-layer INT8/UINT4 neural network on the real Ricoh 5A22 hardware multiplier (`$4202/$4203 -> $4216/$4217`). In **~39–43 ms (~2.4 frames)** during the `GameMode $12` black-screen load, the engine writes 7 new Map16 screens, spawns terrain-matched enemies into WRAM, and builds an authentic **Giant Goal Gate + moving Goal Tape (`$7B`)** on Screen 8.

### Clear Player Handover

When the level fades in on Screen 0, two in-game cues signal that the 65C816 neural forge is complete and **you have full 60 FPS control**:

- SMW's top status bar updates `★ × N` (`$7E:0F48`) to the live neural stage number (`★ × 1`, `★ × 2`, `★ × 3`, ...).
- SMW plays the **1-UP ready chime** (`$7E:1DFC = $05`).

Beat Screen 8's Goal Tape to return to the Overworld and enter the next stage for a fresh neural layout.

---

## Delivery Modes

1. **Mode 1 — Unmodified-ROM In-WRAM 65C816 Engine (`src/smw_mesen_runner.py`, `0 / 524,288 B` ROM patched):** Loads the `2,428 B` NMI-masked 65C816 neural engine into verified zero-write SNES WRAM (`$7F:A000–$7F:A97B`, state at `$7F:B000–$7F:B0FF`, generated sprite list at `$7F:B100–$7F:B1FF`) and invokes `JSL $7FA000` at `GameMode $12` (`$00:A59C`).
2. **Mode 2 — Clean-Room 2-Byte Surgical LoROM Patcher (`src/patch_smw.py` & `web/index.html`):** Places the `2,428 B` 65C816 neural engine in verified unused `$FF` space in Bank `$0F` (`$0F:EF90`), writes a 7-byte trampoline (`JSL $0FEF90; JMP $A59C`) in Bank `$00` (`$00:BA4D`), updates only the 2-byte `GameMode $12` pointer at `$00:934D`, and recomputes the SNES LoROM header checksum. Also ships a **zero-install local browser drag-and-drop patcher (`web/index.html` + `2,487 B` `SMW1` bundle)** that produces a byte-for-byte identical `524,288 B` `.sfc` cartridge locally with zero uploads.
3. **Mode 3 — Pure-Controller-Input `.r16m` SMW ACE Movie Compiler (`src/build_smw_pure_ace_r16m.py`):** Concatenates the MIT-licensed Yoshi's Island 2 `$4218` ACE prefix (`data/smw_ace_prefix.r16m` from `tewtal/snes-pcm-streaming`), a Stage-1 `$4218–$421F` controller bootloader (`$00:1E00`), and a Stage-2 `$4016` serial stream (`lsnes` / TASBot replay format; physical SNES hardware testing not yet published).

---

## Verified Specifications

| Metric | Verified Value (`Super Mario World (USA).sfc`, Mesen 2 SNES) |
| --- | --- |
| Neural Architecture | 2-layer INT8/UINT4 MLP (`FC1 16 -> 16 ReLU >> 4` + `FC2 16 -> 8 Argmax`), **`408` quantized parameters (`408 B`)** |
| Hardware Arithmetic | Real SNES Ricoh 5A22 8×8 unsigned hardware multiplier (`$4202` × `$4203` -> `$4216/$4217` with 8-cycle wait) |
| Training Quality (all 2,048 states) | **`39.7%`** exact match (vs `12.5%` uniform / `18.8%` majority), **`8/8`** classes, **`2.86b / 3.00b`** entropy, **`0/256`** raw double-pit violations |
| 65C816 Engine Footprint | **`2,428 B`** (`1,312 B` NMI-masked 65C816 code + `408 B` weights + `704 B` Map16 templates + `4 B` alignment) |
| Stage Layout (10 Screens) | Screen 0 spawn pad + **Screens 1..7 neural terrain (`28` chunks = `1,232` Map16 tiles = `2,464 B`)** + **Screen 8 Giant Goal Gate & Goal Tape (`$7B`)** + Screen 9 victory runway |
| Enemy Spawning | Terrain-matched 65C816 WRAM sprite list (`$7F:B100` -> `$7E:00CE..$00D0`): Red Koopas (`$05`) on elevated ledges, Koopas/Goombas/Rexes on flat runs, zero enemies on pipes/pits |
| Forge Time (Mesen 2 SNES) | **`38.95 ms – 42.98 ms`** (~2.4 frames, during level-load blackout) |
| Python ↔ 65C816 Parity | **`100.000%`** exact-seed bit parity across all `1,232` Map16 tiles (`2,464 B`) + final 16-bit Galois LFSR |
| Clean-Room Browser Patcher | `web/index.html` + `web/smw_patch_payload.bin` (`2,487 B`, zero Nintendo bytes, byte-for-byte identical to `src/patch_smw.py`) |

---

## Quickstart

Place your legally dumped `Super Mario World (USA).sfc` (`524,288 B`, SHA-1 `6b47bb75d16514b6a476aa0c73a683a2a4c18765`) inside the gitignored `roms/` directory.

### Fastest Ways to Play

```bash
# Option A: One-command local patch & launch in Mesen 2
./scripts/play.sh "roms/Super Mario World (USA).sfc"

# Option B: Zero-install local browser drag-and-drop patcher (http://127.0.0.1:4176/)
./scripts/play.sh --web
```

### Build & Verification Commands

```bash
# 1. Retrain the 408-byte 2-layer 65C816 neural network from scratch
python3 src/train_smw_neural.py

# 2. Mode 1: Verify unmodified-ROM In-WRAM 65C816 execution in Mesen 2 SNES
python3 src/smw_mesen_runner.py --rom "roms/Super Mario World (USA).sfc"

# 3. Mode 2: Build a standalone playable 512 KiB LoROM cartridge + clean-room web bundle
python3 src/patch_smw.py \
  --base-rom "roms/Super Mario World (USA).sfc" \
  --out "roms/smw_neural_infinite.sfc" \
  --emit-patch-bundle web/smw_patch_payload.bin

# 4. Mode 3: Build pure-controller .r16m SMW ACE movie (lsnes / TASBot replay format)
python3 src/build_smw_pure_ace_r16m.py --out roms/smw_pure_ace_neural.r16m

# 5. Record 1280x720 H.264 showcase video (boot -> Stage 1 -> Goal Tape -> Stage 2)
python3 scripts/record_smw_showcase.py --out roms/smw_neural_x_60s.mp4

# 6. Run full 6-stage from-scratch clean-room verification
bash scripts/verify_from_scratch.sh
```

---

## Clean-Room Legal Notice

This repository contains **zero copyrighted Nintendo ROM bytes, tiles, sprites, music, or level data**. Users must supply their own legally dumped `Super Mario World (USA).sfc` locally.

Licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 Marsmensch`). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for third-party TAS input attribution.
