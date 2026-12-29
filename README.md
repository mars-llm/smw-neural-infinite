<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# SMW Neural Infinite

Clean-room **phase-free per-tile 65C816 neural level & enemy generator** (zero column templates at inference time, zero fixed 4-column phase counters), custom SNES PPU Pixel-Art Splash Logo, 4 visual/musical SMW biomes, and dynamic signature patcher for a legally dumped 1990 *Super Mario World* (`524,288 B` LoROM) SNES cartridge.

## What It Does

1. **Mode 1 — Yoshi's Island 2 ACE + Mesen 2 WRAM Bridge (`--ace` mode, `0 / 524,288 B` ROM patched):** Pure controller inputs boot an unmodified *Super Mario World (USA)* ROM, enter Yoshi's Island 2, and trigger the real 1990 sprite-table ACE exploit (`PC = $00:4A15`). Because Mesen 2's open-bus slide differs from `lsnes`/TAStm32 NMI MDR timing, Mesen 2 Lua catches `exec $00:4A15` to load the `3,851 B` 65C816 payload into untouched WRAM (`$7F:A000`, with zero ROM bytes patched) and invokes it on `GM $12` (see [docs/VERIFICATION.md](docs/VERIFICATION.md)).
2. **Visible New 65C816 Code on the SNES PPU:** Before handing control to the player, our 65C816 code switches the SNES PPU into Mode 0, uploads 100% original 2bpp VRAM tiles + CGRAM palettes, and renders a full-screen **`NEURAL SMW // 65C816 NEURAL LIVE! // > PRESS START TO PLAY <`** Pixel-Art Splash Logo directly on the 1990 SNES screen (with `$4212 & $01` Auto-Joypad polling).
3. **Phase-Free Per-Tile 65C816 Neural Terrain & Enemy Generator (`0 B` Inference Templates):** A 2-layer INT7/INT5 2D causal bottom-to-top MLP (`16 -> 24 ReLU -> 10`, **`658 B`** quantized weights, trained on synthetic procedural SMW-style stages) predicts every individual `(row, col)` Map16 tile **and** neural enemy placement (`ENEMY_SPOT`, Class 9) across 7 screens (`1,120` direct neural inferences + `224` deterministic auto-dirt/sky foundation cells = `1,344` Map16 tiles) using the real SNES Ricoh 5A22 hardware multiplier (`$4202/$4203 -> $4216/$4217`). A minimal 65C816 safety guardrail edits **`1.56%`** of the `1,120` neural cells, passing **`32/32 (100.0%)`** on our 32-seed swept parabolic Big-Mario **terrain-only** reachability BFS (enemies excluded) and **`32/32`** measured repaired pipe integrity.
4. **Endless 4-Biome Loop (Mode 2 Cartridge) & Dynamic Relocation:** In Mode 2 (`smw_neural_infinite.sfc`), every entry into Yoshi's Island 2 forges a brand-new 7-screen neural stage, rotating 4 SMW palettes and 4 SMW soundtracks (`$7E:1DFB`: `$02/$01/$08/$05`) while displaying **`ENDLESS`** (stamped into the static Layer-3 status bar) and **`★ × N`** (clamped `<= 99`). Clearing the Goal Tape returns cleanly to Yoshi's Island 2 on the Overworld for the next stage (and `GM $0B -> $10` skips the Overworld on retry). Live Mesen 2 verification covers **USA (NTSC-U) Rev 0**; shifted Bank-`$0E` and PAL `.smc` relocation paths are verified via synthetic USA-derived layout tests (`--self-test-regions`) pending real JP/PAL ROM dumps.

---

## Delivery Modes

| Mode | ROM Bytes Patched | How It Works |
| --- | --- | --- |
| **Mode 1 — ACE + Mesen 2 WRAM Bridge (`./scripts/play.sh --ace`)** | **`0 / 524,288 B`** | Pure controller inputs run the real Yoshi's Island 2 ACE glitch (`PC = $00:4A15`) on an unmodified USA stock ROM in Mesen 2; Mesen 2 Lua then bridges the `3,851 B` 65C816 engine into WRAM (`$7F:A000`), displays the Pixel-Art Splash Logo, assists HUD/stage-chain transitions, and hands live control to you. |
| **Mode 2 — Standalone 512 KiB LoROM Cartridge (`src/patch_smw.py` & `web/index.html`)** | **4 B GM hooks + 17 B Bank `$00` tramps + 14 B status bar + Bank `$0F`/`$0E` `$FF` cave** | Verifies input SNES LoROM checksum (rejecting already-patched ROMs), dynamically discovers `GM $12` & `GM $0B` handlers, relocates the `3,851 B` 65C816 Neural Engine, and recomputes the LoROM checksum. Live Mesen 2 Stage 5 verifies unassisted Stage 1 Goal Tape clear → Stage 2 start & `1,344/1,344` Map16 parity on both stages (0 Lua memory writes) on real USA Rev 0; synthetic Bank-`$0E`/PAL-SMC layouts verified by `--self-test-regions`. |
| **Mode 3 — Pure-Controller `.r16m` ACE Movie (`src/build_smw_pure_ace_r16m.py`)** | **`0 / 524,288 B`** | Single-stage proof-of-concept concatenating the MIT-licensed `tewtal/snes-pcm-streaming` prefix (`data/smw_ace_prefix.r16m`), Stage-1 `$4218` bootloader (`DBR=$00`, `SP=$01FF`, `JML $00:806D`), and Stage-2 `$4016` bit-0 serial stream (`lsnes`/TASBot format). Designed to invoke the engine once (build determinism verified only; end-to-end `lsnes` replay & persistent WRAM dispatcher hook pending). |

