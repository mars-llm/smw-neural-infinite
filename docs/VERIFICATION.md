<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# Verification & Reproducibility Dossier — SMW Neural Infinite

This document maps every technical claim to its exact executable check, measured Mesen 2 SNES results, and explicit limitations.

## 1. Claim-to-Code Verification Matrix

| Claim | Source File | Verification Method | Result & Scope |
| --- | --- | --- | --- |
| Clean-room repository hygiene (forbidden extensions, known USA ROM hashes, MIT headers, local home paths across all tracked text/docs in both working tree and Git index) | `scripts/check_clean_room.py` | Stage 1 of `verify_from_scratch.sh` | **PASS** (`roms_tracked=0`, index blobs + working tree checked; automated check does not formally prove absence of arbitrary byte fragments) |
| 658-byte Gravity-Aligned Bottom-to-Top 65C816 MLP trains from scratch (`0 B` inference templates) | `src/train_smw_neural.py` | Stage 2 of `verify_from_scratch.sh` | **PASS** (`92.2%` held-out acc vs `78.9%` same-split row-majority = `+13.3 pp`, `10/10` classes; 32-seed closed-loop eval: `10/32 (31.2%)` raw -> `32/32 (100.0%)` repaired swept parabolic Big-Mario **terrain-only** reachability [enemies excluded], `23/32 (71.9%)` raw -> `32/32 (100.0%)` measured repaired pipe integrity, `1.56%` guardrail edits of `1,120` neural cells + `224` deterministic auto-dirt/sky = `1,344` Map16 tiles, `224/224` unique screens, `0/224` aligned & `0/224` stride-1 sliding overlap, `24.3/160` mean stride-1 NN Hamming distance, `6.3` spawned enemies/stage with `111` elevated) |
| Bit-exact 65C816 ↔ Python Map16 parity on unmodified USA ROM (direct `GM $12` WRAM injection) | `src/smw_mesen_runner.py` | Stage 4 in cycle-accurate Mesen 2 SNES | **PASS** (`1,344/1,344` Map16 tiles = `2,688 B`, `22/1,120` & `23/1,120` edits, exact seed + LFSR, `1.31 s` Stage 2 @ 21.48 MHz; Stage 4 verifies parity & uniqueness, not ACE or goal completion) |
| Clean-room `SMW2` bundle, production JS↔Python `patchSmwBytes` + full 3-seed `112-col` (`3,360`-cell) neural rollout parity, double-patch rejection, USA live Stage 1 Goal → Stage 2 start Mesen 2 test, and synthetic Bank-`$0E`/PAL-SMC relocation | `src/patch_smw.py`, `web/index.html` | Stage 5 (`--self-test-regions` + Node.js + Mesen 2) | **PASS** (real USA Rev 0: unassisted Stage 1 Goal Tape clear → Overworld re-entry → Stage 2 start & `1,344/1,344` tile parity on both stages with 0 Lua memory writes; `0`-diff JS↔Python patcher + 3-seed 112-col neural rollout + double-patch rejection; JP Bank `$0E` & PAL SMC verified on synthetic USA-derived layouts only — real JP/PAL dumps pending) |
| Controller-only Yoshi's Island 2 ACE reaches `PC = $00:4A15` in Mesen 2 (observed in showcase/launcher) | `src/smw_auto_ace_play.py`, `scripts/record_smw_showcase.py` | Live Mesen 2 run on unmodified `Super Mario World (USA).sfc` | **OBSERVED** (`f=3337`, `poll=3722`, `PC=$00:4A15`; not part of `verify_from_scratch.sh`; Mesen Lua bridges WRAM payload from `$00:4A15` onward) |
| 100% original 65C816 Pixel-Art Splash Logo on SNES PPU Mode 0 (with `$4212 & $01` Auto-Joypad poll) | `src/smw_splash_65816.py` | Live Mesen 2 PPU capture (`75` frames = `2.5 s` in `smw_neural_x_60s.mp4`) | **PASS** (clean Mode-0 PPU render & recovery into SMW `PrepareLevel`) |
| Deterministic single-stage `.r16m` pure-controller ACE movie build (`DBR=$00`, `SP=$01FF`, `JML $00:806D`) | `src/build_smw_pure_ace_r16m.py` | Stage 6 `cmp -s` bit-for-bit check | **PASS (build determinism only)** — single-stage proof-of-concept; does not yet install a persistent WRAM `GM $0B`/`GM $12` endless hook and has not been replayed end-to-end in `lsnes` |

