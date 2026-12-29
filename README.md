<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# SMW Neural Infinite

Clean-room **phase-free per-tile 65C816 neural level & enemy generator** (zero column templates, zero fixed 4-column phase counters), custom SNES PPU Pixel-Art Splash Logo, 4 visual/musical SMW biomes, and multi-region dynamic signature patcher for a legally dumped 1990 *Super Mario World* (USA, Japan, or Europe/PAL, `524,288 B` LoROM) SNES cartridge.

## What It Does

1. **Real 1990 Yoshi's Island 2 ACE Glitch (`--ace` mode, `0 / 524,288 B` ROM patched):** Pure controller inputs boot an unmodified *Super Mario World (USA)* ROM, enter Yoshi's Island 2, and trigger the real sprite-table ACE exploit (`PC = $00:4A15`).
2. **Visible New 65C816 Code on the SNES PPU:** Before handing control to the player, our 65C816 code switches the SNES PPU into Mode 0, uploads 100% original 2bpp VRAM tiles + CGRAM palettes, and renders a full-screen **`NEURAL SMW // 65C816 NEURAL LIVE! // > PRESS START TO PLAY <`** Pixel-Art Splash Logo directly on the 1990 SNES screen (with proper `$4212 & $01` Auto-Joypad polling).
3. **Phase-Free Per-Tile 65C816 Neural Terrain & Enemy Generator (`0 B` Column Templates, `0%` Training Overlap):** A 2-layer INT7/INT5 2D causal bottom-to-top MLP (`16 -> 24 ReLU -> 10`, **`658 B`** quantized weights) predicts every individual `(row, col)` Map16 tile **and** neural enemy placement (`ENEMY_SPOT`, Class 9) across all 7 screens (`1,120` direct neural inferences + auto-dirt = `1,344` Map16 tiles) using the real SNES Ricoh 5A22 hardware multiplier (`$4202/$4203 -> $4216/$4217`). A minimal 65C816 safety guardrail touches only **`1.56%`** of tiles, achieving **`32/32 (100.0%)`** strict collision-checked Big-Mario 2D BFS playability, **`100.0%`** unique screens (`224/224`), and **`0.00%`** training-window overlap.
4. **True Endless 4-Biome Loop (Palettes + Music) & Multi-Region Cartridges:** Clearing the Giant Goal Gate & Goal Tape (`$7B`) on Screen 8 chains directly into the next stage (`GM $0B -> $10`, zero Overworld kick-out), rotating 4 distinct native SMW palettes and 4 authentic SMW soundtracks (`$7E:1DFB`: Overworld `$02`, Athletic `$01`, Bonus/Sky `$08`, Cave `$05`) while displaying **`ENDLESS`** and **`★ × N`** (clamped `<= 99` to avoid the 100-star Bonus Game interrupt). Mode 2 dynamically discovers `LDA $0100; JSL ExecutePtr` and relocates the `3,854 B` engine across **USA, Japan (1990), and Europe/PAL (Rev 0 & Rev 1)** `.sfc`/`.smc` ROMs.

---

## Delivery Modes

| Mode | ROM Bytes Patched | How It Works |
| --- | --- | --- |
| **Mode 1 — Autonomous Glitch-to-Player (`./scripts/play.sh --ace`)** | **`0 / 524,288 B`** | Plays the real Yoshi's Island 2 ACE glitch (`PC = $00:4A15`) on an unmodified USA stock ROM in Mesen 2, loads our `3,854 B` phase-free 65C816 engine into zero-write WRAM (`$7F:A000`), displays the Pixel-Art Splash Logo, and hands 100% live controller input to you. |
| **Mode 2 — Multi-Region 512 KiB LoROM Cartridge (`src/patch_smw.py` & `web/index.html`)** | **4 B GM hooks + 17 B Bank `$00` tramps + Bank `$0F`/`$0E` `$FF` cave** | Dynamically discovers `GM $12` & `GM $0B` handlers and relocates the `3,854 B` 65C816 Neural Engine across **USA, Japan (1990), and Europe/PAL (Rev 0/1)** `.sfc` (`524,288 B`) and `.smc` (`524,800 B`) cartridges with valid SNES LoROM checksum. |
| **Mode 3 — Pure-Controller `.r16m` ACE Movie (`src/build_smw_pure_ace_r16m.py`)** | **`0 / 524,288 B`** | Concatenates the MIT-licensed `tewtal/snes-pcm-streaming` prefix (`data/smw_ace_prefix.r16m`), Stage-1 `$4218` bootloader (`DBR=$00`, `SP=$01FF`, `JML $00:806D`), and Stage-2 `$4016` serial stream (`lsnes` / TASBot replay format). |

---

## Verified Specifications

See [docs/VERIFICATION.md](docs/VERIFICATION.md) for full reproducibility commands, raw vs. repaired metrics, Mesen 2 measurements, and explicit hardware-testing disclosures.

| Metric | Verified Value (Mesen 2 SNES) |
| --- | --- |
| Neural Network | Phase-Free 2D Causal Per-Tile MLP (`16 -> 24 ReLU -> 10` tiles + neural enemies), **`658 B`** weights, **`0 B`** column templates |
| Raw vs. Repaired Quality (strict Big-Mario 2D BFS) | **`92.2%`** per-tile acc (vs `79.4%` row-majority, `+12.8 pp`), **`10/10`** classes, **`34.4%`** raw -> **`32/32 (100.0%)`** repaired Big-Mario playability, **`71.9%`** raw -> **`100.0%`** repaired pipe integrity, **`1.56%`** guardrail edits, **`6.3`** spawned neural enemies/stage (`111` elevated across 32 stages) |
| Novelty (224 generated screens) | **`224/224 (100.0%)`** unique screens, **`0/224 (0.00%)`** training-window overlap |
| Hardware Multiplier | Real SNES Ricoh 5A22 8×8 unsigned multiplier (`$4202` × `$4203` -> `$4216/$4217`) on Layer 2; binary zero-skip add/sub on Layer 1 |
| 65C816 Engine Footprint | **`3,854 B`** (Phase-Free Neural Forge + Neural Enemy Spawner + Collision/Headroom Guardrail + Pixel-Art Splash Logo + 4 Visual/Musical Biomes + Native `GM $0B` Endless Hook + `658 B` weights) |
| Forge Latency (1,120 neural tiles) | **`1.31 s`** (`28.24M` master cycles @ 21.48 MHz on Stage 2+) |
| Python ↔ 65C816 Parity | **`100.000%`** exact-seed bit parity across all `1,344` Map16 tiles (`2,688 B`) + final 16-bit Galois LFSR |
| Clean-Room Web App & Bundle | `web/index.html` (live 658 B neural biome preview + client-side patcher + opt-in in-browser Snes9x WASM player) + `web/smw_patch_payload.bin` (`SMW2` relocatable bundle, `3,956 B`, `0`-diff bit-identical to `src/patch_smw.py` verified by Node.js in Stage 5) |

---

## Quickstart

Place your legally dumped `Super Mario World` `.sfc` (`524,288 B`) or `.smc` (`524,800 B`) inside the gitignored `roms/` directory.

```bash
# Option A: Autonomous Glitch -> Pixel-Art Splash Logo -> Live Human Play on 0-byte unmodified USA ROM (Mesen 2)
./scripts/play.sh --ace "roms/Super Mario World (USA).sfc"

# Option B: Interactive Web Demo (live 658 B 65C816 weights) & Local Multi-Region Patcher (http://127.0.0.1:4176/)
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
