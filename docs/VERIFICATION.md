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
| **2/6** | Evaluates **shipped** `weights/smw_neural_658b.npz` with `-O`-safe `RuntimeError` threshold assertions, then retrains from scratch (`--epochs 200`) into a temp file and asserts thresholds on the retrained model too | `src/train_smw_neural.py` | **PASS** (`92.2%` held-out acc vs. `78.9%` same-split row-majority = `+13.3 pp`, `10/10` classes; 32-seed closed-loop eval: `10/32 (31.2%)` raw → `32/32 (100.0%)` repaired Big-Mario **terrain-only** BFS [excludes enemies & full SMW physics], `23/32 (71.9%)` raw → `32/32 (100.0%)` pipe integrity, `1.56%` guardrail edits of `1,120` neural cells + `224` auto-dirt/sky = `1,344` Map16, `224/224` unique screens, `0/224` aligned & stride-1 overlap, `24.3/160` mean stride-1 NN Hamming distance, `6.3` spawned enemies/stage with `111` elevated) |
| **3/6** | Deterministic 65C816 payload assembly (`3,851 B` = `2,533 B` code + `658 B` weights + `660 B` tables & splash) and Python reference simulation check | `src/smw_inram_65816.py` | **PASS** |
| **4/6** | Mode 1 direct WRAM (`$7F:A000`) injection on unmodified USA Rev 0 ROM in Mesen 2: exact-seed Map16 parity and 2-stage uniqueness | `src/smw_mesen_runner.py` | **PASS** (`1,344/1,344` Map16 tiles = `2,688 B` + LFSR on Stages 1 & 2; `1.31 s` Stage 2 @ 21.48 MHz; does not test ACE or Goal completion) |
| **5/6** | Clean-room `SMW2` bundle `cmp -s` drift check; `--self-test-regions` (`-O`-safe); Node.js production JS↔Python `patchSmwBytes`, double-patch rejection & `3,360`-cell (3-seed × 112-col) neural rollout parity; live Mesen 2 Mode 2 playtest on USA Rev 0 | `src/patch_smw.py`, `web/index.html` | **PASS** (real USA Rev 0: unassisted Stage 1 Goal Tape clear → Overworld re-entry → Stage 2 start & `1,344/1,344` Map16 parity on both stages with `0` Lua memory writes; `0`-diff JS↔Python; JP Bank-`$0E` & PAL `.smc` tested on synthetic USA-derived fixtures only) |
| **6/6** | Pure-controller single-stage `.r16m` ACE movie build determinism (`cmp -s` across two builds) | `src/build_smw_pure_ace_r16m.py` | **PASS (build determinism only)** — end-to-end `lsnes` replay & persistent endless WRAM hook are pending |

## 2. Manual & Historical Emulator Observations (Outside 6-Stage Automated Script)

| Observation | Prerequisites & Reproduction Command | Expected Output / Artifact |
| --- | --- | --- |
| **Yoshi's Island 2 ACE trigger (`PC = $00:4A15`) + WRAM Lua bridge** | USA Rev 0 ROM + Mesen 2: `./scripts/play.sh --ace "roms/Super Mario World (USA).sfc" --mesen "$MESEN_BIN"` | Pure controller inputs reach `PC = $00:4A15` (`f=3337`, `poll=3722`); Mesen Lua loads the `3,851 B` payload into `$7F:A000`, displays the splash screen, and hands control to you on `START`. |
| **Mode-0 65C816 Pixel-Art Splash visual capture & showcase video** | USA Rev 0 ROM + Mesen 2 + `Pillow` + `ffmpeg`: `python scripts/record_smw_showcase.py --base-rom "roms/Super Mario World (USA).sfc" --out "roms/smw_neural_x_60s.mp4"` | Writes gitignored `roms/smw_neural_x_60s.mp4` (`1280×720` 30 FPS, video-only, `75` splash frames = `2.5 s`, `0` black frames on `768×720` viewport). |

## 3. Explicit Limitations

1. **Physical SNES-001 Hardware:** All live execution, PPU captures, and cycle counts were measured in cycle-accurate **Mesen 2 SNES**. Testing on a physical 1990 SNES-001 console has not yet been performed.
2. **Mesen 2 Lua Bridge at `PC = $00:4A15` (Mode 1 & Showcase):** On an unmodified USA Rev 0 ROM in Mesen 2, pure controller inputs (`data/smw_ace_prefix.r16m`) trigger the Yoshi's Island 2 sprite glitch and escape ROM execution at `PC = $00:4A15`. Because Mesen 2's open-bus `$4A15..$7FFF` slide reaches `$00:8000` before scanline 225 (rather than intercepting NMI MDR into `$4218` as on `lsnes`/TAStm32), Mode 1 (`src/smw_auto_ace_play.py`) and the showcase recorder (`scripts/record_smw_showcase.py`) catch `exec $00:4A15` in Lua, write the `3,851 B` payload into WRAM (`$7F:A000`), hook `GM $12`, and assist HUD/stage-chain transitions. Mode 2 (`smw_neural_infinite.sfc`) runs natively with zero Lua.
3. **Multi-Region Scope & Conditional Status Badge:** Mode 2 (`src/patch_smw.py` & `web/index.html`) verifies the input LoROM checksum, dynamically discovers `GM $0B`/`GM $12` handlers and `$FF` caves, writes 4 checksum/complement bytes, and conditionally stamps the 14-byte `"ENDLESS"` status badge (if the `"MARIO"` + 7-blank-tile signature is missing or ambiguous, it warns and skips the badge without rejecting the ROM). Real JP/PAL dumps have not yet been tested in Mesen 2.
4. **Browser Patcher vs. Opt-In CDN Snes9x WASM:** On page load, `web/index.html` enforces a strict CSP, fetches only same-origin `./smw_patch_payload.bin` (zero third-party requests), and runs all validation, patching, and 112-column neural preview locally. Clicking *Play in Browser* opts into loading the SHA-384 SRI-pinned `nostalgist@0.17.1` JS wrapper from `cdn.jsdelivr.net`, which fetches the RetroArch Snes9x WASM core (not individually SRI-pinned) in the same tab. For strict offline use, click *Download `.sfc`* and run locally in Mesen 2.
5. **Showcase Video Pacing & Reconstruction:** Mesen 2's headless `--testRunner` Lua API exposes no SPC700 audio buffer, so `roms/smw_neural_x_60s.mp4` is video-only. Gameplay uses an autoplay bot (`AUTOPLAY DEMO`), with labeled speedups (`1x`/`4x`/`5x`), a `65`-frame ACE freeze/illustration hold, labeled Lua-assisted stage cuts (Goal Tape or `540`-frame fallback), and a bit-exact Python seed replay for the right-hand NN activation graph.

## 4. One-Command Reproduction

```bash
bash scripts/verify_from_scratch.sh --strict
```