---

## Verified Specifications

See [docs/VERIFICATION.md](docs/VERIFICATION.md) for full reproducibility commands, exact verification scope, and explicit caveats.

| Metric | Verified Value (Mesen 2 SNES) |
| --- | --- |
| Neural Network | Phase-Free 2D Causal Per-Tile MLP (`16 -> 24 ReLU -> 10` tiles + neural enemies), **`658 B`** weights, **`0 B`** inference templates (supervised on synthetic procedural stages) |
| Held-Out Tile Accuracy (same-split baseline) | **`92.2%`** held-out teacher-forced per-tile acc vs. **`78.9%`** same-split row-majority (**`+13.3 pp`** lift), **`10/10`** classes |
| 32-Seed Closed-Loop Terrain & Pipe Metrics | **`10/32 (31.2%)`** raw -> **`32/32 (100.0%)`** repaired swept parabolic Big-Mario **terrain-only** reachability (enemies excluded); **`23/32 (71.9%)`** raw -> **`32/32 (100.0%)`** measured repaired pipe integrity; **`1.56%`** guardrail edits of `1,120` neural cells (`+224` deterministic auto-dirt/sky = `1,344` Map16 tiles); **`6.3`** spawned enemies/stage (`111` elevated) |
| Novelty (224 generated screens vs. 120-stage training corpus) | **`224/224 (100.0%)`** unique screens, **`0/224`** exact aligned overlap, **`0/224`** stride-1 sliding-window overlap, **`24.3 / 160`** mean stride-1 nearest-neighbor tile Hamming distance |
| Hardware Multiplier | Real SNES Ricoh 5A22 8×8 unsigned multiplier (`$4202` × `$4203` -> `$4216/$4217`) on Layer 2; binary zero-skip add/sub on Layer 1 |
| 65C816 Engine Footprint | **`3,851 B`** (`CLD`-safe, Phase-Free Neural Forge + Neural Enemy Spawner + Overlap-Safe Guardrail + Pixel-Art Splash Logo + 4 Visual/Musical Biomes + `GM $0B` Retry Hook + `658 B` weights) |
| Forge Latency (1,120 neural tiles) | **`1.31 s`** (`28.24M` master cycles @ 21.48 MHz on Stage 2+) |
| Python ↔ 65C816 Parity | **`100.000%`** exact-seed bit parity across all `1,344` Map16 tiles (`2,688 B`) + final 16-bit Galois LFSR |
| Clean-Room Web App & Bundle | `web/index.html` (same-origin bundle fetch only on load, 0 third-party requests until Play; full `3,360`-cell 3-seed 112-col JS neural rollout & `patchSmwBytes` verified `0`-diff vs. Python in Node.js Stage 5; CSP + SHA-384 SRI on the opt-in `nostalgist@0.17.1` JS wrapper, which fetches the Snes9x WASM core on Play) + `web/smw_patch_payload.bin` (`SMW2`, `3,951 B`) |

---

## Quickstart

Place your legally dumped `Super Mario World` `.sfc` (`524,288 B`) or `.smc` (`524,800 B`) inside the gitignored `roms/` directory.

```bash
# Option A: Mode 1 ACE + Mesen 2 WRAM Bridge on 0-byte unmodified USA ROM
./scripts/play.sh --ace "roms/Super Mario World (USA).sfc"

# Option B: Interactive Web App (live 658 B 65C816 weights + local patcher + opt-in Snes9x WASM)
./scripts/play.sh --web

# Option C: Build & launch standalone 512 KiB True-Endless LoROM cartridge
./scripts/play.sh "roms/Super Mario World (USA).sfc"

# Run full 6-stage from-scratch verification
bash scripts/verify_from_scratch.sh
```

---

## Clean-Room Legal Notice

This repository contains **zero copyrighted Nintendo ROM bytes, tiles, sprites, music, or level data**. Users must supply their own legally dumped *Super Mario World* ROM locally.

Licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 Marsmensch`). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for third-party TAS input attribution.
