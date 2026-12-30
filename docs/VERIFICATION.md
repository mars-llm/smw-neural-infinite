<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# Verification & Reproducibility Dossier — SMW Neural Infinite

This dossier separates **automated assertions** (`scripts/verify_from_scratch.sh`) from **manual/historical emulator observations**, lists exact reproduction commands and prerequisites, and states explicit limitations.

## 1. Automated Verification Suite (`bash scripts/verify_from_scratch.sh --strict`)

Prerequisites for a full 0-skip run (`--strict`): Python 3.11+ with `pip install -r requirements.txt`, Node.js 18+, Mesen 2 (`MESEN_BIN`), and a legally dumped `roms/Super Mario World (USA).sfc` (`524,288 B`). Without `--strict`, stages that require the ROM, Node.js, or Mesen 2 are skipped and reported as skipped.

| Stage | Scope & Assertion | Source File | Result & Sample |
| --- | --- | --- | --- |
| **1/6** | Clean-room policy audit across tracked and non-ignored untracked files, all nested `.gitignore` files on disk (including inside ignored directories), and staged Git index blobs (`git show :<path>`): forbidden extensions, known USA ROM SHA-1/CRC32 (raw + 512 B SMC-headered), canonical MIT `LICENSE`, SPDX headers, local home paths | `scripts/check_clean_room.py` | **PASS** (`roms_tracked=0`; automated hash/extension checks cannot formally prove absence of arbitrary byte fragments) |
| **2/6** | Evaluates **shipped** `weights/smw_neural_658b.npz` with `-O`-safe `RuntimeError` threshold assertions, then retrains from scratch (`--epochs 200`) into a temp file and asserts thresholds on the retrained model too | `src/train_smw_neural.py` | **PASS** (`90.8%` held-out acc vs. `78.4%` same-split row-majority = `+12.4 pp`, `10/10` classes; 32-seed closed-loop 12-screen eval: `6/32 (18.8%)` raw → `32/32 (100.0%)` repaired Big-Mario **terrain-only** BFS [excludes enemies & full SMW physics], `28/32 (87.5%)` raw → `32/32 (100.0%)` pipe integrity, `2.59%` guardrail edits of `1,920` neural cells + `384` auto-dirt/sky = `2,304` Map16 incl. Pass 2.1b Screen-12 Mini-Boss, Pass 2.3b solid-hill grounding & Pass 2.4 pit takeoff pads, `384/384` unique screens, `0/384` aligned & stride-1 overlap vs. full 140-stage corpus, `24.6/160` mean stride-1 NN Hamming distance, `10.9` spawned enemies/stage with `193` elevated) |
| **3/6** | Deterministic 65C816 payload assembly (`3,854 B` = `2,667 B` code + `658 B` weights + `529 B` tables & SMW-style splash; `43×16b`/`23×24b` relocs; `2 B` spare in Bank `$0E`, double-assembly `==` check) and Python reference simulation check | `src/smw_inram_65816.py` | **PASS** |
| **4/6** | Mode 1 direct WRAM (`$7F:A000`) injection on unmodified USA Rev 0 ROM in Mesen 2: exact-seed 12-screen Map16 parity, `0` stray stock tiles (`rows 0..14`, Screens `1..14`), crisp `1×1` mosaic (`$0DB0=$00`, `$0DAE=$0F`), 4-stages-per-world palette/music (`$192E/$192F/$1930/$1DFB`), and rotating Screen-12 Mini-Boss Chucks across Stages `1..5` (`W1-1..W1-4` + `W2-1`) | `src/smw_mesen_runner.py` | **PASS** (`2,304/2,304` Map16 tiles = `4,608 B` + LFSR + `stray=0` + `$0DB0=0` + `fg=$00` + exact World `1..2` palettes/music + rotating Screen-12 Mini-Boss Chuck `$91/$92/$93/$95/$97` across Stages `1..5`; `2.26–2.27 s` Stage 2+ / `2.57 s` Stage 1 w/ splash @ 21.48 MHz; does not test ACE or Goal completion) |
| **5/6** | Clean-room `SMW2` bundle (`4,010 B`) & `web/smw_auto_ace_mesen.lua` (`35,338 B`) `cmp -s` drift checks; `--self-test-regions` (`-O`-safe); Node.js production JS↔Python `patchSmwBytes`, double-patch rejection & `11,520`-cell neural rollout parity; live Mesen 2 Mode 2 playtest on USA Rev 0 | `src/patch_smw.py`, `web/index.html` | **PASS** (real USA Rev 0: unassisted 12-screen Goal Tape clear → direct `GM $0C -> $10 -> $11 -> $12 -> $13 -> $14` next stage or native real 1990 Boss Room warp (`$0195` Reznor, `$0DB0=$00` crisp 1×1 mosaic) with `0` Overworld bounce & `0` Lua memory writes; `0`-diff JS↔Python; JP Bank-`$0E` (`$0EF0F0`) & PAL `.smc` tested on synthetic USA-derived fixtures only) |
| **6/6** | Pure-controller single-stage `.r16m` ACE movie build determinism (`cmp -s` across two builds, `91,952 B` / `5,747` polls) | `src/build_smw_pure_ace_r16m.py` | **PASS (build determinism only)** — end-to-end `lsnes` replay & persistent endless WRAM hook are pending |

