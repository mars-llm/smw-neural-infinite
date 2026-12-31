<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# SMW Neural Infinite

This project runs a **658-byte neural network** live at **60 FPS** on the 1990 Super Nintendo (SNES) 65C816 CPU to stream an **endless, never-resetting *Super Mario World* level** with zero Goal Tape, zero black loading screens between laps, a **1-frame `MVN` 12-screen ring-buffer wrap**, a **random Boss every 12 screens** (including a 100% original clean-room Mega-Man-inspired **"CYBER-BUSTER"** Easter Egg Boss rendered live in SNES OAM), and **real lives / real SMW Game Over** when your last life is lost.

It ships with two usable ways to play using your own legally dumped ROM: a **0-byte unmodified-ROM emulator bridge** (Mode 1, triggered via a real Yoshi's Island 2 controller glitch in Mesen 2) and a **standalone 512 KiB 2-cave ROM patcher** (Mode 2, running natively with zero Lua in Mesen 2, Snes9x, or a browser).

> **Video Demonstration:** Because this repository is strictly clean-room and hosts **no Nintendo or Capcom ROMs, sprites, audio, or gameplay footage**, the live Mesen 2 demonstration video is published separately on X *(link to be added upon X launch)*. To reproduce the exact demo locally, bring your own legally dumped ROM and follow [Setup & Quickstart](#setup--quickstart).

---

## How It Works

- **Tiny 65C816 neural network (`658 B` weights):** A 2-layer causal per-tile MLP (`16 -> 24 ReLU -> 10`, quantized INT7/INT5 weights, `624` MACs/tile, trained on synthetic procedural stages) predicts each `(row, col)` Map16 tile and neural enemy spot with zero column templates. Layer 2 uses the stock SNES Ricoh 5A22 8×8 hardware multiplier (`$00:4202/$4203 -> $00:4216/$4217`) with `D=$0000` (100% NMI-safe during `GM $14`); Layer 1 uses `i`-outer binary zero-skip add/subtract.
- **60-FPS Seamless Endless Streaming (`src/smw_streaming_65816.py`):**
  - **Fast 3-screen boot (`48` cols = `~3.5 s`):** On Yoshi's Island 2 (`$13BF == $2A`) entry, `smw_neural_forge` forges the first 3 screens, shows our vibrant Mode-0 SNES PPU Splash + 16×16 **Pixel-Bot Giovanni** Easter Egg on cold boot, and sets `5` real lives (`$0DBE = 4`).
  - **Live 60-FPS background forging (`GM $14` hook):** Every frame after stock SMW gameplay (`JSR gm14_orig; JSL gm14_stream_hook; RTS`), the 65C816 forges **1 neural tile/frame** (`~2.4%` CPU; **2 tiles/frame** if Mario sprints within 24 cols), running a single-column safety guardrail and writing Map16 tiles (`rows 15..26`) straight into `$7E:C800/$7F:C800` **44 columns ahead of Mario**. Enemies spawn dynamically `14` cols ahead across 8 verified clean-GFX YI2 sprites (`$04/$05/$06/$07/$08/$09/$0F/$BD`).
  - **Seamless 1-frame `MVN` 12-screen ring-buffer wrap (`3,072 px = 6 × 512 px`):** When Mario crosses Screen 12 (`$95 >= 12`), a single-frame 65C816 `MVN` copies Map16 Screens `12..15 -> 0..3` (`$7E/$7F`) and `ST_GRID` cols `192..255 -> 0..63`, shifting Mario X, Layer 1/Layer 2 cameras, active sprites, and Cyber-Buster by `-3,072 px` (`-1,536 px` L2). Because `3,072` is an exact multiple of the SNES `512 px` BG1 tilemap width, the wrap is **100% pixel-seamless** with zero black frames, zero audio interruption, and timer top-up (`400`) — tracking completed 12-screen laps on SMW's HUD Bonus Stars (`$0F48`).
- **Random Boss Every 12 Screens + Mega-Man-Inspired "CYBER-BUSTER" Easter Egg Boss (`src/smw_cyber_buster_65816.py`):**
  - Every 12 screens (`mario_col >= 168`), a solid neural Boss Arena (`cols 174..191`, guaranteed Power-Up `?`-block at `col 177`) spawns a random boss (`(LFSR ^ WRAP_CNT) & 3`) at `col 184`:
    - **`0` — 100% Original Clean-Room `32×32` 8-Color "CYBER-BUSTER v4" Mega-Boss:** 18 hand-authored clean-room 3bpp→4bpp OBJ tiles (`$E0..$E7`/`$F0..$F7` 4× `16×16` quadrants + `$FE` plasma shot + `$FF` energy orb, `448 B` incl. dedicated 8-color cobalt/cyan/gold CGRAM OBJ Palette 6) uploaded to VRAM on a VBlank rising edge (preserving V-IRQ `$A1`). Features sky-drop entry (`Y=$00→$60`), dynamic H-flip facing Mario, tear-free grounded stride bob, grounded high-speed `±3 px/f` arena dash-slide, grounded horizontal + airborne diagonal jump-shots (`vy=+2 px/f` with bottom-edge despawn), **6 HP** with a persistent **6-segment vertical Mega-Man HP bar**, Phase-2 enrage (`HP <= 3`), and a **40-frame dual-ring 16-orb explosion** in SNES OAM slots `96..111` (touched only while active).
    - **`1..3` — Native 3-HP SMW Boss Chucks:** `$92` Chargin' Chuck, `$95` Bouncin' Chuck, or `$91` Puntin' Chuck.
- **Real Lives & True SMW Game Over:** You start with **5 real lives** (`$0DBE = 4`). Dying decrements lives normally and respawns seamlessly into a fresh neural stream; losing your last life (`$0DBE == $FF`) returns `A = 0` from `endless_gm0b_hook` and hands back to stock SMW **`GAME OVER` (`GM $16/$17`)**.

---

## Delivery Modes

| Mode | ROM Bytes Written | How It Works |
| --- | --- | --- |
| **Mode 1 — ACE + Mesen 2 WRAM Bridge** (`./scripts/play.sh --ace`) | `0 / 524,288 B` | Pure controller inputs run the 1990 Yoshi's Island 2 Arbitrary Code Execution (ACE) sprite glitch (`PC = $00:4A15`) on an unmodified USA ROM in Mesen 2. Mesen Lua catches `exec $00:4A15`, loads the `5,500 B` 65C816 streaming engine into untouched WRAM (`$7F:9A7C`), jumps directly into Level `$0106` -> SMW-style splash screen, hooks `GM $12`, `GM $0B` (respawn / real Game Over), and post-`GM $14` (`$00:8075`) with `'SMW3'` WRAM magic & reset guards for 60-FPS streaming + Cyber-Buster v4 OAM, and hands 100% live control to you on `START`. |
| **Mode 2 — Standalone 2-Cave Patched ROM** (`src/patch_smw.py` & `web/index.html` + `web/smw_neural_core.js`) | 6 B `GM` hooks (`$0B/$12/$14`) + 24 B Bank `$00` triple trampoline (`$00:F9F5`) + `3,824 B` code + `1,676 B` data in 2 tail-aligned `$FF` caves (16-B sentinel guard) across Banks `$0F..$06` + 4 B LoROM checksum/complement | Validates the input LoROM checksum (rejecting already-patched ROMs), locates `GM $0B`, `GM $12`, & `GM $14` handlers, relocates code (`$0F` or `$0E`) and read-only weights/tables (`$0E` or `$07/$06`) into unused `$FF` caves, and updates the checksum. Runs natively with **zero Lua** at 60 FPS with seamless 12-screen `MVN` wraps, random bosses + Cyber-Buster v4, and real Game Over. |
| **Mode 3 — Controller-Only `.r16m` ACE Movie PoC** (`src/build_smw_pure_ace_r16m.py`) | `0 / 524,288 B` | Prototype (`105,168 B`, `6,573` polls) combining the MIT-licensed `tewtal/snes-pcm-streaming` prefix (`data/smw_ace_prefix.r16m`), a Stage-1 `$4218` bootloader (`PEA $0000; PLD`), and a Stage-2 `$4016` serial stream (`lsnes`/TASBot format). Build determinism is verified in Stage 6; end-to-end `lsnes` replay is pending. |

---

## Results & Verification Summary

See [docs/VERIFICATION.md](docs/VERIFICATION.md) for full reproduction commands, test scope, and explicit limitations.

### 1. Python Model & Guardrail Evaluation (Shipped `weights/smw_neural_658b.npz`)

| Metric | Value | Method & Sample |
| --- | --- | --- |
| Held-out per-tile accuracy | `92.6%` (`+18.0 pp` vs. `74.6%` same-split row-majority; `10.0%` uniform) | `src/train_smw_neural.py --eval-only`, 10 unseen held-out synthetic 12-screen stages (`seed+99`, disjoint from val `seed+77`), `10/10` classes |
| Closed-loop terrain reachability | `6/32 (18.8%)` raw → `32/32 (100.0%)` repaired (`200/200` on 200-seed sweep) | 32-seed exact 65C816 streaming rollout + parabolic Big-Mario **terrain-only** BFS across 12 screens |
| Pipe integrity | `25/32 (78.1%)` raw → `32/32 (100.0%)` repaired (`200/200` on 200-seed sweep) | 32-seed structural pipe-pair & foundation check |
| Guardrail edit rate | `4.48%` of `1,920` neural cells (`2.57%` on gameplay cols `2..173` + fixed 18-col Boss Arena; `+384` auto-dirt/sky = `2,304` Map16) | 32-seed exact 192-col streaming rollout (`raw != rep` cell count) |
| Screen novelty & terrain richness | `352/352 (100.0%)` unique gameplay screens (`353/384` incl. shared Boss Arena), `0/384` exact aligned or stride-1 overlap, `24.1/160` mean stride-1 NN Hamming distance, `7.8` pit gaps/stage | 384 generated screens (32 seeds × 12 screens) vs. full 140-stage training corpus; `12.2` spawned enemies/stage (`268` elevated) |

### 2. Mesen 2 SNES Emulator Verification (USA Rev 0 — `verify_from_scratch.sh --strict`: 6/6 Passed, 0 Skipped)

| Metric | Verified Result | Stage |
| --- | --- | --- |
| Fast 3-screen boot (`48` cols) | `3.45–3.62 s` (`74.2M–77.6M` master clocks @ 21.48 MHz), `0` stray tiles in rows `0..14`, crisp `1×1` mosaic (`$0DB0=$00`, `$0DAE=$0F`) | Stage 4 (Mode 1, 3 unique seeds) & Stage 5 (Mode 2) |
| 60-FPS live background streaming | `ST_GEN_COL` streams smoothly `48 -> 231` ahead of Mario (`1–2` tiles/frame, `~2.4–4.8%` CPU, `D=$0000` NMI-safe) with `0` black frames | Stage 4 & Stage 5 |
| `32×32` Cyber-Buster v4 Easter Egg Boss | 18 clean-room 3bpp→4bpp OBJ tiles uploaded (`cb_chr=1`, dedicated OBJ Pal 6, V-IRQ `$A1` preserved), live 4×`16×16` OAM body (`$E0`) + Plasma Buster shot (`$FE`) + persistent 6-segment HP bar (`$FF`), `6` HP stomps → 40-frame dual-ring 16-orb explosion (`$FF`) | Stage 5 (`MODE2_CB_SPAWN`, `MODE2_CB_LIVE`, `MODE2_CB_EXPLODE`) |
| Seamless 1-frame `MVN` 12-screen wrap | `wrap_cnt: 0 -> 1`, `mx` wraps `$95: 12 -> 0`, `gen_col: 231 -> 39`, `boss_sp` resets to `0`, `0` uninitialized RAM reads | Stage 5 (`MODE2_MVN_WRAP`) |
| Real lives & True SMW Game Over | Starts with `5` lives (`$0DBE=4`); losing last life (`$0DBE=$FF`) triggers stock SMW **`GAME OVER` (`GM $16`)** | Stage 5 (`MODE2_GAMEOVER`) |
| Physical SNES-001 hardware | **Pending** | All live runs verified in cycle-accurate Mesen 2; real console testing has not been run yet |

### 3. Static Build & Web Bundle Properties

| Component | Verified Value |
| --- | --- |
| 65C816 streaming engine (`src/smw_inram_65816.py` + `smw_streaming_65816.py` + `smw_cyber_buster_65816.py` + `smw_splash_65816.py`) | `5,500 B` total (`3,824 B` code + `1,676 B` read-only weights/tables/CHR, `0 B` column templates; tail-aligned with 16-B sentinel guard in 2-cave LoROM `$0F+$0E` or `$0E+$07/$06` with `>= 16 B` spare in Bank `$0E`, and WRAM `$7F:9A7C..$7F:AFF7` with `8 B` spare before `$7F:B000`) |
| Clean-room 2-cave bundle (`web/smw_patch_payload.bin`) | `5,682 B` (`SMW3` header + `48×16b`/`29×24b` relocs + `5,500 B` payload); bit-for-bit `cmp -s` verified in Stage 5 |
| Autonomous ACE Lua bridge (`web/smw_auto_ace_mesen.lua`) | `42,502 B` (clean-room generated by `src/smw_auto_ace_play.py`; bit-for-bit `cmp -s` verified in Stage 5) |
| Shared JS core (`web/smw_neural_core.js`) & UI (`web/index.html`) | UMD module imported by both `web/index.html` and Node.js Stage 5 (`0`-diff vs. Python across `patchSmwBytes`, double-patch rejection, and `5,760`-cell neural rollout) |
| Multi-region relocation | Real USA Rev 0 verified live in Mesen 2; JP Bank-`$0E`/`$07` and headered PAL `.smc` tested on synthetic USA-derived fixtures (`--self-test-regions`) |

---

## Setup & Quickstart

### Prerequisites

- **Python 3.11+** with dependencies from `requirements.txt` (`numpy`, `torch`, `Pillow`)
- **Node.js 18+** (for Stage 5 browser JS ↔ Python parity check)
- **Mesen 2** (optional for Modes 2/web; required for Mode 1 `--ace` and Stages 4–5). Default path is `/Applications/Mesen.app/Contents/MacOS/Mesen` on macOS; set `MESEN_BIN=/path/to/Mesen` or pass `--mesen /path/to/Mesen` on Linux/Windows/custom installs.
- A legally dumped `Super Mario World` ROM (`524,288 B` `.sfc` or `524,800 B` `.smc`).

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
mkdir -p roms
# Copy your legally dumped USA ROM to: roms/Super Mario World (USA).sfc
```

### Verification & Neural Evaluation Snapshot

Full per-class precision/recall/F1, controlled baseline ablations, and the 4-independent-post-ACE-run pairwise audit live in [docs/VERIFICATION.md](docs/VERIFICATION.md):

- **Held-out accuracy & Macro-F1 (`38,400` unseen tiles):** **`92.72%`** accuracy / **`82.73%`** Macro-F1 vs. Row-Majority Prior `77.00%` / `16.34%` (`+15.72 pp` acc, `+66.39 pp` Macro-F1; all 10/10 classes `≥ 66.85%` F1).
- **Exact 65C816 Streaming Guardrail (200-seed + 32-seed CI evaluation):** **`200/200 (100.0%)`** Big-Mario BFS playability, **`200/200 (100.0%)`** pipe integrity, **`4.48%`** total guardrail edits (incl. dedicated 18-col Boss Arena), **`352/352 (100.0%)`** unique gameplay screens, **`0/384`** aligned or stride-1 training overlap, and **`1,692/1,692 (100.0%)`** bit-exact Mesen 2 ↔ Python ↔ Browser JS Map16 hardware parity.
- **4 Independent Post-ACE Glitch Runs (all 4 biomes, unmodified 1990 USA ROM):** **`30.3%–34.4%`** neural tile diffs and **`58.3%–87.0%`** visual pixel diffs across all 6 pairs (`Emerald Forest`, `Azure Sky`, `Sunset Canyon`, `Twilight Storm`, incl. `32×32` Cyber-Buster v4 Boss).

### Run & Verify

```bash
# Option A: Mode 1 ACE + Mesen 2 WRAM bridge on unmodified USA ROM (0 B ROM patched)
./scripts/play.sh --ace "roms/Super Mario World (USA).sfc" --mesen "${MESEN_BIN:-/Applications/Mesen.app/Contents/MacOS/Mesen}"

# Option B: Local interactive Web UI (serves http://127.0.0.1:4176/ without overwriting tracked web/ files)
./scripts/play.sh --web

# Option C: Build standalone patched ROM (writes roms/smw_neural_infinite.sfc) and launch Mesen 2 if found
./scripts/play.sh "roms/Super Mario World (USA).sfc"

# Verification: runs all 6 stages (add --strict to fail on any skip)
PYTHONOPTIMIZE=1 bash scripts/verify_from_scratch.sh --strict
```

---

## Repository Map

| Path | Role | Regenerate / Drift Check |
| --- | --- | --- |
| `src/smw_spec.py` | Shared tile classes, Map16 LUT, neural dimensions, and WRAM layout (`$7F:9A7C`) | Authoritative source |
| `src/train_smw_neural.py` | Synthetic corpus generator, QAT trainer (`--out`), and shipped-weight evaluator (`--eval-only`) | Authoritative source |
| `weights/smw_neural_658b.npz` | Checked-in 658-byte quantized weights | Evaluated with threshold assertions in Stage 2 |
| `src/smw_inram_65816.py`, `src/smw_streaming_65816.py`, `src/smw_cyber_buster_65816.py`, `src/smw_splash_65816.py` | Deterministic 65C816 assembler, 60-FPS streaming engine, 1-frame `MVN` ring-buffer wrap, clean-room Cyber-Buster Boss, and Mode-0 splash | Verified in Stages 3, 4 & 5 |
| `src/patch_smw.py` | Multi-region 2-cave LoROM signature patcher & `SMW3` bundle builder | Verified in Stage 5 |
| `src/smw_mesen_runner.py`, `src/smw_auto_ace_play.py` | Mesen 2 Mode 1 streaming verifier (Stage 4) and Mode 1 ACE launcher | Authoritative source |
| `src/build_smw_pure_ace_r16m.py` | Pure-controller `.r16m` ACE movie PoC builder | Verified in Stage 6 |
| `web/smw_neural_core.js`, `web/index.html` | Browser-side `SMW3` 2-cave patcher, 12-screen neural inspector, & optional Snes9x WASM player | Verified in Stage 5 |
| `web/smw_patch_payload.bin`, `web/smw_auto_ace_mesen.lua` | Generated clean-room `SMW3` bundle & Mesen 2 ACE script | Checked bit-for-bit in Stage 5 |
| `scripts/verify_from_scratch.sh`, `scripts/check_clean_room.py` | 6-stage verification pipeline & clean-room/license/ROM guard | Authoritative CI gates |

---

## Legal, Clean-Room & Third-Party Notice

- **Zero copyrighted ROMs or game assets:** This repository contains **zero** Nintendo or Capcom ROM data, sprites, tilemaps, audio, or gameplay captures. All ROMs and recordings under `roms/` are `.gitignore`d and must be supplied locally by the user. The Cyber-Buster Easter Egg Boss (`src/smw_cyber_buster_65816.py`) and Pixel-Bot Giovanni (`src/smw_splash_65816.py`) are 100% original clean-room pixel art.
- **Trademarks:** *Super Mario World*, *SNES*, and *Nintendo* are trademarks of Nintendo Co., Ltd.; *Mega Man* is a trademark of Capcom Co., Ltd. This is an independent, non-commercial research & retro-computing project with no affiliation or endorsement.
- **License:** Original code in this repository is licensed under the [MIT License](LICENSE). Third-party code (`data/smw_ace_prefix.r16m` from `tewtal/snes-pcm-streaming`, MIT) is attributed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
