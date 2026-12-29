<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# Verification & Reproducibility Dossier — SMW Neural Infinite

This document lists every technical claim, its exact verification command, measured Mesen 2 SNES results, and explicit caveats.

## 1. Claim-to-Code Verification Matrix

| Claim | Source File | Verification Method | Result |
| --- | --- | --- | --- |
| Zero Nintendo ROM bytes, tiles, assets, or local `/Users/` paths tracked in Git | `scripts/check_clean_room.py` | Stage 1 of `verify_from_scratch.sh` | **PASS** (`roms_tracked=0`, all source files MIT-licensed) |
| 658-byte Gravity-Aligned Bottom-to-Top 65C816 MLP trains from scratch (`0 B` templates, `0` `col & 3` phase) | `src/train_smw_neural.py` | Stage 2 of `verify_from_scratch.sh` + strict Big-Mario 2D BFS | **PASS** (`92.2%` per-tile acc vs `79.4%` row-majority = `+12.8 pp` lift, `10/10` classes; 32-seed eval: `34.4%` raw -> `32/32 (100.0%)` repaired Big-Mario BFS, `71.9%` raw -> `32/32` repaired pipe integrity, `1.56%` guardrail edits, `224/224` (`100.0%`) unique screens, `0/224` (`0.00%`) training overlap, `6.3` spawned enemies/stage with `111` elevated enemies) |
| Bit-exact Phase-Free 65C816 ↔ Python Map16 parity (Mode 1 unmodified ROM) | `src/smw_mesen_runner.py` | Stage 4 in cycle-accurate Mesen 2 SNES | **PASS** (`1,344/1,344` Map16 tiles = `2,688 B`, `22/1,120` & `23/1,120` edits, exact seed + LFSR, `1.31 s` Stage 2) |
| Multi-Region Dynamic Signature Patcher + Relocation (USA/JP/PAL, `.sfc`/`.smc`) | `src/patch_smw.py`, `web/index.html` | Stage 5 (`--self-test-regions` + Mesen 2 + automated Node.js JS parity) | **PASS** (`1,344/1,344` tiles in Mesen 2, Bank `$0E` relocation bit-identical to fresh assembly, automated Node.js JS↔Python `0` byte diffs) |
| Pure-controller Yoshi's Island 2 ACE reaches `PC = $00:4A15` in Mesen 2 | `src/smw_auto_ace_play.py`, `scripts/record_smw_showcase.py` | Live Mesen 2 run on unmodified `Super Mario World (USA).sfc` | **PASS** (`f=3337`, `poll=3722`, `PC=$00:4A15`) |
| 100% original 65C816 Pixel-Art Splash Logo on SNES PPU Mode 0 (with `$4212 & $01` Auto-Joypad poll) | `src/smw_splash_65816.py` | Live Mesen 2 PPU capture (`$2105=$00`, `$2106=$00`, VRAM `$0000/$1000`) | **PASS** (clean recovery into SMW `PrepareLevel`) |
| Native 65C816 4-biome rotation (Palettes `$7E:192E–$1930` + Music `$7E:1DFB/$0DDA`) + True Endless `GM $0B -> $10` | `src/smw_inram_65816.py`, `src/patch_smw.py` | Live Mesen 2 multi-stage run | **PASS** (4 visual/musical biomes, saturating stage counter, clamped `<= 99` Bonus Stars, 4-byte `'SMW3'` magic check) |
| Deterministic `.r16m` pure-controller ACE movie build (`DBR=$00`, `SP=$01FF`, `JML $00:806D`) | `src/build_smw_pure_ace_r16m.py` | Stage 6 `cmp -s` bit-for-bit check | **PASS** (identical bytes across two builds) |

## 2. Explicit Scope & Technical Honesty Disclosures

1. **Physical SNES Hardware:** All live execution, PPU captures, and cycle counts were verified in cycle-accurate **Mesen 2 SNES** (`--testRunner` and GUI). Testing on a physical 1990 SNES-001 console has not yet been performed.
2. **Mesen 2 vs. `lsnes` Open-Bus Handoff at `PC = $00:4A15`:**
   - On an unmodified `Super Mario World (USA).sfc` in Mesen 2, pure controller inputs (`data/smw_ace_prefix.r16m` aligned to Yoshi's Island 2 `gm=$14`) execute the authentic Double-Yoshi + Growing-Vine + Chargin'-Chuck glitch and escape ROM execution at `PC = $00:4A15` (`f=3337`, `poll=3722`).
   - Because Mesen 2's open-bus `$4A15..$7FFF` slide reaches `$00:8000` before scanline 225 (rather than intercepting NMI MDR into `$4218` as on `lsnes`/TAStm32), our Mesen 2 Mode 1 runner (`src/smw_auto_ace_play.py`) catches `exec $00:4A15` and loads the `3,854 B` phase-free 65C816 payload into zero-write WRAM (`$7F:A000`). The full pure-controller `.r16m` stream (`src/build_smw_pure_ace_r16m.py`) targets `lsnes` / TASBot replay hardware.
3. **Multi-Region Scope:** Mode 2 (`src/patch_smw.py` & `web/index.html`) dynamically discovers `GM $0B`/`GM $12` handlers and unused `$FF` caves across USA, Japan (1990), and Europe/PAL (Rev 0 & Rev 1) `.sfc`/`.smc` cartridges. Live Mesen 2 verification was run on a real `Super Mario World (USA).sfc` dump; shifted Japan (Bank `$0E` relocation) and Europe/PAL SMC layouts were verified via automated synthetic relocation tests (`--self-test-regions`), not real JP/PAL dumps. Mode 1 pure-controller ACE (`--ace`) uses a USA-timed `.r16m` TAS prefix.
4. **Mode-2 `"ENDLESS"` Status-Bar Stamp:** Mode 2 (`src/patch_smw.py` & `web/index.html`) dynamically stamps `"ENDLESS"` into the 7 unused blank tiles after `"MARIO"` in SMW's static Layer-3 status bar (`0` NMI overhead, never overwritten by score digits, visible in Mesen 2, bsnes, flash carts, and Browser Snes9x WASM).
5. **Showcase Video Audio & Pacing:** Mesen 2's headless `--testRunner` Lua API does not expose an SPC700 audio buffer, so `roms/smw_neural_x_60s.mp4` (`50.5 s`, `1280×720 30 FPS`, `75` splash frames = `2.5 s`) is video-only (no faked audio). Speed multipliers (`4x`, `5x`, `1x`) are explicitly labeled in the HUD.

## 3. One-Command Reproduction

```bash
bash scripts/verify_from_scratch.sh
```
