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
- **Minimal 65C816 safety guardrail:** A compact post-pass repairs impossible pits, malformed pipes, and elevated hill foundations (emitting verified 4-side-solid foreground hill walls `$0145/$0148/$014B/$014C` + Row-24 `$0100` floor so Mario never falls through raised terrain), editing `1.94%` of the `1,920` neural cells across the 32-seed evaluation suite.
- **SMW-style SNES PPU splash, 4-stages-per-world pacing & rotating Bosses/Enemies:** On Yoshi's Island 2 entry, our 65C816 payload switches the SNES PPU into Mode 0 (`VRAM $2000/$3000`), draws a vibrant Super Mario World-styled splash screen + 16×16 **Pixel-Bot Giovanni** Easter Egg (`SUPER MARIO WORLD / NEURAL ENDLESS / 65816 AI LIVE! / 4 WORLDS AND BOSSES / GIOVANNI INSIDE! / PRESS START!`), and rotates **4 steady Worlds** (`world = ((stage_cnt - 1) >> 2) & 3`, 4 stages per world) with locked foreground palette (`$192F=0`) for crisp gold coins (`$002B`) and Mushroom/Fire Flower `?`-blocks (`$011F`):
  - **World 1 (`1-1..1-4`):** Emerald Forest (`bg=0, sky=7, mus=$02`)
  - **World 2 (`2-1..2-4`):** Azure Sky (`bg=1, sky=1, mus=$01`)
  - **World 3 (`3-1..3-4`):** Misty Highlands (`bg=2, sky=2, mus=$08`)
  - **World 4 (`4-1..4-4`):** Twilight/Storm (`bg=5, sky=5, mus=$06`)
- **Screen-12 Mini-Boss every stage + `x-4` World Boss Gauntlet + 14-sprite rotating roster:** Regular enemies rotate across 8 verified clean-GFX YI2 sprites (`$04` Green Koopa, `$05` Red Koopa, `$06` Blue Koopa, `$07` Yellow Koopa, `$08` Flying Paratroopa, `$09` Bouncing Paratroopa, `$0F` Goomba, `$BD` Sliding Blue Koopa; elevated platforms keep `$05` Red Koopa). Every single stage finishes with a solid Screen-12 approach (`cols 178..191`), a guaranteed Power-Up `?`-block (`col 179`), and a clean 1v1 **Mini-Boss Chuck** (`col 184`) rotating across all 6 verified 3-HP SMW Chucks (`$91` Chargin', `$92` Splittin', `$93` Bouncin', `$95` Clapin', `$97` Pitchin', `$98` Puntin'). Every 4th stage (`x-4` World Boss) upgrades to a full **5-Boss Gauntlet** (100% solid floor, 4 Power-Up bays at `cols 11, 67, 123, 179`, 5 distinct 3-HP Chucks at `cols 36, 73, 110, 147, 184`, and SMW Boss Battle music `$12`). Clearing a Goal Tape (`GM $0C`) or losing a life (`GM $0B`) chains directly into the next neural stage in ~53 frames with **0 Overworld bounce** (stage counter saturates at 255).

---

## Delivery Modes

| Mode | ROM Bytes Written | How It Works |
| --- | --- | --- |
| **Mode 1 — ACE + Mesen 2 WRAM Bridge** (`./scripts/play.sh --ace`) | `0 / 524,288 B` | Pure controller inputs run the 1990 Yoshi's Island 2 Arbitrary Code Execution (ACE) sprite glitch (`PC = $00:4A15`) on an unmodified USA ROM in Mesen 2. Because Mesen 2's open-bus slide differs from `lsnes`/TAStm32 NMI MDR timing, Mesen Lua catches `exec $00:4A15`, loads the `3,814 B` payload into untouched work RAM (WRAM `$7F:A000`), jumps directly into Level `$0106` -> SMW-style splash screen (`0` Overworld bounce), hooks `GM $12` + `GM $0C`/`GM $0B` endless chaining, and hands 100% live control to you on `START`. |
| **Mode 2 — Standalone Patched ROM** (`src/patch_smw.py` & `web/index.html`) | 6 B `GM` hooks (`$0B/$0C/$12`) + 26 B Bank `$00` triple trampoline (`$00:F9F5`) + 3,814 B payload in first suitable `$FF` cave across Banks `$0F`..`$06` + 4 B LoROM checksum/complement | Validates the input LoROM checksum (rejecting already-patched ROMs), locates `GM $0B`, `GM $0C`, & `GM $12` handlers, relocates the `3,814 B` payload into unused `$FF` space, and updates the checksum. Both Goal Tape clears (`GM $0C`) and deaths (`GM $0B`) chain directly into Level `$0106` in ~53 frames with `0` Overworld bounce, rotating 4 Worlds (4 stages each), Screen-12 Mini-Bosses, and `x-4` World Boss Gauntlets endlessly. |
| **Mode 3 — Controller-Only `.r16m` ACE Movie PoC** (`src/build_smw_pure_ace_r16m.py`) | `0 / 524,288 B` | Single-stage prototype (`91,616 B`, `5,726` polls) combining the MIT-licensed `tewtal/snes-pcm-streaming` prefix (`data/smw_ace_prefix.r16m`), a Stage-1 `$4218` bootloader, and a Stage-2 `$4016` serial stream (`lsnes`/TASBot format). Build determinism is verified; end-to-end `lsnes` replay and a persistent endless WRAM hook are still pending. |

