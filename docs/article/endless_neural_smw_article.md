<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# The 1990 Cartridge Hijack: Streaming an Endless Neural *Super Mario World* at 60 FPS on Stock SNES Silicon

*Run a 658-byte neural network live on a 1990 SNES 65C816 CPU: zero Goal Tape, pixel-aligned `MVN` ring-buffer wraps, a clean-room 32×32 Armored Battle Mech boss, and real Game Over.*

---

If you ever gripped a Super Nintendo controller in the early 1990s, you still remember the first seconds of *Super Mario World* (© Nintendo): the bright blue sky over Yoshi's Island, the bounce of a green dinosaur under Mario's boots, spinning yellow turn blocks, and a full sprint toward a rising Goal Tape. Selling over 20 million copies, it defined 16-bit platforming inside a `512 KiB` cartridge driven by a 16-bit **[WDC 65C816](https://en.wikipedia.org/wiki/WDC_65C816)** CPU (`3.58 MHz` peak / `~2.68 MHz` effective on SlowROM & WRAM, `128 KiB` Work RAM, `64 KiB` Video RAM). Yet even a masterpiece has a final screen.

After fitting a live neural level generator inside a 1985 `40 KiB` NES cartridge in [Super Giovanni](https://mars-llm.github.io/super-giovanni-llm/), I wanted to push a harder engineering question on 1990 hardware. Could I leave the **original 1990 *Super Mario World* ROM untouched** (`0 / 524,288 bytes` patched), trigger a real 1990 controller-input **[Arbitrary Code Execution (ACE)](https://en.wikipedia.org/wiki/Arbitrary_code_execution)** glitch inside Yoshi's Island 2, and inject a **658-byte neural network** directly into SNES Work RAM that streams an endless, never-resetting stage live while keeping real SMW physics, enemies, lives, and Game Over intact? *(Note: despite `llm` in the GitHub organization name, this project uses a compact 2-layer integer MLP, not a Large Language Model.)*

Because this repository is strictly clean-room and hosts **zero** Nintendo ROMs, sprites, audio, or gameplay captures, both live Mesen 2 gameplay videos are embedded directly below from X ([28s random level & Battle Mech highlight](https://x.com/Marsmensch/status/2138984525086789923) and the [full 80s glitch-to-endless run](https://x.com/Marsmensch/status/2138826169449697674)), followed by the interactive browser exhibit that runs the exact same 658-byte neural network and patches your own legally dumped `.sfc`/`.smc` ROM across all four official releases (**USA Rev 0, Japan Rev 0, Europe PAL Rev 0 & Rev 1**) completely client-side with zero uploads.

Everything shipped in [mars-llm/smw-neural-infinite](https://github.com/mars-llm/smw-neural-infinite) is **clean-room MIT-licensed** (zero copyrighted Nintendo assets; the only third-party file is the MIT-licensed `tewtal/snes-pcm-streaming` controller ACE prefix credited in [`THIRD_PARTY_NOTICES.md`](https://github.com/mars-llm/smw-neural-infinite/blob/main/THIRD_PARTY_NOTICES.md)). I built the synthetic training corpus, integer MLP trainer, deterministic 65C816 assembler, streaming engine, `MVN` ring-buffer wrapper, 32×32 Armored Battle Mech boss, Mode-0 splash screen, and browser patcher from scratch, backed by a 6-stage verification pipeline (`scripts/verify_from_scratch.sh --strict`) that passes `6/6` checks in ~75 seconds across all four ROMs.

---

## 1. Two Hard Constraints: 0 Bytes Patched and Zero Pause at 60 FPS

A naive neural level generator on a 1990 SNES fails for two reasons:

1. **Full-stage inference stalls the console.** Generating an entire 12-screen stage (`192 cols × 10 rows = 1,920` neural tiles) upfront on a `3.58 MHz` 65C816 takes roughly `14` seconds of black loading screen. That breaks the feel of an endless arcade run.
2. **Stock *Super Mario World* levels end.** Crossing Screen 12 normally hits a Goal Tape, stops the music, fades to black, and returns Mario to the Overworld map.

To make *Super Mario World* run forever without a single black frame between laps, I split the problem into four hardware-native pieces that together occupy **`5,500 bytes`** (`3,824 B` of 65C816 code + `1,676 B` of read-only weights, lookup tables, and clean-room boss graphics) inside untouched SNES Work RAM at `$7F:9A7C..$7F:AFF7` (`8 bytes` spare before the state block at `$7F:B000`).

---

## 2. A 658-Byte Causal Per-Tile Neural Network (Zero Column Templates)

Rather than picking from hardcoded 4-column templates, [`src/train_smw_neural.py`](https://github.com/mars-llm/smw-neural-infinite/blob/main/src/train_smw_neural.py) trains a **2-layer causal per-tile MLP** (`16 → 24 ReLU → 10`, **`658 bytes`** total weights, **`624` MACs per tile**) on 140 synthetic procedural 12-screen stages with disjoint validation (`seed+77`) and held-out test (`seed+99`) splits.

For every tile `(row, col)`, the network reads 16 binary features: the local causal neighborhood (`below`, `left`, `left_below`, `left_floor`), row height, and 4-bit macro/micro style latents driven by a 16-bit Galois LFSR (`$B400`). It outputs one of 10 discrete tile classes (`sky`, `ground`, `turn_block`, `q_coin`, `q_powerup`, `cement`, `coin`, `pipe_l`, `pipe_r`, `enemy_spot`).

On the 65C816 CPU:
- **Layer 1 (`16 → 24 ReLU`, INT7 weights)** runs an `i`-outer binary zero-skip add/subtract loop with zero multiplications.
- **Layer 2 (`24 → 10`, INT5 weights)** uses the stock SNES Ricoh 5A22 8×8 hardware multiplier (`$00:4202/$4203 → $00:4216/$4217`) with Direct Page kept at `D = $0000`, so SMW's NMI and IRQ handlers stay safe during live `GM $14` gameplay.

### Controlled Same-Guardrail Benchmark (32 Seeds × 12 Screens = 61,440 Tiles)

Accuracy on synthetic stages alone does not prove a neural net beats random noise once a safety guardrail runs. To separate learned layout structure from rule-based repair fairly, [`docs/VERIFICATION.md`](https://github.com/mars-llm/smw-neural-infinite/blob/main/docs/VERIFICATION.md) runs four generators through the **exact same** 65C816 streaming guardrail (`commit_col_streaming_65816`):

| Model *(Same Guardrail)* | Raw BFS | Rep. BFS | Raw Pipes | Rep. Pipes | Edits | Tile Diff | Unique Scr. |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **658-B MLP (`16→24→10`)** | `18.8%` | **`100.0%`** | **`78.1%`** | **`100.0%`** | **`4.48%`** | **`29.82%`** | **`352/352`** |
| Row-Wise IID Noise | `9.4%` | `93.8%` *(fails 2/32)* | `0.0%` | `100.0%` | `14.15%` *(3.16× higher)* | `30.97%` | `352/352` |
| Row-Majority Prior | `100.0%` | `100.0%` | `100.0%` | `100.0%` | `0.05%` | `0.00%` *(flat grass)* | `1/352` |
| Uniform Random | `0.0%` | `0.0%` | `0.0%` | `100.0%` | `58.71%` | `66.08%` | `352/352` |

Two honest qualifications matter here:
1. The **`92.7%`** held-out accuracy (`+18.7 pp` over `74.0%` same-split row-majority; `82.73%` Macro-F1 across 20 unseen stages / `38,400` tiles, all 10 classes `≥ 66.85%` F1) measures tile classification on **synthetic procedural stages**, not original Nintendo levels.
2. The **`32/32` (`200/200` on a 200-seed sweep)** Big-Mario **[Breadth-First Search](https://en.wikipedia.org/wiki/Breadth-first_search)** check is **terrain-only** (it treats enemies as non-solid). Even so, the 658-byte MLP cuts guardrail edits by **`68.3%`** (`3.16×` fewer edits) compared to row-wise IID noise, achieves **`78.1%`** raw paired-pipe integrity vs. **`0.0%`** for noise, and produces **`0/384`** exact aligned or stride-1 overlap against the 140-stage training corpus (`24.1/160` mean nearest-neighbor Hamming distance).

---

## 3. Live Streaming & the `MVN` Ring-Buffer Wrap

Instead of forging all 192 columns behind a black screen, [`src/smw_streaming_65816.py`](https://github.com/mars-llm/smw-neural-infinite/blob/main/src/smw_streaming_65816.py) streams the stage live while Mario runs:

1. **Fast 3-Screen Boot (`48` columns, `3.48–4.21 s`):** On Yoshi's Island 2 (`$13BF == $2A`) entry, `smw_neural_forge` clears rows `0..14` across all 16 ring-buffer screens (`stray = 0`), forges the first 3 screens (`48` columns), shows our Mode-0 SNES PPU splash screen with a bouncing 16×16 **Pixel-Bot Giovanni** Easter Egg, and sets `5` real lives (`$0DBE = 4`).
2. **Background Forging Inside `GM $14` (`1` tile/frame steady-state, `2` tiles/frame catch-up):** Every frame after stock SMW gameplay (`JSR gm14_orig; JSL gm14_stream_hook; RTS`), the 65C816 forges **1 neural tile per frame** (`~155k / 357,368` master clocks ≈ **`43.5%` of a 60-Hz NTSC frame**, leaving headroom for stock SMW logic, measured live in Mesen 2 at **`6/454` (`1.3%`) lag frames = `98.7%` full 60 FPS** on USA Rev 0, `97.8%` on JP, `99.1%` 50 FPS on PAL Rev 0/1). If Mario sprints fast enough to close within 24 columns of `ST_GEN_COL`, the hook steps up to **2 tiles/frame** to keep terrain built ahead of the camera: at `2 × 43.5%` + SMW logic, those catch-up bursts deliberately trade frame rate for uninterrupted terrain (`669/1,338` = `50.0%` lag frames on USA; full 4-ROM `f_1t/lag_1t` and `f_2t/lag_2t` lines are published in [`docs/VERIFICATION.md`](https://github.com/mars-llm/smw-neural-infinite/blob/main/docs/VERIFICATION.md)). Each finished column passes through a single-column guardrail (capping pits at 2 columns, validating pipe pairs and headroom, converting hill edges to solid `$0145/$0148` SMW slopes) and writes straight into SMW's Map16 buffers (`$7E:C800/$7F:C800`).
3. **`MVN` 12-Screen Ring-Buffer Wrap (`3,072 px = 6 × 512 px`):** When Mario crosses Screen 12 (`$95 >= 12`), a 65C816 `MVN` block copy shifts Map16 Screens `12..15 → 0..3` (`1,728 B` each in `$7E` and `$7F`) and `ST_GRID` columns `192..255 → 0..63`, subtracting `12` screens (`3,072 px`) from Mario X, Layer 1 camera, active sprites, and the boss, and `6` screens (`1,536 px`) from Layer 2. Because `3,072` is an exact multiple of the SNES `512 px` BG1 tilemap width, the wrap is **pixel-aligned** (the copy frame itself takes ~`1.5–1.6` frames of CPU time, a single-frame hiccup with **zero black frames**, unbroken music, a timer refill to `400`, and an incremented lap count on SMW's HUD Bonus Stars `$0F48`).
4. **Live NMI CGRAM Biome Shift:** On every wrap, `gm14_stream_hook` writes two hardware-safe DMA packets (`BG Pal 0` and `BG Pal 1`) into SMW's native NMI CGRAM queue (`$7E:0682..$0696`) plus Back Area Color (`$7E:0701`), shifting the sky and clouds cleanly across four palettes (`Emerald Forest`, `Azure Sky`, `Sunset Canyon`, `Twilight Storm`) on the next VBlank without touching the PPU mid-frame.
5. **Real Lives & True SMW Game Over:** Dying decrements `$0DBE` normally and respawns into a fresh neural stream; losing your last life (`$0DBE == $FF`) exits `endless_gm0b_hook` with `A = 0` so stock 1990 SMW **`GAME OVER` (`GM $16/$17`)** plays normally.

---

## 4. A Clean-Room 32×32 Armored Battle Mech in 448 Bytes

Every 12 screens (`mario_col >= 168`), a flat neural Boss Arena (`cols 174..191`, guaranteed Power-Up `?`-block at `col 177`) rolls `(LFSR ^ WRAP_CNT) & 3` at `col 184`:
- **`1..3`:** Native 3-HP SMW Boss Chucks (`$91` Chargin', `$93` Bouncin', `$98` Puntin', initialized via `JSL $07F7D2`).
- **`0`:** A 100% original clean-room **`32×32` 8-color Armored Battle Mech** ([`src/smw_cyber_buster_65816.py`](https://github.com/mars-llm/smw-neural-infinite/blob/main/src/smw_cyber_buster_65816.py)): gunmetal and titanium armor, crimson slit visor, shoulder missile pod, glowing chest reactor, twin-barrel rail-cannon, and hydraulic legs.

Fitting a custom `32×32` boss plus projectiles, health bar, and explosion inside `448 bytes` required three SNES PPU tricks:
- **3bpp-to-4bpp VBlank expansion (`build_battle_mech_chr_3bpp`):** Storing 18 tiles (`16` tiles for 4× `16×16` OAM quadrants at `$E0..$EF` + `$FE` Rail-Cannon shot + `$FF` Reactor Core / Armor Bar orb) at 3 bits per pixel (`18 × 24 B = 432 B` + `16 B` OBJ Palette 6 = **`448 B`**) and writing bitplane 3 as zero during upload saves `144 bytes` with zero visual loss.
- **NMI/IRQ-safe forced-blank upload (`sub_cb_upload_chr`):** The uploader waits for VBlank with `D = $0000`, locks out interrupts (`PHP; SEI; STZ $4200`), switches `D = $2100` to push all 18 tiles to OBJ VRAM and the 16-byte Gunmetal/Crimson/Amber palette directly to CGRAM `$E0..$EF`, restores `INIDISP` from `$7E:0DAE` (preventing screen flashes), and restores `D = $0000` before re-enabling NMI/V-IRQ (`$A1`).
- **Zero-lag packed High-OAM (`$7E:0418..$041B`):** Writing `$AA` directly to `$7E:0418` for the four `16×16` Mech quadrants and `$00` for `8×8` shots, 6-segment Armor Bar, and 16-orb Reactor Meltdown keeps OAM slots `96..111` tear-free even during hit-flash frames.

---

## 5. Three Delivery Modes & Reproducible Verification

| Mode | ROM Bytes Modified | How It Runs | Verification Status |
| :--- | :---: | :--- | :--- |
| **Mode 1: Unmodified ROM ACE + Mesen 2 Bridge** (`./scripts/play.sh --ace`) | **`0 / 524,288 B`** | Pure controller inputs (`data/smw_ace_prefix.r16m`) trigger the real 1990 Yoshi's Island 2 sprite glitch (`PC = $00:4A15`). Mesen Lua bridges the `5,500 B` engine into `$7F:9A7C`, launches the splash screen, and hands 100% live control to you on `START`. | **Live-verified in Mesen 2** (3 seeds, `1,692/1,692` Map16 bit-exact parity, `stray = 0`, live streaming) |
| **Mode 2: Standalone Patched ROM** (`src/patch_smw.py` & Browser UI) | `6 B` GM hooks + `3,824 B` code + `1,676 B` data + **USA/JP (`512 KiB`)**: `24 B` Bank `$00` tramp (`$00:FF98`, 4-B guard) in 2 `$FF` caves (`16-B` guard); **PAL Rev 0/1 (`1 MiB` auto-expanded)**: `16 B` Bank `$00` tramp (`$00:FA10`, 4-B guard) + `22 B` Bank `$10:9F00` helper + Bank `$10:8000/$9000` | Runs natively with **zero Lua** in Mesen 2, Snes9x, bsnes, or opt-in Snes9x WASM in your browser. Dynamically retargets `KillMario` & `InitSpriteTables` and rejects already-patched ROMs. | **Live-verified in Mesen 2 across all 4 official ROMs** (`7/7` checks each: `BOOT`, `CB_SPAWN/LIVE/EXPLODE`, `MVN_WRAP`, `RESPAWN`, `GAMEOVER` + `0`-diff Python↔JS parity on both `512 KiB` and `1 MiB` layouts) |
| **Mode 3: Controller-Only `.r16m` ACE Movie PoC** (`src/build_smw_pure_ace_r16m.py`) | **`0 / 524,288 B`** | Combines the MIT-licensed `tewtal/snes-pcm-streaming` prefix with a `$4218`/`$4016` serial bootloader (`105,168 B`, `6,573` polls). | **Build determinism verified** (`cmp -s`); end-to-end `lsnes` replay pending |

Across four independent post-ACE Mesen 2 runs differing only by natural human `START` timing (`+0f`, `+1f`, `+3f`, `+5f`), every pair differs by **`30.3%–34.4%`** in neural tile topology (`581–661 / 1,920` tiles) and **`58.3%–87.0%`** in rendered `256×224` PPU pixels across all four biomes.

### Explicit Boundaries
- **Physical SNES-001 console testing is pending:** All live captures and cycle counts come from cycle-accurate Mesen 2 SNES.
- **Target ROM regions:** Mode 1 (`--ace`) requires **Super Mario World (USA Rev 0)** (`.sfc` `524,288 B` or `.smc` `524,800 B`, SHA-1 `6b47bb75d16514b6a476aa0c73a683a2a4c18765`, live-verified in Mesen 2). Mode 2 (`src/patch_smw.py` & Browser UI) dynamically relocates `GM $0B/$12/$14`, stock `KillMario` / `InitSpriteTables`, and auto-expands PAL ROMs to `1 MiB` Bank `$10` with a 16-byte Bank `$00` trampoline, **live-verified in Mesen 2 (`7/7` checks) and `0`-diff Python↔JS across all four official releases: USA Rev 0, Japan (NTSC-J) Rev 0, Europe (PAL) Rev 0, and Europe (PAL) Rev 1** (full SHA-1 table in [`README.md#bringing-your-own-rom`](https://github.com/mars-llm/smw-neural-infinite#bringing-your-own-rom)).
- **Browser emulator license:** The repository's original code is MIT-licensed (`roms_tracked = 0`). Clicking *Play in Browser* in the web UI opts into loading SHA-384 SRI-pinned `nostalgist@0.17.1` (Snes9x core, non-commercial license, attributed in [`THIRD_PARTY_NOTICES.md`](https://github.com/mars-llm/smw-neural-infinite/blob/main/THIRD_PARTY_NOTICES.md)).

---

## 6. Reproduce Everything From Scratch in ~42 Seconds

Even **without a ROM**, Stages 1, 2, 3, the ROM-independent Browser JS ↔ Python `5,760`-cell neural parity check in Stage 5, and Stage 6 run out of the box on Python 3.11+ and Node.js 18+. With a legally dumped USA Rev 0 ROM and Mesen 2, one command verifies all 6 stages under `PYTHONOPTIMIZE=1`:

```bash
git clone https://github.com/mars-llm/smw-neural-infinite.git
cd smw-neural-infinite
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
PYTHONOPTIMIZE=1 bash scripts/verify_from_scratch.sh --strict
```

### Play, Inspect & Audit

- **Open-Source Repository (MIT, 0 ROMs):** [github.com/mars-llm/smw-neural-infinite](https://github.com/mars-llm/smw-neural-infinite)
- **Supported ROMs & SHA-1 Setup Table:** [`README.md#bringing-your-own-rom`](https://github.com/mars-llm/smw-neural-infinite#bringing-your-own-rom) (All 4 official releases live-verified: USA Rev 0, Japan Rev 0, Europe PAL Rev 0 & Rev 1)
- **Full Verification & Benchmark Dossier:** [`docs/VERIFICATION.md`](https://github.com/mars-llm/smw-neural-infinite/blob/main/docs/VERIFICATION.md)
- **Agent & Architecture Invariants:** [`AGENTS.md`](https://github.com/mars-llm/smw-neural-infinite/blob/main/AGENTS.md)
- **Companion 1985 NES Project: Super Giovanni (`40 KiB` NROM-256):** [Live NES Demo & Article](https://mars-llm.github.io/super-giovanni-llm/) · [GitHub Repo](https://github.com/mars-llm/super-giovanni-llm)
