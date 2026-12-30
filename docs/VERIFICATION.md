<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# Verification & Reproducibility Dossier — SMW Neural Infinite

This dossier separates **automated assertions** (`scripts/verify_from_scratch.sh --strict`) from **manual/emulator observations**, lists exact reproduction commands and prerequisites, and states explicit limitations.

## 1. Automated Verification Suite (`PYTHONOPTIMIZE=1 bash scripts/verify_from_scratch.sh --strict`)

Prerequisites for a full 0-skip run (`--strict`): Python 3.11+ with `pip install -r requirements.txt`, Node.js 18+, Mesen 2 (`MESEN_BIN`), and a legally dumped `roms/Super Mario World (USA).sfc` (`524,288 B`).

| Stage | Scope & Assertion | Source File | Result & Sample |
| --- | --- | --- | --- |
| **1/6** | Clean-room policy audit across tracked and non-ignored untracked files, all nested `.gitignore` files on disk, and staged Git index blobs (`git show :<path>`): forbidden extensions, known USA ROM SHA-1/CRC32 (raw + 512 B SMC), canonical MIT `LICENSE`, SPDX headers, local home paths | `scripts/check_clean_room.py` | **PASS** (`roms_tracked=0`) |
| **2/6** | Evaluates **shipped** `weights/smw_neural_658b.npz` with `-O`-safe `RuntimeError` threshold assertions, then retrains from scratch (`--epochs 180`) into a temp file and asserts thresholds on the retrained model too | `src/train_smw_neural.py` | **PASS** (`90.9%` held-out acc vs. `78.4%` same-split row-majority = `+12.5 pp`, `10/10` classes; 32-seed closed-loop 12-screen eval: `0/32` raw → `32/32 (100%)` repaired terrain-only BFS, `10/32` raw → `32/32` pipe integrity, `2.57%` guardrail edits, `384/384` unique screens, `0/384` corpus overlap, `26.2/160` mean NN Hamming distance) |
| **3/6** | Deterministic 65C816 streaming engine assembly (`5,129 B` = `3,705 B` code + `1,424 B` data/weights/CHR; `33×16b`/`27×24b` relocs; double-assembly `==` check) and Python reference simulation check | `src/smw_inram_65816.py`, `src/smw_streaming_65816.py`, `src/smw_cyber_buster_65816.py` | **PASS** |
| **4/6** | Mode 1 direct WRAM (`$7F:9B00`) injection on unmodified USA Rev 0 ROM in Mesen 2 across 3 unique seeds: fast 3-screen (`48`-col) boot, `0` stray tiles in rows `0..14`, live 60-FPS background streaming (`gen_col: 48 -> 58..63`), Cyber-Buster CHR upload (`cb_chr=1`), and crisp `1×1` mosaic (`$0DB0=$00`, `$0DAE=$0F`) | `src/smw_mesen_runner.py` | **PASS** (`3.45–3.62 s` Stage 2/3 boot [`74.2M–77.6M` mclk @ 21.48 MHz], `stray=0`, `gen_col: 48->58..63`, `cb_chr=1`, `$0DB0=0`, 3/3 unique seeds) |
| **5/6** | Clean-room `SMW3` 2-cave bundle (`5,277 B`) & `web/smw_auto_ace_mesen.lua` (`40,834 B`) `cmp -s` drift checks; `--self-test-regions` (`USA`/`JP`/`PAL` + double-patch guard); Node.js `web/smw_neural_core.js` ↔ Python 0-diff parity; live Mesen 2 Mode 2 5-mechanic test | `src/patch_smw.py`, `web/smw_neural_core.js` | **PASS** (`MODE2_BOOT`: `gen_col=48, lives=4, db0=$00`; `MODE2_CB_SPAWN`: `hp=5, cb_chr=1, gen_col=191`; `MODE2_CB_LIVE`: `body_t=$F5, shot_t=$FE`; `MODE2_CB_EXPLODE`: `hp=0, orb_t=$FF`; `MODE2_MVN_WRAP`: `wrap_cnt=1, gen_col=39, boss_sp=0`; `MODE2_GAMEOVER`: `gm=$16, lives=$FF`; `0`-diff JS↔Python) |
| **6/6** | Pure-controller `.r16m` ACE movie build determinism (`cmp -s` across two builds, `99,408 B` / `6,213` polls) | `src/build_smw_pure_ace_r16m.py` | **PASS (build determinism only)** — end-to-end `lsnes` replay pending |

## 2. Manual & Emulator Observations (Outside 6-Stage Automated Script)

| Observation | Prerequisites & Reproduction Command | Expected Output / Artifact |
| --- | --- | --- |
| **Yoshi's Island 2 ACE trigger (`PC = $00:4A15`) + WRAM Lua bridge** | USA Rev 0 ROM + Mesen 2: `./scripts/play.sh --ace "roms/Super Mario World (USA).sfc" --mesen "$MESEN_BIN"` | Pure controller inputs reach `PC = $00:4A15`; Mesen Lua loads the `5,129 B` streaming engine into `$7F:9B00`, enters the SMW-style splash screen, hooks `GM $12`, `GM $0B`, and post-`GM $14` (`$00:8075`), and hands 100% live control to you on `START`. |
| **Director's Cut Showcase Video** | USA Rev 0 ROM + Mesen 2 + `Pillow` + `ffmpeg`: `./venv/bin/python scripts/record_smw_showcase.py --base-rom "roms/Super Mario World (USA).sfc" --out "roms/smw_neural_x_60s.mp4"` | Writes gitignored `roms/smw_neural_x_60s.mp4` (`1280×720` 30 FPS video-only: 4× boot→ACE glitch, WRAM injection + live SNES PPU splash & Pixel-Bot Giovanni Easter Egg, 60-FPS seamless endless neural streaming, **Mega-Man-inspired Cyber-Buster Easter Egg Boss duel & 8-way energy-orb explosion**, **1-frame `MVN` 12-screen ring-buffer wrap**, real SMW Game Over at 0 lives, & End Card). |

## 3. Explicit Limitations

1. **Physical SNES-001 Hardware:** All live execution, PPU captures, and cycle counts were measured in cycle-accurate **Mesen 2 SNES**. Testing on a physical 1990 SNES-001 console has not yet been performed.
2. **Mesen 2 Lua Bridge at `PC = $00:4A15` (Mode 1 & Showcase):** Pure controller inputs (`data/smw_ace_prefix.r16m`) trigger the real Yoshi's Island 2 sprite glitch (`PC = $00:4A15`) on an unmodified USA Rev 0 ROM; Mesen Lua bridges the `5,129 B` streaming engine into WRAM (`$7F:9B00`) and hooks `GM $12`/`GM $0B`/`$00:8075`. Mode 2 (`smw_neural_infinite.sfc`) runs natively with zero Lua.
3. **Multi-Region Scope:** Mode 2 relocates code (`3,705 B`) and read-only data (`1,424 B`) into 2 `$FF` caves across Banks `$0F..$06`. Real JP/PAL dumps have not yet been tested in Mesen 2 (synthetic USA-derived fixtures pass `--self-test-regions`).
4. **Browser Patcher vs. Opt-In CDN Snes9x WASM:** On page load, `web/index.html` enforces a strict CSP and makes zero third-party requests. Clicking *Play in Browser* opts into loading SHA-384 SRI-pinned `nostalgist@0.17.1` from `cdn.jsdelivr.net` (which fetches Snes9x WASM).

## 4. One-Command Reproduction

```bash
PYTHONOPTIMIZE=1 bash scripts/verify_from_scratch.sh --strict
```