## 2. Manual & Historical Emulator Observations (Outside 6-Stage Automated Script)

| Observation | Prerequisites & Reproduction Command | Expected Output / Artifact |
| --- | --- | --- |
| **Yoshi's Island 2 ACE trigger (`PC = $00:4A15`) + WRAM Lua bridge** | USA Rev 0 ROM + Mesen 2: `./scripts/play.sh --ace "roms/Super Mario World (USA).sfc" --mesen "$MESEN_BIN"` | Pure controller inputs reach `PC = $00:4A15` (`f=3338`); Mesen Lua loads the `3,854 B` payload into `$7F:A000`, jumps directly into the SMW-style splash screen (`f=3352`), hands 100% live control to you on `START`, and chains 12-screen stages across 4 Worlds + Mini-Bosses/World Bosses endlessly via `GM $0C`/`GM $0B`. |
| **Mode-0 SMW-Style Splash + 4-Act Showcase Video** | USA Rev 0 ROM + Mesen 2 + `Pillow` + `ffmpeg`: `python scripts/record_smw_showcase.py --base-rom "roms/Super Mario World (USA).sfc" --out "roms/smw_neural_x_60s.mp4"` | Writes gitignored `roms/smw_neural_x_60s.mp4` (`1280×720` 30 FPS, video-only: Act 1 `3x` boot→glitch, Act 2 `2.5s` SMW-styled injection + `2.4s` live SNES PPU splash & Pixel-Bot Giovanni Easter Egg, Act 3 1x 12-screen gameplay across `W1-1..W1-3` steady Emerald Forest → `W1-4` 5-Chuck Boss Gauntlet → `W2-1` Azure Sky, Act 4 SMW Endless End-Card; `0` black frames). |

## 3. Explicit Limitations

1. **Physical SNES-001 Hardware:** All live execution, PPU captures, and cycle counts were measured in cycle-accurate **Mesen 2 SNES**. Testing on a physical 1990 SNES-001 console has not yet been performed.
2. **Mesen 2 Lua Bridge at `PC = $00:4A15` (Mode 1 & Showcase):** On an unmodified USA Rev 0 ROM in Mesen 2, pure controller inputs (`data/smw_ace_prefix.r16m`) trigger the Yoshi's Island 2 sprite glitch and escape ROM execution at `PC = $00:4A15`. Because Mesen 2's open-bus `$4A15..$7FFF` slide reaches `$00:8000` before scanline 225 (rather than intercepting NMI MDR into `$4218` as on `lsnes`/TAStm32), Mode 1 (`src/smw_auto_ace_play.py`) and the showcase recorder (`scripts/record_smw_showcase.py`) catch `exec $00:4A15` in Lua, write the `3,854 B` payload into WRAM (`$7F:A000`), jump directly into Level `$0106` (`GM $10`), and hook `GM $12` + `GM $0C`/`GM $0B` (`endless_gm0b_hook`). Mode 2 (`smw_neural_infinite.sfc`) runs natively with zero Lua.
3. **Multi-Region Scope:** Mode 2 (`src/patch_smw.py` & `web/index.html`) verifies the input LoROM checksum, dynamically discovers `GM $0B`/`GM $0C`/`GM $12` handlers and unused `$FF` caves (`26 B` Bank `$00` triple trampoline at `$00:F9F5`, `3,854 B` payload in Bank `$0F..$06`), and writes 4 checksum/complement bytes. Real JP/PAL dumps have not yet been tested in Mesen 2.
4. **Browser Patcher vs. Opt-In CDN Snes9x WASM:** On page load, `web/index.html` enforces a strict CSP, fetches only same-origin `./smw_patch_payload.bin` (zero third-party requests), and runs all validation, patching, and 192-column neural preview locally. Clicking *Play in Browser* opts into loading the SHA-384 SRI-pinned `nostalgist@0.17.1` JS wrapper from `cdn.jsdelivr.net`, which fetches the RetroArch Snes9x WASM core (not individually SRI-pinned) in the same tab. For strict offline use, click *Download `.sfc`* and run locally in Mesen 2.
5. **Showcase Video Pacing & Reconstruction:** Mesen 2's headless `--testRunner` Lua API exposes no SPC700 audio buffer, so `roms/smw_neural_x_60s.mp4` is video-only. Gameplay uses an autoplay bot, with labeled speedups (`3x SPEED` in Act 1, `1x REAL-TIME` from glitch approach through `W1-1..W1-4` Boss Gauntlet and `W2-1` Azure Sky), a `75`-frame (`2.5 s`) SMW-styled ACE injection hold, direct `GM $0C` stage transitions (executing the real 65C816 `endless_gm0b_hook`), a bit-exact Python seed replay for the right-hand 192-column minimap & NN activation graph, and a `4.5 s` SMW Endless End-Card.

## 4. One-Command Reproduction

```bash
bash scripts/verify_from_scratch.sh --strict
```
