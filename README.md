<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# SMW Neural Infinite

Clean-room **per-tile direct 65C816 neural level generator** (zero column templates), custom SNES PPU Pixel-Art Splash Logo, 4 visual biomes, and multi-region dynamic signature patcher for a legally dumped 1990 *Super Mario World* (USA, Japan, or Europe/PAL, `524,288 B` LoROM) SNES cartridge.

## What It Does

1. **Real 1990 Yoshi's Island 2 ACE Glitch (`--ace` mode, `0 / 524,288 B` ROM patched):** Pure controller inputs boot an unmodified *Super Mario World (USA)* ROM, enter Yoshi's Island 2, and trigger the real sprite-table ACE exploit (`PC = $00:4A15`).
2. **Visible New 65C816 Code on the SNES PPU:** Before handing control to the player, our 65C816 code switches the SNES PPU into Mode 0, uploads 100% original 2bpp VRAM tiles + CGRAM palettes, and renders a full-screen **`NEURAL SMW // 65C816 AI ENGINE INJECTED! // > PRESS START TO PLAY <`** Pixel-Art Splash Logo directly on the 1990 SNES screen.
3. **Per-Tile Direct 65C816 Neural Level Generator (`0 B` Column Templates, `1,120` Neural Inferences/Stage):** A 2-layer INT7/INT5 autoregressive spatial MLP (`16 -> 24 ReLU -> 9`, **`633 B`** quantized weights) predicts every individual `(row, col)` Map16 tile directly across all 7 neural screens (`112 cols × 10 playable rows = 1,120` tiles + auto-filled dirt = `1,344` Map16 tiles) using the real SNES Ricoh 5A22 hardware multiplier (`$4202/$4203 -> $4216/$4217`). A tiny minimal guardrail touches only **`0.01%`** of tiles (`99.99%` raw untouched neural output).
4. **True Endless 4-Biome Loop & Multi-Region Cartridge Support:** Clearing the Giant Goal Gate & Goal Tape (`$7B`) on Screen 8 chains directly into the next neural stage (`GM $0B -> $10`, zero Overworld kick-out) across 4 distinct native SMW biomes (`Emerald Forest`, `Misty Golden Highlands`, `Azure Sky-Island`, `Starlight Twilight`) while displaying **`ENDLESS`** and **`★ × N`** in SMW's Layer-3 status bar. Mode 2 dynamically scans Bank `$00` for `LDA $0100; JSL ExecutePtr` and relocates the 65C816 engine into unused `$FF` caves across **USA, Japan (1990), and Europe/PAL (Rev 0 & Rev 1)** `.sfc`/`.smc` ROMs.

---

## Delivery Modes

| Mode | ROM Bytes Patched | How It Works |
| --- | --- | --- |
| **Mode 1 — Autonomous Glitch-to-Player (`./scripts/play.sh --ace`)** | **`0 / 524,288 B`** | Plays the real Yoshi's Island 2 ACE glitch (`PC = $00:4A15`) on an unmodified USA stock ROM in Mesen 2, loads our `3,621 B` per-tile 65C816 engine into zero-write WRAM (`$7F:A000`), displays the Pixel-Art Splash Logo, and hands 100% live controller input to you. |
| **Mode 2 — Multi-Region 512 KiB LoROM Cartridge (`src/patch_smw.py` & `web/index.html`)** | **4 B GM hooks + 17 B Bank `$00` tramps + Bank `$0F`/`$0E` `$FF` cave** | Dynamically discovers `GM $12` & `GM $0B` handlers and relocates the `3,621 B` per-tile 65C816 Neural Engine across **USA, Japan (1990), and Europe/PAL (Rev 0/1)** `.sfc` (`524,288 B`) and `.smc` (`524,800 B`) cartridges with valid SNES LoROM checksum. |
| **Mode 3 — Pure-Controller `.r16m` ACE Movie (`src/build_smw_pure_ace_r16m.py`)** | **`0 / 524,288 B`** | Concatenates the MIT-licensed `tewtal/snes-pcm-streaming` prefix (`data/smw_ace_prefix.r16m`), Stage-1 `$4218` bootloader, and Stage-2 `$4016` serial stream (`lsnes` / real SNES TASBot replay format). |

---

## Verified Specifications

See [docs/VERIFICATION.md](docs/VERIFICATION.md) for full reproducibility commands, Mesen 2 measurements, and explicit hardware-testing disclosures.

| Metric | Verified Value (Mesen 2 SNES) |
| --- | --- |
| Neural Network | Per-Tile Autoregressive Spatial MLP (`16 -> 24 ReLU -> 9` direct Map16 classes), **`633 B`** weights, **`0 B`** column templates |
| Raw Neural Quality (32-stage rollout) | **`99.3%`** per-tile accuracy (vs `82.8%` row-majority), **`9/9`** tile classes, **`100.0%`** raw playability, **`100.0%`** raw pipe integrity, **`0.01%`** guardrail edit rate |
| Hardware Multiplier | Real SNES Ricoh 5A22 8×8 unsigned multiplier (`$4202` × `$4203` -> `$4216/$4217`) on Layer 2; binary zero-skip add/sub on Layer 1 |
| 65C816 Engine Footprint | **`3,621 B`** (Per-Tile Neural Forge + Minimal Guardrail + Pixel-Art Splash Logo + 4-Biome Rotator + Native `GM $0B` Endless Hook + `633 B` weights) |
| Forge Latency (1,120 neural tiles) | **`1.23 s`** (`26.33M` master cycles @ 21.48 MHz on Stage 2+) |
| Python ↔ 65C816 Parity | **`100.000%`** exact-seed bit parity across all `1,344` Map16 tiles (`2,688 B`) + final 16-bit Galois LFSR |
| Clean-Room Web Bundle | `web/smw_patch_payload.bin` (`SMW2` relocatable bundle, `3,683 B`, zero Nintendo bytes, `0`-diff bit-identical to `src/patch_smw.py`) |

---

## Quickstart

Place your legally dumped `Super Mario World` `.sfc` (`524,288 B`) or `.smc` (`524,800 B`) inside the gitignored `roms/` directory.

```bash
# Option A: Autonomous Glitch -> Pixel-Art Splash Logo -> Live Human Play on 0-byte unmodified USA ROM (Mesen 2)
./scripts/play.sh --ace "roms/Super Mario World (USA).sfc"

# Option B: Interactive Web Demo & Local Multi-Region Drag-and-Drop Patcher (http://127.0.0.1:4176/)
./scripts/play.sh --web

# Option C: Build & launch standalone 512 KiB True-Endless LoROM cartridge (USA / Japan / PAL)
./scripts/play.sh "roms/Super Mario World (USA).sfc"

# Run full 6-stage from-scratch clean-room verification
bash scripts/verify_from_scratch.sh
```

---

## Clean-Room Legal Notice

This repository contains **zero copyrighted Nintendo ROM bytes, tiles, sprites, music, or level data**. Users must supply their own legally dumped *Super Mario World* ROM locally.

Licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 Marsmensch`). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for third-party TAS input attribution.
