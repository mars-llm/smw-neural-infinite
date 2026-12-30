<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# SMW Neural Infinite

This project runs a **658-byte neural network** on the 1990 Super Nintendo (SNES) 65C816 CPU to generate playable *Super Mario World* stages and enemy placements without column templates at inference time. It ships with two usable ways to play using your own legally dumped ROM: a **0-byte unmodified-ROM emulator bridge** (Mode 1, triggered via a real Yoshi's Island 2 controller glitch in Mesen 2) and a **standalone 512 KiB ROM patcher** (Mode 2, running natively with zero Lua in Mesen 2, Snes9x, or a browser).

> **Video Demonstration:** Because this repository is strictly clean-room and hosts **no Nintendo ROMs, sprites, audio, or gameplay footage**, the live Mesen 2 demonstration video is published separately on X *(link to be added upon X launch)*. To reproduce the exact demo locally, bring your own legally dumped ROM and follow [Setup & Quickstart](#setup--quickstart).

---

## How It Works

- **Tiny 65C816 neural network (`658 B` weights):** A 2-layer causal per-tile MLP (`16 -> 24 ReLU -> 10`, quantized INT7/INT5 weights, trained on synthetic procedural stages) predicts each `(row, col)` Map16 tile and neural enemy spot across **12 screens** (`192` columns × `10` playable rows = `1,920` neural tile inferences + `384` deterministic auto-dirt/sky foundation cells = **`2,304` Map16 tiles**, followed by the Screen-13 Giant Goal Gate + Goal Tape `$7B` and Screen-14 victory walkout inside YI2's 20-screen buffer). Layer 2 uses the stock SNES Ricoh 5A22 8×8 hardware multiplier (`$4202/$4203 -> $4216/$4217`); Layer 1 uses binary zero-skip add/subtract.
- **Minimal 65C816 safety guardrail:** A compact post-pass repairs impossible pits (including 1-tile takeoff/landing pads around obstacles & clearing head-bonk blocks above pits), malformed pipes, and elevated hill foundations (emitting verified 4-side-solid foreground hill walls `$0145/$0148/$014B/$014C` + Row-24 `$0100` floor so Mario never falls through raised terrain), editing `2.57%` of the `1,920` neural cells across the 32-seed evaluation suite.
- **SMW-style SNES PPU splash, 4-stages-per-world pacing & Real 1990 SMW Bosses:** On Yoshi's Island 2 entry, our 65C816 payload switches the SNES PPU into Mode 0 (`VRAM $2000/$3000`), draws a vibrant Super Mario World-styled splash screen + 16×16 **Pixel-Bot Giovanni** Easter Egg (`SUPER MARIO WORLD / NEURAL ENDLESS / 65816 AI LIVE! / 4 WORLDS AND BOSSES / GIOVANNI INSIDE! / PRESS START!`), and rotates **4 steady Worlds** (`world = ((stage_cnt - 1) >> 2) & 3`, 4 stages per world) with locked foreground palette (`$192F=0`) for crisp gold coins (`$002B`) and Mushroom/Fire Flower `?`-blocks (`$011F`):
  - **World 1 (`1-1..1-3` + `1-4` Reznor):** Emerald Forest (`bg=0, sky=7, mus=$02`) → **`$0195` Reznor Fortress Mid-Boss**
  - **World 2 (`2-1..2-3` + `2-4` Morton):** Azure Sky (`bg=1, sky=1, mus=$01`) → **`$00CC` Morton Koopa Jr. Castle Boss**
  - **World 3 (`3-1..3-3` + `3-4` Wendy):** Misty Highlands (`bg=2, sky=2, mus=$08`) → **`$0193` Wendy / Lemmy Koopa Pipe Boss**
  - **World 4 (`4-1..4-3` + `4-4` Bowser):** Twilight/Storm (`bg=5, sky=5, mus=$06`) → **`$01C7` Bowser's Rooftop Final Boss**
- **Screen-12 Mini-Boss every neural stage + Real 1990 Boss Rooms every 4th stage (`x-4`):** Regular enemies rotate across 8 verified clean-GFX YI2 sprites (`$04` Green Koopa, `$05` Red Koopa, `$06` Blue Koopa, `$07` Yellow Koopa, `$08` Flying Paratroopa, `$09` Bouncing Paratroopa, `$0F` Goomba, `$BD` Sliding Blue Koopa; elevated platforms keep `$05` Red Koopa). Every neural stage (`x-1..x-3`) finishes with a solid Screen-12 approach (`cols 178..191`), a guaranteed Power-Up `?`-block (`col 179`), and a 1v1 **Mini-Boss Chuck** (`col 184`). On every 4th stage (`x-4`), `endless_gm0b_hook` warps natively into the **real 1990 SMW Boss Room** (`$0195` Reznor → `$00CC` Morton → `$0193` Wendy → `$01C7` Bowser, setting `$1F11/$1F12`, clearing Yoshi `$0DC1/$187A`, resetting 1×1 mosaic `$0DB0=$F0`, and giving a clean `400` timer) — and loops directly back into the next Neural World (`0` Overworld bounce; wraps cleanly `255 -> 16` so endless mode never breaks).

---

## Delivery Modes

| Mode | ROM Bytes Written | How It Works |
| --- | --- | --- |
| **Mode 1 — ACE + Mesen 2 WRAM Bridge** (`./scripts/play.sh --ace`) | `0 / 524,288 B` | Pure controller inputs run the 1990 Yoshi's Island 2 Arbitrary Code Execution (ACE) sprite glitch (`PC = $00:4A15`) on an unmodified USA ROM in Mesen 2. Because Mesen 2's open-bus slide differs from `lsnes`/TAStm32 NMI MDR timing, Mesen Lua catches `exec $00:4A15`, loads the `3,854 B` payload into untouched work RAM (WRAM `$7F:A000`), jumps directly into Level `$0106` -> SMW-style splash screen (`0` Overworld bounce), hooks `GM $12` + `GM $0C`/`GM $0B`/`GM $18` endless chaining + real Boss Rooms, and hands 100% live control to you on `START`. |
| **Mode 2 — Standalone Patched ROM** (`src/patch_smw.py` & `web/index.html` + `web/smw_neural_core.js`) | 8 B `GM` hooks (`$0B/$0C/$12/$18`) + 26 B Bank `$00` triple trampoline (`$00:F9F5`) + 3,854 B payload in first suitable `$FF` cave across Banks `$0F`..`$06` + 4 B LoROM checksum/complement | Validates the input LoROM checksum (rejecting already-patched ROMs), locates `GM $0B`, `GM $0C`, `GM $12`, & `GM $18` handlers, relocates the `3,854 B` payload into unused `$FF` space, and updates the checksum. Goal Tape clears (`GM $0C`), deaths (`GM $0B`), and Bowser victory (`GM $18`) chain directly with `0` Overworld bounce, rotating 4 Neural Worlds and 4 real 1990 SMW Boss Rooms (`Reznor / Morton / Wendy / Bowser`) endlessly. |
| **Mode 3 — Controller-Only `.r16m` ACE Movie PoC** (`src/build_smw_pure_ace_r16m.py`) | `0 / 524,288 B` | Single-stage prototype (`91,952 B`, `5,747` polls) combining the MIT-licensed `tewtal/snes-pcm-streaming` prefix (`data/smw_ace_prefix.r16m`), a Stage-1 `$4218` bootloader, and a Stage-2 `$4016` serial stream (`lsnes`/TASBot format). Build determinism is verified; end-to-end `lsnes` replay and a persistent endless WRAM hook are still pending. |

---

## Results & Verification Summary

See [docs/VERIFICATION.md](docs/VERIFICATION.md) for full reproduction commands, test scope, and explicit limitations.

### 1. Python Model & Guardrail Evaluation (Shipped `weights/smw_neural_658b.npz`)

| Metric | Value | Method & Sample |
| --- | --- | --- |
| Held-out per-tile accuracy | `90.9%` (`+12.5 pp` vs. `78.4%` same-split row-majority; `10.0%` uniform) | `src/train_smw_neural.py --eval-only`, 10 held-out synthetic 12-screen stages, `10/10` classes |
| Closed-loop terrain reachability | `0/32 (0.0%)` raw → `32/32 (100.0%)` repaired | 32-seed swept parabolic Big-Mario **terrain-only** BFS across 12 screens (excludes enemies & full SMW physics) |
| Pipe integrity | `10/32 (31.2%)` raw → `32/32 (100.0%)` repaired | 32-seed structural pipe-pair & foundation check |
| Guardrail edit rate | `2.57%` of `1,920` neural cells (`+384` deterministic auto-dirt/sky = `2,304` Map16) | 32-seed exact 192-col rollout (`raw != rep` cell count, incl. Pass 2.1b Screen-12 Mini-Boss, Pass 2.3b hill grounding, Pass 2.4 pit takeoff pads) |
| Screen novelty & terrain richness | `384/384 (100.0%)` unique, `0/384` exact aligned or stride-1 overlap, `26.2/160` mean stride-1 NN Hamming distance, `2.8` canyon pits/stage | 384 generated screens (32 seeds × 12 screens) vs. full 140-stage training corpus; `13.5` spawned enemies/stage (`287` elevated) |

### 2. Mesen 2 SNES Emulator Observations (USA Rev 0)

| Metric | Value | Method & Sample |
| --- | --- | --- |
| Python ↔ 65C816 Map16 parity | `2,304/2,304` Map16 tiles (`4,608 B`) + final 16-bit LFSR + `0` stray stock tiles (`rows 0..14`, Screens `1..14`) + crisp `1×1` mosaic (`$0DB0=$00`, `$0DAE=$0F`) | Stage 4 (5 WRAM-injected stages: `W1-1..W1-4` + `W2-1`) & Stage 5 (2 native Mode 2 stages) in Mesen 2 |
| World pacing, Mini-Boss & Real Boss Rooms | Exact `$192E/$192F/$1930/$1DFB` (`W1` Emerald Forest x4 → `W2-1` Azure Sky), rotating Screen-12 Mini-Boss Chuck (`$91/$92/$93/$95/$97`), & native 65C816 `GM $0C` Boss Room warps (`$0195` Reznor, `$00CC` Morton w/ `$1F11=$00` & `$0DB0=$00`) | Stage 4 (`src/smw_mesen_runner.py`) & Stage 5 (`scripts/verify_from_scratch.sh`) in Mesen 2 |
| Stage 2+ forge latency | `14.20–14.33 s` (`~306M` master clocks / `~39.4M` 65C816 CPU cycles @ 21.48 MHz for `1,920` neural tiles via `i`-outer FC1 + `D=$4200` DP FC2; `16.72 s` on Stage 1 incl. splash) | Stage 4 Mesen 2 `masterClock` measurement (`src/smw_mesen_runner.py`, Stages `1..5`) |
| Mode 2 Goal Tape → Direct Stage 2 | Unassisted 12-screen Stage 1 Goal clear → direct `GM $0C -> $10 -> $12 -> $14` Stage 2 (`0` Overworld bounce, `0` Lua memory writes) | Stage 5 Mesen 2 playtest on real USA Rev 0 ROM |
| Yoshi's Island 2 ACE trigger | Observed `PC = $00:4A15` at `f=3337` → direct SMW Splash handover (`f=3352`) | Mode 1 launcher / showcase recorder on unmodified USA Rev 0 (not in 6-stage script) |
| Physical SNES-001 hardware | **Pending** | All live runs were verified in cycle-accurate Mesen 2; real console testing has not been run yet |

### 3. Static Build & Web Bundle Properties

| Component | Verified Value |
| --- | --- |
| 65C816 payload (`src/smw_inram_65816.py`) | `3,854 B` total (`2,689 B` code + `658 B` weights + `507 B` tables & SMW-style splash data, `0 B` column templates; fits Bank `$0E` `<= 3,856 B` with `2 B` spare & WRAM `$7FA000` `<= 4,096 B` with `242 B` spare) |
| Relocatable web bundle (`web/smw_patch_payload.bin`) | `4,014 B` (`SMW2` header + `49×16b`/`19×24b` relocs + `3,854 B` payload); bit-for-bit `cmp -s` verified in Stage 5 |
| Autonomous ACE Lua bridge (`web/smw_auto_ace_mesen.lua`) | `35,556 B` (clean-room generated by `src/smw_auto_ace_play.py`; bit-for-bit `cmp -s` verified in Stage 5) |
| Shared JS core (`web/smw_neural_core.js`) & UI (`web/index.html`) | `14,369 B` UMD module imported by both `web/index.html` (12-screen scrubber + local patcher) and Node.js Stage 5 (zero `eval`/`new Function`, `0`-diff vs. Python across `patchSmwBytes`, double-patch rejection, and `5,760`-cell neural rollout); CSP + SHA-384 SRI on opt-in `nostalgist@0.17.1` JS wrapper (which fetches Snes9x WASM on Play) |
| Multi-region relocation | Real USA Rev 0 verified live in Mesen 2; JP Bank-`$0E` (`$0EF0F0`) and headered PAL `.smc` tested on synthetic USA-derived fixtures (`--self-test-regions`) |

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

### Run & Verify

```bash
# Option A: Mode 1 ACE + Mesen 2 WRAM bridge on unmodified USA ROM (0 B ROM patched)
./scripts/play.sh --ace "roms/Super Mario World (USA).sfc" --mesen "${MESEN_BIN:-/Applications/Mesen.app/Contents/MacOS/Mesen}"

# Option B: Local interactive Web UI (serves http://127.0.0.1:4176/ without overwriting tracked web/ files)
./scripts/play.sh --web
# Open http://127.0.0.1:4176/ in your browser. Pass --rebuild-web only if you changed weights/code.

# Option C: Build standalone patched ROM (writes roms/smw_neural_infinite.sfc, overwriting if present) and launch Mesen 2 if found
./scripts/play.sh "roms/Super Mario World (USA).sfc"

# Verification: runs 6 stages (skips ROM/Mesen/Node stages if absent; add --strict to fail on any skip)
bash scripts/verify_from_scratch.sh
bash scripts/verify_from_scratch.sh --strict
```

---

## Repository Map

| Path | Role | Regenerate / Drift Check |
| --- | --- | --- |
| `src/smw_spec.py` | Shared tile classes, Map16 LUT, neural dimensions, and WRAM layout | Authoritative source |
| `src/train_smw_neural.py` | Synthetic corpus generator, QAT trainer (`--out`), and shipped-weight evaluator (`--eval-only`) | Authoritative source |
| `weights/smw_neural_658b.npz` | Checked-in 658-byte quantized weights | Evaluated with threshold assertions in Stage 2 |
| `src/smw_inram_65816.py`, `src/smw_splash_65816.py` | Deterministic 65C816 assembler, neural forge, guardrail, biomes, and Mode-0 splash | Verified in Stage 3 |
| `src/patch_smw.py` | Multi-region LoROM signature patcher & `SMW2` bundle builder | Verified in Stage 5 |
| `src/smw_mesen_runner.py`, `src/smw_auto_ace_play.py` | Mesen 2 parity verifier (Stage 4) and Mode 1 ACE launcher | Authoritative source |
| `src/build_smw_pure_ace_r16m.py`, `data/smw_ace_prefix.r16m` | Mode 3 pure-controller `.r16m` PoC builder and third-party MIT prefix | Build determinism checked in Stage 6 |
| `web/index.html`, `web/smw_patch_payload.bin`, `web/smw_auto_ace_mesen.lua` | Clean-room browser UI + generated bundle & Lua bridge | Regenerate via `./scripts/play.sh --web --rebuild-web`; bundle drift checked by `cmp -s` in Stage 5 |
| `scripts/verify_from_scratch.sh`, `scripts/check_clean_room.py`, `scripts/play.sh` | 6-stage verification pipeline, clean-room auditor, and launcher | Authoritative source |
| `AGENTS.md`, `docs/VERIFICATION.md` | Agent/developer architecture guide, supported-ROM matrix, and full verification dossier | Authoritative source |
| `scripts/record_smw_showcase.py` | Mesen 2 + FFmpeg showcase video recorder (writes gitignored `roms/smw_neural_x_60s.mp4`) | Authoritative source |

---

## Clean-Room Policy, Copyright & License

- **Nintendo Copyright & Trademark Notice:** *Super Mario World*, *Super Nintendo Entertainment System (SNES)*, *Mario*, *Yoshi*, and all related characters, graphics, music, and trademarks are the property of **Nintendo Co., Ltd.** This independent, non-commercial research project is not affiliated with, endorsed by, or sponsored by Nintendo.
- **Bring Your Own ROM (Clean-Room Policy):** This repository intentionally contains **zero copyrighted Nintendo ROM bytes, tiles, sprites, audio, gameplay videos, or level data**. Users must supply their own legally dumped *Super Mario World* ROM locally. Automated checks in `scripts/check_clean_room.py` verify tracked and non-ignored untracked files, all nested `.gitignore` files on disk (including inside ignored directories), and staged Git index blobs for forbidden ROM/archive extensions, known USA ROM SHA-1/CRC32 hashes (both raw and 512-byte SMC-headered), `.gitignore` negation rules, MIT headers, and local home paths (note that automated hash/extension checks cannot formally prove the absence of arbitrary embedded byte fragments).
- **Code License & Third-Party Attribution:** All original source code in this repository is licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 Marsmensch`). Third-party open-source TAS input attribution (`tewtal/snes-pcm-streaming`, MIT) is documented in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). See [AGENTS.md](AGENTS.md) for full methodology, invariants, and supported-ROM details.
