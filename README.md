<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# SMW Neural Infinite

This project runs a **658-byte neural network** on the 1990 Super Nintendo (SNES) 65C816 CPU to generate playable *Super Mario World* stages and enemy placements without column templates at inference time. It ships with two usable ways to play using your own legally dumped ROM: a **0-byte unmodified-ROM emulator bridge** (Mode 1, triggered via a real Yoshi's Island 2 controller glitch in Mesen 2) and a **standalone 512 KiB ROM patcher** (Mode 2, running natively with zero Lua in Mesen 2, Snes9x, or a browser).

---

## How It Works

- **Tiny 65C816 neural network (`658 B` weights):** A 2-layer causal per-tile MLP (`16 -> 24 ReLU -> 10`, quantized INT7/INT5 weights, trained on synthetic procedural stages) predicts each `(row, col)` Map16 tile and neural enemy spot across 7 screens (`1,120` neural tile inferences + `224` deterministic auto-dirt/sky foundation cells = `1,344` Map16 tiles). Layer 2 uses the stock SNES Ricoh 5A22 8×8 hardware multiplier (`$4202/$4203 -> $4216/$4217`); Layer 1 uses binary zero-skip add/subtract.
- **Minimal 65C816 safety guardrail:** A compact post-pass repairs impossible pits, malformed pipes, and elevated hill foundations (emitting verified 4-side-solid foreground hill walls `$0145/$0148/$014B/$014C` + Row-24 `$0100` floor so Mario never falls through raised terrain), editing `1.90%` of the `1,120` neural cells across the 32-seed evaluation suite.
- **SMW-style SNES PPU splash, 4 biomes & Boss Stages:** On Yoshi's Island 2 entry, our 65C816 payload switches the SNES PPU into Mode 0 (`VRAM $2000/$3000`), draws a vibrant Super Mario World-styled splash screen + 16×16 **Pixel-Bot Giovanni** Easter Egg (`SUPER MARIO WORLD / NEURAL ENDLESS / GIOVANNI INSIDE! / PRESS START!`), and rotates 4 palette and soundtrack combinations (`$7E:1DFB`: `$02` Emerald Forest / `$01` Azure Sky / `$08` Misty Highlands / `$12` SMW Boss Battle) with locked foreground palette (`$192F=0`) for crisp gold coins (`$002B`) and Mushroom/Fire Flower `?`-blocks (`$011F`). Every 4th stage (Stage 4, 8, 12...) generates a dedicated **Boss Arena** with 3 guaranteed Power-Up bays and 3-HP Chargin'/Pitchin'/Splittin'/Bouncin' Chucks (`$91/$97/$92/$93`). Clearing a Goal Tape (`GM $0C`) or losing a life (`GM $0B`) chains directly into the next neural stage in ~53 frames with **0 Overworld bounce** (stage counter saturates at 255).

---

## Delivery Modes

| Mode | ROM Bytes Written | How It Works |
| --- | --- | --- |
| **Mode 1 — ACE + Mesen 2 WRAM Bridge** (`./scripts/play.sh --ace`) | `0 / 524,288 B` | Pure controller inputs run the 1990 Yoshi's Island 2 Arbitrary Code Execution (ACE) sprite glitch (`PC = $00:4A15`) on an unmodified USA ROM in Mesen 2. Because Mesen 2's open-bus slide differs from `lsnes`/TAStm32 NMI MDR timing, Mesen Lua catches `exec $00:4A15`, loads the `3,852 B` payload into untouched work RAM (WRAM `$7F:A000`), jumps directly into Level `$0106` -> SMW-style splash screen (`0` Overworld bounce), hooks `GM $12` + `GM $0C`/`GM $0B` endless chaining, and hands 100% live control to you on `START`. |
| **Mode 2 — Standalone Patched ROM** (`src/patch_smw.py` & `web/index.html`) | 6 B `GM` hooks (`$0B/$0C/$12`) + 26 B Bank `$00` triple trampoline (`$00:F9F5`) + 3,852 B payload in first suitable `$FF` cave across Banks `$0F`..`$06` + 4 B LoROM checksum/complement | Validates the input LoROM checksum (rejecting already-patched ROMs), locates `GM $0B`, `GM $0C`, & `GM $12` handlers, relocates the `3,852 B` payload into unused `$FF` space, and updates the checksum. Both Goal Tape clears (`GM $0C`) and deaths (`GM $0B`) chain directly into Level `$0106` in ~53 frames with `0` Overworld bounce, rotating 4 biomes & Stage-4 Boss Arenas endlessly. |
| **Mode 3 — Controller-Only `.r16m` ACE Movie PoC** (`src/build_smw_pure_ace_r16m.py`) | `0 / 524,288 B` | Single-stage prototype combining the MIT-licensed `tewtal/snes-pcm-streaming` prefix (`data/smw_ace_prefix.r16m`), a Stage-1 `$4218` bootloader, and a Stage-2 `$4016` serial stream (`lsnes`/TASBot format). Build determinism is verified; end-to-end `lsnes` replay and a persistent endless WRAM hook are still pending. |

---

## Results & Verification Summary

See [docs/VERIFICATION.md](docs/VERIFICATION.md) for full reproduction commands, test scope, and explicit limitations.

### 1. Python Model & Guardrail Evaluation (Shipped `weights/smw_neural_658b.npz`)

| Metric | Value | Method & Sample |
| --- | --- | --- |
| Held-out per-tile accuracy | `92.2%` (`+13.3 pp` vs. `78.9%` same-split row-majority; `10.0%` uniform) | `src/train_smw_neural.py --eval-only`, 10 held-out synthetic stages, `10/10` classes |
| Closed-loop terrain reachability | `10/32 (31.2%)` raw → `32/32 (100.0%)` repaired | 32-seed swept parabolic Big-Mario **terrain-only** BFS (excludes enemies & full SMW physics) |
| Pipe integrity | `23/32 (71.9%)` raw → `32/32 (100.0%)` repaired | 32-seed structural pipe-pair & foundation check |
| Guardrail edit rate | `1.90%` of `1,120` neural cells (`+224` deterministic auto-dirt/sky = `1,344` Map16) | 32-seed exact rollout (`raw != rep` cell count, incl. Pass 2.3b hill grounding) |
| Screen novelty vs. training corpus | `224/224 (100.0%)` unique, `0/224` exact aligned or stride-1 overlap, `24.4/160` mean stride-1 NN Hamming distance | 224 generated screens (32 seeds × 7 screens) vs. 120-stage training corpus; `6.3` spawned enemies/stage (`111` elevated) |

### 2. Mesen 2 SNES Emulator Observations (USA Rev 0)

| Metric | Value | Method & Sample |
| --- | --- | --- |
| Python ↔ 65C816 Map16 parity | `1,344/1,344` Map16 tiles (`2,688 B`) + final 16-bit LFSR + `0` stray stock tiles (`rows 0..14`) + crisp `1×1` mosaic (`$0DB0=$00`, `$0DAE=$0F`) | Stage 4 (4 WRAM-injected stages incl. Boss Stage 4) & Stage 5 (2 native Mode 2 stages) in Mesen 2 |
| Stage 2+ forge latency | `~1.31 s` (`~28.2M` master cycles @ 21.48 MHz) | Stage 4 Mesen 2 measurement (`~1.62 s` on Stage 1 incl. initial splash) |
| Mode 2 Goal Tape → Direct Stage 2 | Unassisted Stage 1 Goal clear → direct `GM $0C -> $10 -> $12 -> $14` Stage 2 (`0` Overworld bounce, `0` Lua memory writes) | Stage 5 Mesen 2 playtest on real USA Rev 0 ROM |
| Yoshi's Island 2 ACE trigger | Observed `PC = $00:4A15` at `f=3338` → direct SMW Splash handover (`f=3352`) | Mode 1 launcher / showcase recorder on unmodified USA Rev 0 (not in 6-stage script) |
| Physical SNES-001 hardware | **Pending** | All live runs were verified in cycle-accurate Mesen 2; real console testing has not been run yet |

### 3. Static Build & Web Bundle Properties

| Component | Verified Value |
| --- | --- |
| 65C816 payload (`src/smw_inram_65816.py`) | `3,852 B` total (`2,684 B` code + `658 B` weights + `510 B` tables & SMW-style splash data, `0 B` column templates; fits Bank `$0E` `<= 3,856 B` & WRAM `$7FA000` `<= 4,096 B`) |
| Relocatable web bundle (`web/smw_patch_payload.bin`) | `3,996 B` (`SMW2` header + `37×16b`/`23×24b` relocs + payload); bit-for-bit `cmp -s` verified in Stage 5 |
| Browser patcher & rollout (`web/index.html`) | `0`-diff vs. Python across `patchSmwBytes`, double-patch rejection, and `3,360`-cell (3-seed × 112-col) neural rollout in Node.js Stage 5; CSP + SHA-384 SRI on opt-in `nostalgist@0.17.1` JS wrapper (which fetches Snes9x WASM on Play) |
| Multi-region relocation | Real USA Rev 0 verified live in Mesen 2; JP Bank-`$0E` and headered PAL `.smc` tested on synthetic USA-derived fixtures (`--self-test-regions`) |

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
| `scripts/record_smw_showcase.py` | Mesen 2 + FFmpeg showcase video recorder (writes gitignored `roms/smw_neural_x_60s.mp4`) | Authoritative source |

---

## Clean-Room Policy & License

This repository is intended to remain strictly clean-room: users must supply their own legally dumped *Super Mario World* ROM locally. Automated checks in `scripts/check_clean_room.py` verify tracked and non-ignored untracked files, all nested `.gitignore` files on disk (including inside ignored directories), and staged Git index blobs for forbidden ROM/archive extensions, known USA ROM SHA-1/CRC32 hashes (both raw and 512-byte SMC-headered), `.gitignore` negation rules, MIT headers, and local home paths (note that automated hash/extension checks cannot formally prove the absence of arbitrary embedded byte fragments).

Licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 Marsmensch`). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for third-party TAS input attribution.
