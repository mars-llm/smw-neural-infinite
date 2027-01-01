<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# SMW Neural Infinite

This project runs a **658-byte neural network** live at **60 FPS** on the 1990 Super Nintendo (SNES) 65C816 CPU to stream an **endless, never-resetting *Super Mario World* level** with zero Goal Tape, zero black loading screens between laps, a **1-frame `MVN` 12-screen ring-buffer wrap**, a **random Boss every 12 screens** (including a 100% original clean-room **`32×32` Armored Battle Mech** Boss rendered live in SNES OAM), and **real lives / real SMW Game Over** when your last life is lost.

It ships with two usable ways to play using your own legally dumped ROM: a **0-byte unmodified-ROM emulator bridge** (Mode 1, triggered via a real Yoshi's Island 2 controller glitch in Mesen 2) and a **standalone multi-region ROM patcher** (Mode 2: `512 KiB` for USA/JP and auto-expanded `1 MiB` for Europe PAL Rev 0/1, running natively with zero Lua in Mesen 2, Snes9x, or a browser).

> **Live Demo Videos on X:** [28s Highlight: Random Level & 32×32 Battle Mech Boss](https://x.com/Marsmensch/status/2138984525086789923) · [Full 80s Flow: Unmodified ROM Glitch to Lap 2](https://x.com/Marsmensch/status/2138826169449697674) · **Full Write-Up & Browser Patcher:** [mars-llm.github.io/smw-neural-infinite](https://mars-llm.github.io/smw-neural-infinite/)
>
> **Companion Project (1985 NES):** This project is the 1990 SNES follow-up to **[Super Giovanni](https://mars-llm.github.io/super-giovanni-llm/)** ([GitHub](https://github.com/mars-llm/super-giovanni-llm)): a live neural level generator running inside an unmodified 1985 `40 KiB` NES `NROM-256` cartridge with zero multiplications.
>
> **Clean-Room Policy:** This repository hosts **zero copyrighted ROMs, sprites, audio, or gameplay footage**. To reproduce the full live Mesen 2 experience locally, supply your own legally dumped SMW ROM (USA Rev 0, Japan Rev 0, Europe PAL Rev 0 or Rev 1) and follow [Bringing Your Own ROM](#bringing-your-own-rom).

---

## How It Works

- **Tiny 65C816 neural network (`658 B` weights):** A 2-layer causal per-tile MLP (`16 -> 24 ReLU -> 10`, quantized INT7/INT5 weights, `624` MACs/tile, trained on synthetic procedural stages) predicts each `(row, col)` Map16 tile and neural enemy spot with zero column templates. Layer 2 uses the stock SNES Ricoh 5A22 8×8 hardware multiplier (`$00:4202/$4203 -> $00:4216/$4217`) with `D=$0000` (100% NMI-safe during `GM $14`); Layer 1 uses `i`-outer binary zero-skip add/subtract.
- **60-FPS Seamless Endless Streaming (`src/smw_streaming_65816.py`):**
  - **Fast 3-screen boot (`48` cols = `~3.5 s`):** On Yoshi's Island 2 (`$13BF == $2A`) entry, `smw_neural_forge` forges the first 3 screens, shows our vibrant Mode-0 SNES PPU Splash + 16×16 **Pixel-Bot Giovanni** Easter Egg on cold boot, and sets `5` real lives (`$0DBE = 4`).
  - **Live background forging (`GM $14` hook):** Every frame after stock SMW gameplay (`JSR gm14_orig; JSL gm14_stream_hook; RTS`), the 65C816 forges **1 neural tile/frame** (`~43.5%` of a 60-Hz frame = `~155k / 357,368` master clocks, measured live in Mesen 2 at **`6/454` (`1.3%`) lag frames = `98.7%` full 60 FPS** on USA Rev 0; steps up to **2 tiles/frame** when Mario sprints within 24 cols of the frontier, where `2 × 43.5%` + SMW logic causes `669/1,338` = `50.0%` lag frames during catch-up bursts), running a single-column safety guardrail and writing Map16 tiles (`rows 15..26`) straight into `$7E:C800/$7F:C800` **44 columns ahead of Mario**. Enemies spawn dynamically `14` cols ahead across 8 verified clean-GFX YI2 sprites (`$04/$05/$06/$07/$08/$09/$0F/$BD`).
  - **Pixel-aligned `MVN` 12-screen ring-buffer wrap (`3,072 px = 6 × 512 px`):** When Mario crosses Screen 12 (`$95 >= 12`), a 65C816 `MVN` copies Map16 Screens `12..15 -> 0..3` (`$7E/$7F`) and `ST_GRID` cols `192..255 -> 0..63`, shifting Mario X, Layer 1/Layer 2 cameras, active sprites, and the Battle Mech by `-3,072 px` (`-1,536 px` L2). Because `3,072` is an exact multiple of the SNES `512 px` BG1 tilemap width, the wrap is **pixel-aligned** with zero black frames, zero audio interruption, live NMI CGRAM biome shifts (`$7E:0682`), and timer top-up (`400`), tracking completed 12-screen laps on SMW's HUD Bonus Stars (`$0F48`).
- **Random Boss Every 12 Screens + `32×32` Armored Battle Mech Boss (`src/smw_cyber_buster_65816.py`):**
  - Every 12 screens (`mario_col >= 168`), a solid neural Boss Arena (`cols 174..191`, guaranteed Power-Up `?`-block at `col 177`) spawns a random boss (`(LFSR ^ WRAP_CNT) & 3`) at `col 184`:
    - **`0`: 100% Original Clean-Room `32×32` 8-Color Armored Battle Mech:** 18 hand-authored clean-room 3bpp→4bpp OBJ tiles (`$E0..$E7`/`$F0..$F7` 4× `16×16` quadrants + `$FE` Rail-Cannon plasma shot + `$FF` Reactor Core / Armor Bar orb, `448 B` incl. dedicated 8-color Gunmetal/Titanium/Crimson-Visor/Amber-Reactor CGRAM OBJ Palette 6) uploaded to VRAM/CGRAM inside an NMI/IRQ-safe VBlank forced blank. Features sky-drop entry (`Y=$00→$60`), dynamic H-flip facing Mario, heavy mech stride bob, grounded high-speed `±3 px/f` thruster-boost dash, grounded horizontal + airborne diagonal Jump-Jet salvos (`vy=+2 px/f` with bottom-edge despawn), **6 HP** with a persistent **6-segment vertical Armor Bar**, Phase-2 OVERDRIVE (`HP <= 3`), and a **40-frame dual-ring 16-orb Reactor Meltdown** in SNES OAM slots `96..111` (touched only while active).
    - **`1..3`: Native 3-HP SMW Boss Chucks:** `$91` Chargin' Chuck, `$93` Bouncin' Chuck, or `$98` Puntin' Chuck.
- **Real Lives & True SMW Game Over:** You start with **5 real lives** (`$0DBE = 4`). Dying decrements lives normally and respawns seamlessly into a fresh neural stream; losing your last life (`$0DBE == $FF`) returns `A = 0` from `endless_gm0b_hook` and hands back to stock SMW **`GAME OVER` (`GM $16/$17`)**.

---

## Delivery Modes

| Mode | ROM Bytes Written | How It Works |
| --- | --- | --- |
| **Mode 1: ACE + Mesen 2 WRAM Bridge** (`./scripts/play.sh --ace`) | `0 / 524,288 B` | Pure controller inputs run the 1990 Yoshi's Island 2 Arbitrary Code Execution (ACE) sprite glitch (`PC = $00:4A15`) on an unmodified USA ROM in Mesen 2. Mesen Lua catches `exec $00:4A15`, loads the `5,500 B` 65C816 streaming engine into untouched WRAM (`$7F:9A7C`), jumps directly into Level `$0106` -> SMW-style splash screen, hooks `GM $12`, `GM $0B` (respawn / real Game Over), and post-`GM $14` (`$00:8075`) with `'SMW3'` WRAM magic & reset guards for live streaming + Battle Mech OAM, and hands 100% live control to you on `START`. |
| **Mode 2: Standalone Patched ROM** (`src/patch_smw.py` & `web/index.html` + `web/smw_neural_core.js`) | 6 B `GM` hooks (`$0B/$12/$14`) + `3,824 B` code + `1,676 B` data + **USA/JP (`512 KiB`)**: `24 B` Bank `$00` tramp (`$00:FF98`) in 2 `$FF` caves (`16-B` guard); **PAL Rev 0/1 (`1 MiB`)**: `16 B` Bank `$00` tramp (`$00:FA10`) + `22 B` Bank `$10:9F00` helper + Bank `$10:8000/$9000` + 4 B LoROM checksum | Validates the input LoROM checksum (rejecting already-patched ROMs), locates `GM $0B/$12/$14`, `KillMario`, and `InitSpriteTables` (aborting if any signature is missing), relocates code and data, and updates the checksum. Runs natively with **zero Lua** across all 4 official SMW releases (USA Rev 0, Japan Rev 0, Europe PAL Rev 0 & Rev 1). |
| **Mode 3: Controller-Only `.r16m` ACE Movie PoC** (`src/build_smw_pure_ace_r16m.py`) | `0 / 524,288 B` | Prototype (`105,168 B`, `6,573` polls) combining the MIT-licensed `tewtal/snes-pcm-streaming` prefix (`data/smw_ace_prefix.r16m`), a Stage-1 `$4218` bootloader (`PEA $0000; PLD`), and a Stage-2 `$4016` serial stream (`lsnes`/TASBot format). Build determinism is verified in Stage 6; end-to-end `lsnes` replay is pending. |

---

## Results & Verification Summary

See [docs/VERIFICATION.md](docs/VERIFICATION.md) for full reproduction commands, test scope, and explicit limitations.

### 1. Python Model & Guardrail Evaluation (Shipped `weights/smw_neural_658b.npz`)

| Metric | Value | Method & Sample |
| --- | --- | --- |
| Held-out per-tile accuracy | `92.7%` (`+18.7 pp` vs. `74.0%` same-split row-majority; `10.0%` uniform) | `src/train_smw_neural.py --eval-only`, 10 unseen held-out synthetic 12-screen stages (`seed+99`, disjoint from val `seed+77`), `10/10` classes; 20-stage (`38,400`-tile) split reaches `82.73%` Macro-F1 (all 10 classes `≥ 66.85%` F1) |
| Closed-loop terrain reachability | `6/32 (18.8%)` raw → `32/32 (100.0%)` repaired (`200/200` on 200-seed sweep) | 32-seed exact 65C816 streaming rollout + parabolic Big-Mario **terrain-only** BFS across 12 screens |
| Pipe integrity | `25/32 (78.1%)` raw → `32/32 (100.0%)` repaired (`200/200` on 200-seed sweep) | 32-seed structural pipe-pair & foundation check |
| Guardrail edit rate | `4.48%` of `1,920` neural cells (`2.57%` on gameplay cols `2..173` + fixed 18-col Boss Arena; `+384` auto-dirt/sky = `2,304` Map16) | 32-seed exact 192-col streaming rollout (`raw != rep` cell count) |
| Screen novelty & terrain richness | `352/352 (100.0%)` unique gameplay screens (`353/384` incl. shared Boss Arena), `0/384` exact aligned or stride-1 overlap, `24.1/160` mean stride-1 NN Hamming distance, `7.8` pit gaps/stage | 384 generated screens (32 seeds × 12 screens) vs. full 140-stage training corpus; `12.2` spawned enemies/stage (`268` elevated) |

### 2. Mesen 2 SNES Emulator Verification (All 4 Official ROMs · `verify_from_scratch.sh --strict`: 6/6 Passed, 0 Skipped)

| Metric | Verified Result | Stage |
| --- | --- | --- |
| Fast 3-screen boot (`48` cols) | `3.48–4.21 s` (`74.6M–90.4M` master clocks @ 21.48 MHz), `0` stray tiles in rows `0..14`, crisp `1×1` mosaic (`$0DB0=$00`, `$0DAE=$0F`) | Stage 4 (Mode 1, 3 unique seeds) & Stage 5 (Mode 2, all 4 ROMs) |
| Live background streaming | `ST_GEN_COL` streams `48 -> 239` ahead of Mario (`1` tile/frame ≈ `43.5%` of a 60-Hz frame: `6/454` = `1.3%` lag = `98.7%` 60 FPS steady-state on USA; `669/1,338` = `50.0%` lag during 2-tile/frame catch-up bursts, `D=$0000` NMI-safe) with `0` black frames | Stage 4 & Stage 5 |
| `32×32` Armored Battle Mech Boss | 18 clean-room 3bpp→4bpp OBJ tiles uploaded (`cb_chr=1`, dedicated Gunmetal/Crimson/Amber OBJ Pal 6, V-IRQ `$A1` preserved), live 4×`16×16` OAM body (`$E0`) + Rail-Cannon shot (`$FE`) + persistent 6-segment Armor Bar (`$FF`), `6` HP stomps → 40-frame dual-ring 16-orb Reactor Meltdown (`$FF`) | Stage 5 (`MODE2_CB_SPAWN`, `MODE2_CB_LIVE`, `MODE2_CB_EXPLODE`) |
| Seamless 1-frame `MVN` 12-screen wrap | `wrap_cnt: 0 -> 1`, `mx` wraps `$95: 12 -> 0`, `gen_col: 231 -> 39`, `boss_sp` resets to `0`, `0` uninitialized RAM reads | Stage 5 (`MODE2_MVN_WRAP`) |
| Real lives & True SMW Game Over | Starts with `5` lives (`$0DBE=4`); losing last life (`$0DBE=$FF`) triggers stock SMW **`GAME OVER` (`GM $16`)** | Stage 5 (`MODE2_GAMEOVER`) |
| Physical SNES-001 hardware | **Pending** | All live runs verified in cycle-accurate Mesen 2; real console testing has not been run yet |

### 3. Static Build & Web Bundle Properties

| Component | Verified Value |
| --- | --- |
| 65C816 streaming engine (`src/smw_inram_65816.py` + `smw_streaming_65816.py` + `smw_cyber_buster_65816.py` + `smw_splash_65816.py`) | `5,500 B` total (`3,824 B` code + `1,676 B` read-only weights/tables/CHR, `0 B` column templates; tail-aligned with 16-B sentinel guard in 2-cave LoROM `$0F+$0E` or `$0E+$07/$06` with `>= 16 B` spare in Bank `$0E`, and WRAM `$7F:9A7C..$7F:AFF7` with `8 B` spare before `$7F:B000`) |
| Clean-room 2-cave bundle (`web/smw_patch_payload.bin`) | `5,682 B` (`SMW3` header + `48×16b`/`29×24b` relocs + `5,500 B` payload); bit-for-bit `cmp -s` verified in Stage 5 |
| Autonomous ACE Lua bridge (`web/smw_auto_ace_mesen.lua`) | `42,621 B` (clean-room generated by `src/smw_auto_ace_play.py`; bit-for-bit `cmp -s` verified in Stage 5) |
| Shared JS core (`web/smw_neural_core.js`) & UI (`web/index.html`) | UMD module imported by both `web/index.html` and Node.js Stage 5 (`0`-diff vs. Python across `patchSmwBytes`, double-patch rejection, and `5,760`-cell neural rollout) |
| Target ROM regions & dynamic relocation | **All 4 official releases live-verified in Mesen 2 (`7/7` checks each) & `0`-diff Python↔JS:** USA Rev 0 (`512 KiB`, Mode 1 + Mode 2), Japan Rev 0 (`512 KiB`, `KillMario` → `$00:F5A6`), Europe PAL Rev 0 & Rev 1 (`1 MiB` auto-expanded Bank `$10`, 16-B Bank `$00` tramp, `KillMario` → `$00:F5F6`). Full `MODE2_GAMEOVER` lines in `docs/VERIFICATION.md`. |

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
# Copy your legally dumped USA Rev 0 ROM to: roms/Super Mario World (USA).sfc
```

### Bringing Your Own ROM

| ROM Variant | Format & SHA-1 (`.sfc` `524,288 B` / `.smc` `524,800 B` auto-stripped) | Mode 1 (`--ace`) | Mode 2 (Patcher & Browser UI) |
| --- | --- | --- | --- |
| **Super Mario World (USA / NTSC-U Rev 0)** | `6b47bb75d16514b6a476aa0c73a683a2a4c18765` | **Live-verified in Mesen 2** | **Live-verified in Mesen 2 & Snes9x WASM** (`512 KiB` LoROM, `0`-diff Python↔JS) |
| **Super Mario World (Japan / NTSC-J Rev 0)** | `f977afabf24ed269d86366209a460450bbc37e76` | Not supported (USA ACE timing) | **Live-verified in Mesen 2** (`512 KiB` LoROM, `KillMario` → `$00:F5A6`, `0`-diff Python↔JS) |
| **Super Mario World (Europe / PAL Rev 0)** | `56265120a74b55260ff7cacc00da1f21cbcb64f4` | Not supported (USA ACE timing) | **Live-verified in Mesen 2** (`1 MiB` auto-expanded Bank `$10`, 16-B Bank `$00` tramp, `KillMario` → `$00:F5F6`, `0`-diff Python↔JS) |
| **Super Mario World (Europe / PAL Rev 1)** | `46bf36be1c3a2ce9de7581323370bd2d891ad5a1` | Not supported (USA ACE timing) | **Live-verified in Mesen 2** (`1 MiB` auto-expanded Bank `$10`, 16-B Bank `$00` tramp, `KillMario` → `$00:F5F6`, `0`-diff Python↔JS) |

### Run & Verify

```bash
# Option A: Mode 1 ACE + Mesen 2 WRAM bridge on unmodified USA ROM (0 B patched)
./scripts/play.sh --ace "roms/Super Mario World (USA).sfc" \
  --mesen "${MESEN_BIN:-/Applications/Mesen.app/Contents/MacOS/Mesen}"

# Option B: Local Web UI (http://127.0.0.1:4176/, read-only on tracked web/)
./scripts/play.sh --web

# Option C: Build standalone patched ROM (roms/smw_neural_infinite.sfc)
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
| `src/smw_inram_65816.py`, `src/smw_streaming_65816.py`, `src/smw_cyber_buster_65816.py`, `src/smw_splash_65816.py` | Deterministic 65C816 assembler, 60-FPS streaming engine, 1-frame `MVN` ring-buffer wrap, clean-room `32×32` Armored Battle Mech Boss, and Mode-0 splash | Verified in Stages 3, 4 & 5 |
| `src/patch_smw.py` | Multi-region 2-cave LoROM signature patcher & `SMW3` bundle builder | Verified in Stage 5 |
| `src/smw_mesen_runner.py`, `src/smw_auto_ace_play.py` | Mesen 2 Mode 1 streaming verifier (Stage 4) and Mode 1 ACE launcher | Authoritative source |
| `src/build_smw_pure_ace_r16m.py` | Pure-controller `.r16m` ACE movie PoC builder | Verified in Stage 6 |
| `web/smw_neural_core.js`, `web/index.html` | Browser-side `SMW3` 2-cave patcher, 12-screen neural inspector, & optional Snes9x WASM player | Verified in Stage 5 |
| `web/smw_patch_payload.bin`, `web/smw_auto_ace_mesen.lua` | Generated clean-room `SMW3` bundle & Mesen 2 ACE script | Checked bit-for-bit in Stage 5 |
| `scripts/verify_from_scratch.sh`, `scripts/check_clean_room.py` | 6-stage verification pipeline & clean-room/license/ROM guard | Authoritative CI gates |

---

## Legal, Clean-Room & Third-Party Notice

- **Zero copyrighted ROMs or game assets:** This repository contains **zero** copyrighted third-party ROM data, sprites, tilemaps, audio, or gameplay captures. All ROMs and recordings under `roms/` are `.gitignore`d and must be supplied locally by the user. The `32×32` Armored Battle Mech Boss (`src/smw_cyber_buster_65816.py`) and Pixel-Bot Giovanni (`src/smw_splash_65816.py`) are 100% original clean-room pixel art.
- **Trademarks:** *Super Mario World*, *SNES*, and *Nintendo* are trademarks of Nintendo Co., Ltd. This is an independent, non-commercial research & retro-computing project with no affiliation or endorsement.
- **License:** Original code in this repository is licensed under the [MIT License](LICENSE). Third-party code (`data/smw_ace_prefix.r16m` from `tewtal/snes-pcm-streaming`, MIT) is attributed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
