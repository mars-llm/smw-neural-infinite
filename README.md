<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# SMW Neural Infinite

Clean-room 65C816 neural level generator, custom SNES PPU Pixel-Art Splash Logo, and 4-biome endless engine for a legally dumped 1990 *Super Mario World* (USA, `524,288 B` LoROM) SNES cartridge.

## What It Does

1. **Real 1990 Yoshi's Island 2 ACE Glitch (`--ace` mode, `0 / 524,288 B` ROM patched):** Pure controller inputs boot an unmodified *Super Mario World (USA)* ROM, enter Yoshi's Island 2, and trigger the real sprite-table ACE exploit (`PC = $00:4A15`).
2. **Visible New 65C816 Code on the SNES PPU:** Before handing control to the player, our 65C816 code switches the SNES PPU into Mode 0, uploads 100% original 2bpp VRAM tiles + CGRAM palettes, and renders a full-screen **`NEURAL SMW // 65C816 AI ENGINE INJECTED! // > PRESS START TO PLAY <`** Pixel-Art Splash Logo directly on the 1990 SNES screen.
3. **Live 65C816 Neural Level Generator (`~42 ms` per stage):** A 2-layer INT8/UINT4 MLP (`16 -> 16 ReLU -> 8`, `408 B` weights) executes on the real SNES Ricoh 5A22 hardware multiplier (`$4202/$4203 -> $4216/$4217`) to forge 7 neural screens (`28` chunks = `1,232` Map16 tiles = `2,464 B`), terrain-matched WRAM enemies, and an authentic Giant Goal Gate + Goal Tape (`$7B`) on Screen 8.
4. **True Endless 4-Biome Loop:** Clearing the Goal Tape chains directly into the next neural stage without returning to the Overworld, rotating across 4 distinct native SMW visual biomes (`Emerald Forest`, `Misty Golden Highlands`, `Azure Sky-Island`, `Starlight Twilight`) while displaying **`ENDLESS`** and **`★ × N`** directly in SMW's Layer-3 status bar.

---

## Delivery Modes

| Mode | ROM Bytes Patched | How It Works |
| --- | --- | --- |
| **Mode 1 — Autonomous Glitch-to-Player (`./scripts/play.sh --ace`)** | **`0 / 524,288 B`** | Plays the real Yoshi's Island 2 ACE glitch (`PC = $00:4A15`) on an unmodified stock ROM in Mesen 2, loads our `3,753 B` 65C816 engine into zero-write WRAM (`$7F:A000`), displays the Pixel-Art Splash Logo, and hands 100% live controller input to you. |
| **Mode 2 — Standalone 512 KiB LoROM Cartridge (`src/patch_smw.py` & `web/index.html`)** | **4 B GM hooks + 17 B Bank `$00` tramps + Bank `$0F` `$FF` free space** | Installs the exact same 65C816 Neural Engine, Pixel-Art Splash Logo, 4-biome rotator, and native `GM $0B -> $10` true-endless hook into unused `$FF` space. Stays exact `524,288 B` with valid SNES LoROM checksum. Accepts both `.sfc` (`524,288 B`) and SMC-headered `.smc` (`524,800 B`). |
| **Mode 3 — Pure-Controller `.r16m` ACE Movie (`src/build_smw_pure_ace_r16m.py`)** | **`0 / 524,288 B`** | Concatenates the MIT-licensed `tewtal/snes-pcm-streaming` prefix (`data/smw_ace_prefix.r16m`), Stage-1 `$4218` bootloader, and Stage-2 `$4016` serial stream (`lsnes` / real SNES TASBot replay format). |

---

## Verified Specifications

See [docs/VERIFICATION.md](docs/VERIFICATION.md) for full reproducibility commands, Mesen 2 measurements, and explicit hardware-testing disclosures.

| Metric | Verified Value (`Super Mario World (USA).sfc`, Mesen 2 SNES) |
| --- | --- |
| Neural Network | 2-layer INT8/UINT4 MLP (`FC1 16->16 ReLU >> 4` + `FC2 16->8 Argmax`), **`408 B`** quantized weights |
| Hardware Multiplier | Real SNES Ricoh 5A22 8×8 unsigned multiplier (`$4202` × `$4203` -> `$4216/$4217`) |
| 65C816 Engine Footprint | **`3,753 B`** (Neural Forge + Pixel-Art Splash Logo + 4-Biome Rotator + Native `GM $0B` Endless Hook + `408 B` weights + `704 B` Map16 templates) |
| Forge Latency (Stage 2+) | **`42.67 ms`** (~2.5 frames on 21.48 MHz 65C816) |
| Python ↔ 65C816 Parity | **`100.000%`** exact-seed bit parity across all `1,232` Map16 tiles (`2,464 B`) + final 16-bit Galois LFSR |
| Clean-Room Web Bundle | `web/smw_patch_payload.bin` (`~3.8 KiB`, zero Nintendo bytes, verified bit-for-bit identical to `src/patch_smw.py`) |

---

## Quickstart

Place your legally dumped `Super Mario World (USA).sfc` (`524,288 B`) or `.smc` (`524,800 B`) inside the gitignored `roms/` directory.

```bash
# Option A: Autonomous Glitch -> Pixel-Art Splash Logo -> Live Human Play on 0-byte unmodified ROM (Mesen 2)
./scripts/play.sh --ace "roms/Super Mario World (USA).sfc"

# Option B: Interactive Web Demo & Local Drag-and-Drop Patcher (http://127.0.0.1:4176/)
./scripts/play.sh --web

# Option C: Build & launch standalone 512 KiB True-Endless LoROM cartridge in Mesen 2
./scripts/play.sh "roms/Super Mario World (USA).sfc"

# Run full 6-stage from-scratch clean-room verification
bash scripts/verify_from_scratch.sh
```

---

## Clean-Room Legal Notice

This repository contains **zero copyrighted Nintendo ROM bytes, tiles, sprites, music, or level data**. Users must supply their own legally dumped `Super Mario World (USA)` ROM locally.

Licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 Marsmensch`). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for third-party TAS input attribution.
