<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# Verification & Reproducibility Dossier — SMW Neural Infinite

This document lists every technical claim, its exact verification command, measured Mesen 2 SNES results, and explicit caveats.

## 1. Claim-to-Code Verification Matrix

| Claim | Source File | Verification Method | Result |
| --- | --- | --- | --- |
| Zero Nintendo ROM bytes, tiles, or assets tracked in Git | `scripts/check_clean_room.py` | Stage 1 of `verify_from_scratch.sh` | **PASS** (`roms_tracked=0`, all source files MIT-licensed) |
| 408-byte 2-layer INT8/UINT4 MLP trains from scratch | `src/train_smw_neural.py` | Stage 2 of `verify_from_scratch.sh` | **PASS** (`8/8` classes, `0/256` raw double-pit violations) |
| Bit-exact 65C816 ↔ Python Map16 parity (Mode 1 unmodified ROM) | `src/smw_mesen_runner.py` | Stage 4 in cycle-accurate Mesen 2 SNES | **PASS** (`1,232/1,232` Map16 tiles = `2,464 B`, exact seed + LFSR) |
| Bit-exact 65C816 ↔ Python Map16 parity (Mode 2 patched LoROM) | `src/patch_smw.py` | Stage 5 in cycle-accurate Mesen 2 SNES | **PASS** (`1,232/1,232` tiles, valid SNES checksum, `web/smw_patch_payload.bin` bit-identical) |
| Pure-controller Yoshi's Island 2 ACE reaches `PC = $00:4A15` in Mesen 2 | `src/smw_auto_ace_play.py`, `scripts/record_smw_showcase.py` | Live Mesen 2 run on unmodified `Super Mario World (USA).sfc` | **PASS** (`f=3337`, `poll=3722`, `PC=$00:4A15`) |
| 100% original 65C816 Pixel-Art Splash Logo on SNES PPU Mode 0 | `src/smw_splash_65816.py` | Live Mesen 2 PPU capture (`$2105=$00`, `$2106=$00`, VRAM `$0000/$1000`) | **PASS** (clean recovery into SMW `PrepareLevel`) |
| Native 65C816 4-biome rotation (`$7E:192E/$192F/$1930`) + True Endless `GM $0B -> $10` | `src/smw_inram_65816.py`, `src/patch_smw.py` | Live Mesen 2 multi-stage run | **PASS** (4 distinct biomes, zero Overworld kick-out) |
| Deterministic `.r16m` pure-controller ACE movie build | `src/build_smw_pure_ace_r16m.py` | Stage 6 `cmp -s` bit-for-bit check | **PASS** (identical bytes across two builds) |

## 2. Explicit Scope & Technical Honesty Disclosures

1. **Physical SNES Hardware:** All live execution, PPU captures, and cycle counts were verified in cycle-accurate **Mesen 2 SNES** (`--testRunner` and GUI). Testing on a physical 1990 SNES-001 console has not yet been performed.
2. **Mesen 2 vs. `lsnes` Open-Bus Handoff at `PC = $00:4A15`:**
   - On an unmodified `Super Mario World (USA).sfc` in Mesen 2, pure controller inputs (`data/smw_ace_prefix.r16m` aligned to Yoshi's Island 2 `gm=$14`) execute the authentic Double-Yoshi + Growing-Vine + Chargin'-Chuck glitch and escape ROM execution at `PC = $00:4A15` (`f=3337`, `poll=3722`).
   - Because Mesen 2's open-bus `$4A15..$7FFF` slide reaches `$00:8000` before scanline 225 (rather than intercepting NMI MDR into `$4218` as on `lsnes`/TAStm32), our Mesen 2 Mode 1 runner (`src/smw_auto_ace_play.py`) catches `exec $00:4A15` and loads the `3,753 B` 65C816 payload into zero-write WRAM (`$7F:A000`). The full pure-controller `.r16m` stream (`src/build_smw_pure_ace_r16m.py`) targets `lsnes` / TASBot replay hardware.
3. **ROM Support:** Stock *Super Mario World (USA Rev 0)* (`SHA-1 6b47bb75d16514b6a476aa0c73a683a2a4c18765`) is supported in both headerless `.sfc` (`524,288 B`) and SMC-headered `.smc` (`524,800 B`, auto-stripped) formats. Japanese and PAL revisions use different jump-table addresses and are intentionally rejected by the SHA-1 check.
4. **Showcase Video Audio & Pacing:** Mesen 2's headless `--testRunner` Lua API does not expose an SPC700 audio buffer, so `roms/smw_neural_x_60s.mp4` is video-only (no faked audio). Speed multipliers (`2x`, `3x`, `1x`) are explicitly labeled in the HUD.

## 3. One-Command Reproduction

```bash
bash scripts/verify_from_scratch.sh
```