## 2. Explicit Scope & Technical Honesty Disclosures

1. **Physical SNES Hardware:** All live execution, PPU captures, and cycle counts were verified in cycle-accurate **Mesen 2 SNES**. Testing on a physical 1990 SNES-001 console has not yet been performed.
2. **Mesen 2 Lua Bridge at `PC = $00:4A15` (Mode 1 & Showcase):**
   - On an unmodified `Super Mario World (USA).sfc` in Mesen 2, pure controller inputs (`data/smw_ace_prefix.r16m` aligned to Yoshi's Island 2 `gm=$14`) execute the authentic Double-Yoshi + Growing-Vine + Chargin'-Chuck glitch and escape ROM execution at `PC = $00:4A15` (`f=3337`, `poll=3722`).
   - Because Mesen 2's open-bus `$4A15..$7FFF` slide reaches `$00:8000` before scanline 225 (rather than intercepting NMI MDR into `$4218` as on `lsnes`/TAStm32), our Mesen 2 Mode 1 launcher (`src/smw_auto_ace_play.py`) and showcase recorder (`scripts/record_smw_showcase.py`) catch `exec $00:4A15` in Lua, write the `3,851 B` 65C816 payload into WRAM (`$7F:A000`), hook `GM $12` (`$00:A59C`), and assist HUD (`ENDLESS`) / stage-chain transitions. Mode 2 (`smw_neural_infinite.sfc`) runs natively with zero Lua (`GM $12` neural forge + static `"ENDLESS"` badge + `GM $0B -> $10` retry hook).
3. **Multi-Region Scope:** Mode 2 (`src/patch_smw.py` & `web/index.html`) verifies the input LoROM checksum, dynamically discovers `GM $0B`/`GM $12` handlers and unused `$FF` caves, and checks for a unique `"MARIO"` + 7-blank-tile status-bar signature. Live Mesen 2 verification was run on a real `Super Mario World (USA).sfc` dump; shifted Bank-`$0E` and PAL `.smc` layouts were tested via synthetic USA-derived ROM mutations (`--self-test-regions`), not real JP/PAL dumps.
4. **Browser Patcher vs. Opt-In CDN Snes9x WASM:** On page load, `web/index.html` enforces a strict Content Security Policy, fetches only its same-origin `./smw_patch_payload.bin` bundle (zero third-party requests), and runs all ROM validation, patching, and live 112-column neural preview locally. Clicking *Play in Browser* opts into loading the SHA-384 SRI-pinned `nostalgist@0.17.1` JS wrapper from `cdn.jsdelivr.net`, which in turn fetches the RetroArch Snes9x WASM core (not individually SRI-pinned) in the same browser tab; users requiring strict offline air-gapping should use the *Download `.sfc`* button with local Mesen 2.
5. **Showcase Video Pacing & Sidebar Reconstruction:** Mesen 2's headless `--testRunner` Lua API does not expose an SPC700 audio buffer, so `roms/smw_neural_x_60s.mp4` (`50.5 s`, `1280×720 30 FPS`, `75` splash frames = `2.5 s`) is video-only. Gameplay in the video is driven by the recorder's autoplay bot (`AUTOPLAY DEMO` pad badge), with a `540`-frame fallback transition for Stage 2/3 showcase pacing; the ACE moment is held for 65 frames (`~2.17 s`), transition frames are omitted, speedups (`4x`, `5x`, `1x`) are labeled in the HUD, and the right-hand NN activation graph (`65C816 NN (SEED REPLAY)`) is a bit-exact Python seed reconstruction of the 65C816 weights.

## 3. One-Command Reproduction

```bash
bash scripts/verify_from_scratch.sh
```