---

## Results & Verification Summary

See [docs/VERIFICATION.md](docs/VERIFICATION.md) for full reproduction commands, test scope, and explicit limitations.

### 1. Python Model & Guardrail Evaluation (Shipped `weights/smw_neural_658b.npz`)

| Metric | Value | Method & Sample |
| --- | --- | --- |
| Held-out per-tile accuracy | `92.0%` (`+13.6 pp` vs. `78.4%` same-split row-majority; `10.0%` uniform) | `src/train_smw_neural.py --eval-only`, 10 held-out synthetic 12-screen stages, `10/10` classes |
| Closed-loop terrain reachability | `2/32 (6.2%)` raw → `32/32 (100.0%)` repaired (`128/128` Normal + `128/128` Boss sweep) | 32-seed swept parabolic Big-Mario **terrain-only** BFS across 12 screens (excludes enemies & full SMW physics) |
| Pipe integrity | `22/32 (68.8%)` raw → `32/32 (100.0%)` repaired | 32-seed structural pipe-pair & foundation check |
| Guardrail edit rate | `1.94%` of `1,920` neural cells (`+384` deterministic auto-dirt/sky = `2,304` Map16) | 32-seed exact 192-col rollout (`raw != rep` cell count, incl. Pass 2.1b Screen-12 Mini-Boss & Pass 2.3b hill grounding) |
| Screen novelty vs. training corpus | `384/384 (100.0%)` unique, `0/384` exact aligned or stride-1 overlap, `24.2/160` mean stride-1 NN Hamming distance | 384 generated screens (32 seeds × 12 screens) vs. 120-stage training corpus; `11.2` spawned enemies/stage (`173` elevated) |

### 2. Mesen 2 SNES Emulator Observations (USA Rev 0)

| Metric | Value | Method & Sample |
| --- | --- | --- |
| Python ↔ 65C816 Map16 parity | `2,304/2,304` Map16 tiles (`4,608 B`) + final 16-bit LFSR + `0` stray stock tiles (`rows 0..14`, Screens `1..14`) + crisp `1×1` mosaic (`$0DB0=$00`, `$0DAE=$0F`) | Stage 4 (5 WRAM-injected stages: `W1-1..W1-4` Boss + `W2-1`) & Stage 5 (2 native Mode 2 stages) in Mesen 2 |
| World pacing & Screen-12 Mini-Boss parity | Exact `$192E/$192F/$1930/$1DFB` (`W1` Emerald Forest x4 w/ `$12` Boss Music on `1-4` → `W2-1` Azure Sky) & rotating Mini-Boss Chuck (`$91/$92/$93/$95/$97`) | Stage 4 Mesen 2 verification (`src/smw_mesen_runner.py`) |
| Stage 2+ forge latency | `2.27–2.31 s` (`~49M` master cycles @ 21.48 MHz for `1,920` neural tiles; `2.59 s` on Stage 1 incl. splash) | Stage 4 Mesen 2 measurement (`src/smw_mesen_runner.py`, Stages `1..5`) |
| Mode 2 Goal Tape → Direct Stage 2 | Unassisted 12-screen Stage 1 Goal clear → direct `GM $0C -> $10 -> $12 -> $14` Stage 2 (`0` Overworld bounce, `0` Lua memory writes) | Stage 5 Mesen 2 playtest on real USA Rev 0 ROM |
| Yoshi's Island 2 ACE trigger | Observed `PC = $00:4A15` at `f=3338` → direct SMW Splash handover (`f=3352`) | Mode 1 launcher / showcase recorder on unmodified USA Rev 0 (not in 6-stage script) |
| Physical SNES-001 hardware | **Pending** | All live runs were verified in cycle-accurate Mesen 2; real console testing has not been run yet |

### 3. Static Build & Web Bundle Properties

| Component | Verified Value |
| --- | --- |
| 65C816 payload (`src/smw_inram_65816.py`) | `3,814 B` total (`2,635 B` code + `658 B` weights + `521 B` tables & SMW-style splash data, `0 B` column templates; fits Bank `$0E` `<= 3,856 B` with `42 B` spare & WRAM `$7FA000` `<= 4,096 B` with `282 B` spare) |
| Relocatable web bundle (`web/smw_patch_payload.bin`) | `3,962 B` (`SMW2` header + `41×16b`/`21×24b` relocs + `3,814 B` payload); bit-for-bit `cmp -s` verified in Stage 5 |
| Autonomous ACE Lua bridge (`web/smw_auto_ace_mesen.lua`) | `34,859 B` (clean-room generated by `src/smw_auto_ace_play.py`) |
| Browser patcher & rollout (`web/index.html`) | `0`-diff vs. Python across `patchSmwBytes`, double-patch rejection, and `11,520`-cell (3-seed × Normal+Boss × `192`-col) neural rollout in Node.js Stage 5; CSP + SHA-384 SRI on opt-in `nostalgist@0.17.1` JS wrapper (which fetches Snes9x WASM on Play) |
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
