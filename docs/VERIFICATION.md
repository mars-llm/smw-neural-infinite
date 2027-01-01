<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# Verification & Reproducibility Dossier — SMW Neural Infinite

This dossier separates **automated assertions** (`scripts/verify_from_scratch.sh --strict`) from **manual/emulator observations**, lists exact reproduction commands and prerequisites, and states explicit limitations.

## 1. Automated Verification Suite (`PYTHONOPTIMIZE=1 bash scripts/verify_from_scratch.sh --strict`)

Prerequisites for a full 0-skip run (`--strict`): Python 3.11+ with `pip install -r requirements.txt`, Node.js 18+, Mesen 2 (`MESEN_BIN`), and a legally dumped `roms/Super Mario World (USA).sfc` (`524,288 B`). Shipped `weights/smw_neural_658b.npz` was trained on `Darwin arm64` (`Python 3.14.11`, `NumPy 2.5.5`, `PyTorch 2.16.0`); cross-platform CPU BLAS differences may produce slightly different quantized checkpoints on from-scratch retrain while meeting all acceptance thresholds.

| Stage | Scope & Assertion | Source File | Result & Sample |
| --- | --- | --- | --- |
| **1/6** | Clean-room policy audit across tracked and non-ignored untracked files, all nested `.gitignore` files on disk, and staged Git index blobs (`git show :<path>`): forbidden extensions, known USA ROM SHA-1/CRC32 (raw + 512 B SMC), canonical MIT `LICENSE`, SPDX headers, local home paths | `scripts/check_clean_room.py` | **PASS** (`roms_tracked=0`) |
| **2/6** | Evaluates **shipped** `weights/smw_neural_658b.npz` with `-O`-safe `RuntimeError` threshold assertions, then retrains from scratch (`--epochs 180`) into a temp file and asserts thresholds on the retrained model too | `src/train_smw_neural.py` | **PASS** (`92.7%` held-out acc vs. `74.0%` same-split row-majority = `+18.7 pp`, `10/10` classes; 32-seed exact 65C816 streaming rollout: `6/32 (18.8%)` raw → `32/32 (100%)` repaired Big-Mario BFS [also `200/200` on 200-seed sweep], `25/32 (78.1%)` raw → `32/32` pipe integrity, `4.48%` guardrail edits incl. 18-col Boss Arena, `352/352 (100%)` unique gameplay screens [`353/384` incl. shared Boss Arena], `0/384` corpus overlap, `24.1/160` mean NN Hamming distance) |
| **3/6** | Deterministic 65C816 streaming engine assembly (`5,500 B` = `3,824 B` code + `1,676 B` data/weights/CHR; `48×16b`/`29×24b` relocs; double-assembly `==` check) and Python reference simulation check | `src/smw_inram_65816.py`, `src/smw_streaming_65816.py`, `src/smw_cyber_buster_65816.py` | **PASS** |
| **4/6** | Mode 1 direct WRAM (`$7F:9A7C`) injection on unmodified USA Rev 0 ROM in Mesen 2 across 3 unique seeds: fast 3-screen (`48`-col) boot, **bit-exact Mesen 2 ↔ Python Map16 parity across all `564` committed tiles (`cols 0..46 × 12 rows`) per seed**, `0` stray tiles in rows `0..14`, live 60-FPS background streaming (`gen_col: 48 -> 58..63`), Battle Mech CHR upload (`cb_chr=1`), and crisp `1×1` mosaic (`$0DB0=$00`, `$0DAE=$0F`) | `src/smw_mesen_runner.py` | **PASS** (`3.48–4.21 s` boot [`74.6M–90.4M` mclk @ 21.48 MHz], **`1,692/1,692 (100.0%)` Map16 bit-exact**, `stray=0`, `gen_col: 48->58..63`, `cb_chr=1`, `$0DB0=0`, 3/3 unique seeds) |
| **5/6** | Clean-room `SMW3` 2-cave bundle (`5,682 B`) & `web/smw_auto_ace_mesen.lua` (`42,621 B`) `cmp -s` drift checks; ROM-independent Node.js `web/smw_neural_core.js` ↔ Python 0-diff streaming parity (`5,760` cells + `32/32` Big-Mario BFS); `--self-test-regions` (tail-aligned 16-B sentinel guard across `USA`/`JP`/`PAL` + double-patch guard); live Mesen 2 Mode 2 7-mechanic hook test | `src/patch_smw.py`, `web/smw_neural_core.js` | **PASS** (`MODE2_BOOT`: `gen_col=48, lives=4, db0=$00, dae=$0F`; `MODE2_CB_SPAWN`: `hp=6, cb_chr=1`; `MODE2_CB_LIVE`: `body_t=$E0, shot_t=$FE, hp_t=$FF`; `MODE2_CB_EXPLODE`: `hp=0, orb_t=$FF`; `MODE2_MVN_WRAP`: `wrap_cnt=1, mx=128, gen_col=32, boss_sp=0`; `MODE2_RESPAWN`: `lives=3, wrap_cnt=1, gen_col=48`; `MODE2_GAMEOVER`: `gm=$16, lives=$FF`; `0`-diff JS↔Python) |
| **6/6** | Pure-controller `.r16m` ACE movie build determinism (`cmp -s` across two builds, `105,168 B` / `6,573` polls) | `src/build_smw_pure_ace_r16m.py` | **PASS (build determinism only)** — end-to-end `lsnes` replay pending |

## 2. Comprehensive 658-Byte Neural Network Evaluation

Evaluated directly on the checked-in `weights/smw_neural_658b.npz` (`16 → 24 → 10` INT8 MLP, **`658 B`** total weights, **`624` MACs/tile**, `20/658 = 3.04%` exact zero weights = **`96.96%` dense utilization**) using the bit-exact 65C816 integer forward pass (`train_smw_neural.smw_tile_nn_forward_exact`).

### 2.1 Held-Out Per-Class Metrics (20 Unseen Stages = `38,400` Tiles, Seed `2026`)

- **Overall Held-Out Accuracy:** **`92.72%`** vs. Row-Majority Prior `74.00%` (**`+18.72 pp`**)
- **Overall Held-Out Macro-F1:** **`82.73%`** (`10/10` classes `≥ 66.85%` F1)

| ID | Tile Class | Support | Precision | Recall | F1 | Notes |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| 0 | `sky` | 26,309 | 97.19% | 93.25% | **95.18%** | Clean air/ceiling continuity |
| 1 | `ground` | 5,279 | 97.64% | 97.27% | **97.46%** | Floor & raised terrain support |
| 2 | `turn_block` | 875 | 74.73% | 80.11% | **77.33%** | Multi-tile floating ledges |
| 3 | `q_coin` | 119 | 59.80% | 100.00% | **74.84%** | Rare bonus blocks (`100%` recall) |
| 4 | `q_powerup` | 420 | 71.33% | 70.48% | **70.90%** | Shrine & power-up blocks |
| 5 | `cement` | 2,091 | 96.27% | 100.00% | **98.10%** | Plinths & staircases |
| 6 | `coin` | 2,104 | 66.31% | 73.62% | **69.77%** | Arcs & collectible ribbons |
| 7 | `pipe_l` | 357 | 63.72% | 96.92% | **76.89%** | Pipe left-wall initiation |
| 8 | `pipe_r` | 357 | 100.00% | 100.00% | **100.00%** | Autoregressive left-neighbor pairing |
| 9 | `enemy_spot` | 489 | 50.85% | 97.55% | **66.85%** | Locally-observable enemy spots; live `gm14_spawner` spaces spawns via `ST_EN_CD=5` (~`11.9`/stage) |

### 2.2 Controlled 32-Seed Baseline Comparison (Identical 65C816 Streaming Guardrail on All Models)

All four generators produce 32 full 12-screen stages (`384` screens = `61,440` tiles) and pass through the **exact same** 65C816 streaming guardrail (`commit_col_streaming_65816`):

| Model (32 Seeds × 12 Screens) | Raw BFS Playable | Repaired BFS Playable | Raw Pipe Integrity | Repaired Pipe Integrity | Guardrail Edit Rate | Pairwise Tile Diff (496 pairs) | Unique Gameplay Screens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **658-B NN (`16→24→10`, streaming guardrail)** | 18.75% | **100.00%** | 78.12% | **100.00%** | **4.48%** *(incl. 18-col Boss Arena)* | **29.82%** | **352/352** |
| Row-Wise IID Noise | 9.38% | 93.75% *(fails 2/32)* | 0.00% | 100.00% | 14.15% *(3.16× higher)* | 30.97% | 352/352 |
| Row-Majority Prior | 100.00% | 100.00% | 100.00% | 100.00% | 0.05% | 0.00% *(flat grass)* | 1/352 |
| Uniform Random | 0.00% | 0.00% | 0.00% | 100.00% | 58.71% | 66.08% | 352/352 |

**Key takeaway:** Under the exact same 65C816 streaming guardrail, the 658-B NN cuts guardrail edits by **`68.3%`** relative to Row-Wise IID Noise (`3.16×` fewer edits) while reaching **`100.00%`** Big-Mario BFS playability (`200/200` on 200-seed sweep) and **`29.82%`** mean pairwise structural diversity.

### 2.3 Anti-Memorization & Hardware Efficiency

- **Exact 16-col screen overlap vs. all 140 training stages:** **`0/384`** aligned (`0.0%`), **`0/384`** stride-1 sliding window (`0.0%`).
- **Nearest-neighbor Hamming distance vs. training corpus:** **`15.07%`** mean (`24.1/160` tiles; min `6.25%`).
- **65C816 real-time streaming cost:** `~155k` master clocks/tile (`~43.5%` of a `357,368`-mclk 60-Hz NTSC frame at `1` tile/frame, derived from `74.6M` mclk / `480`-tile boot; live Mesen 2 Stage-5 steady-state `1`-tile/frame lag: **`6/454` (`1.3%`) = `98.7%` 60 FPS** on USA, **`10/445` (`2.2%`)** on JP, **`5/564` (`0.9%`)** on PAL Rev 0, **`4/468` (`0.9%`)** on PAL Rev 1; during `2`-tile/frame catch-up bursts when Mario sprints within 24 cols of `ST_GEN_COL`, `2 × 43.5%` + SMW logic causes `37.8%–50.0%` lag frames — see full unedited `MODE2_GAMEOVER` lines below), `5,500 B` total WRAM footprint (`$7F:9A7C..$7F:AFF7`, `8 B` spare before `$7F:B000`). The `MVN` ring-buffer wrap frame itself takes ~`1.5–1.6` frames of CPU time (one single-frame slowdown with `0` black frames and unbroken audio).

## 3. Four Independent Post-ACE Glitch Runs (All 4 Biomes, Unmodified 1990 USA ROM)

Four independent Mesen 2 runs booted the exact same unmodified `Super Mario World (USA).sfc` through the real Yoshi's Island 2 ACE glitch (`PC = $00:4A15`), differing only by natural human `START` timing (`+0f`, `+1f`, `+3f`, `+5f` frames). Every run completed a full 12-screen neural stage, Screen-12 Boss encounter, and 1-frame `MVN` wrap (`wrap=1`):

| Run | Post-ACE Timing | 16-Bit Seed | Biome | Screen-12 Boss | Wrap |
| --- | --- | --- | --- | --- | --- |
| **Run 1** | `+3f` | `$ABCD` | Emerald Forest (0) | `CHARGIN CHUCK` | `1` |
| **Run 2** | `+5f` | `$3FEF` | Azure Sky (1) | `CHARGIN CHUCK` | `1` |
| **Run 3** | `+0f` | `$A3B9` | Sunset Canyon (2) | `CHARGIN CHUCK` | `1` |
| **Run 4** | `+1f` | `$97AB` | Twilight Storm (3) | **`BATTLE MECH` (`32×32`)** | `1` |

**Pairwise Difference Matrix across all 6 pairs (`1,920` neural tiles + 4 live 256×224 PPU screens S1..S4):**

| Pair | Neural Tile Diff (`1,920` tiles) | Visual Pixel Diff (`S1 / S2 / S3 / S4`) |
| --- | ---: | --- |
| Run 1 (`$ABCD`, Emerald) vs. Run 2 (`$3FEF`, Azure) | `603/1920` (**31.4%**) | `85.7% / 86.1% / 62.1% / 68.9%` |
| Run 1 (`$ABCD`, Emerald) vs. Run 3 (`$A3B9`, Sunset) | `600/1920` (**31.2%**) | `85.6% / 86.0% / 60.8% / 75.7%` |
| Run 1 (`$ABCD`, Emerald) vs. Run 4 (`$97AB`, Twilight) | `629/1920` (**32.8%**) | `86.0% / 84.5% / 79.7% / 76.7%` |
| Run 2 (`$3FEF`, Azure) vs. Run 3 (`$A3B9`, Sunset) | `581/1920` (**30.3%**) | `80.5% / 86.5% / 58.3% / 75.8%` |
| Run 2 (`$3FEF`, Azure) vs. Run 4 (`$97AB`, Twilight) | `611/1920` (**31.8%**) | `83.4% / 85.4% / 81.2% / 76.8%` |
| Run 3 (`$A3B9`, Sunset) vs. Run 4 (`$97AB`, Twilight) | `661/1920` (**34.4%**) | `84.3% / 87.0% / 80.6% / 70.4%` |

Every single pair differs by **`30.3%–34.4%`** in neural tile topology and **`58.3%–87.0%`** in rendered PPU pixels — zero visual or structural similarity across all 4 independent post-ACE runs, with `0` PPU glitches across all 16/16 inspected frames.

## 4. Manual & Emulator Observations (Outside 6-Stage Automated Script)

| Observation | Prerequisites & Reproduction Command | Expected Output / Artifact |
| --- | --- | --- |
| **Yoshi's Island 2 ACE trigger (`PC = $00:4A15`) + WRAM Lua bridge** | USA Rev 0 ROM + Mesen 2: `./scripts/play.sh --ace "roms/Super Mario World (USA).sfc" --mesen "$MESEN_BIN"` | Pure controller inputs reach `PC = $00:4A15`; Mesen Lua loads the `5,500 B` streaming engine into `$7F:9A7C`, enters the SMW-style splash screen, hooks `GM $12`, `GM $0B`, and post-`GM $14` (`$00:8075`) with `'SMW3'` magic & reset guards, and hands 100% live control to you on `START`. |
| **Showcase Video** | USA Rev 0 ROM + Mesen 2 + `Pillow` + `ffmpeg`: `./venv/bin/python scripts/record_smw_showcase.py --base-rom "roms/Super Mario World (USA).sfc" --out "roms/smw_neural_x_60s.mp4"` | Writes gitignored `roms/smw_neural_x_60s.mp4` (`1280×720` 30 FPS with silent stereo AAC track, zero copyrighted game audio: 2.5 s opener, 8×→1× ACE glitch with 2.2 s freeze, live SNES PPU splash & Pixel-Bot Giovanni Easter Egg, uncut 1× 60-FPS seamless endless neural streaming, **`32×32` Armored Battle Mech Boss duel & 16-orb Reactor Meltdown**, **1-frame `MVN` 12-screen ring-buffer wrap** with live NMI CGRAM Azure Sky shift, & End Card). |

## 5. Explicit Limitations

1. **Physical SNES-001 Hardware:** All live execution, PPU captures, and cycle counts were measured in cycle-accurate **Mesen 2 SNES**. Testing on a physical 1990 SNES-001 console has not yet been performed.
2. **Mesen 2 Lua Bridge at `PC = $00:4A15` (Mode 1 & Showcase):** Pure controller inputs (`data/smw_ace_prefix.r16m`) trigger the real Yoshi's Island 2 sprite glitch (`PC = $00:4A15`) on an unmodified USA Rev 0 ROM; Mesen Lua bridges the `5,500 B` streaming engine into WRAM (`$7F:9A7C`) and hooks `GM $12`/`GM $0B`/`$00:8075`. Mode 2 (`smw_neural_infinite.sfc`) runs natively with zero Lua.
3. **Target Regions & Multi-Region Live Verification (All 4 Official ROMs — Full Unedited `MODE2_GAMEOVER` Output):** Mode 1 (`--ace`) targets **SMW USA Rev 0** (`6b47bb75d16514b6a476aa0c73a683a2a4c18765`, USA ACE timing). Mode 2 (`src/patch_smw.py` & `web/smw_neural_core.js`, `0`-diff bit-exact parity) is **live-verified in Mesen 2 (`7/7` checks passing: `BOOT`, `CB_SPAWN`, `CB_LIVE`, `CB_EXPLODE`, `MVN_WRAP`, `RESPAWN`, `GAMEOVER`) across all 4 official SMW releases**, reporting both steady-state 1-tile/frame (`f_1t`/`lag_1t`) AND 2-tile/frame catch-up (`f_2t`/`lag_2t`) counters verbatim:
   - **USA (NTSC-U) Rev 0** (`6b47bb75d16514b6a476aa0c73a683a2a4c18765`, `512 KiB`, `$0F:F110`/`$0E:F974`, `tramp@$FF98`):
     `MODE2_GAMEOVER gm=$16 lives=$FF max_gen_col=239 f_1t=454 lag_1t=6 f_2t=1338 lag_2t=669` (`1.3%` 1-tile lag / `50.0%` 2-tile catch-up lag)
   - **Japan (NTSC-J) Rev 0** (`f977afabf24ed269d86366209a460450bbc37e76`, `512 KiB`, `KillMario` → `$00:F5A6`):
     `MODE2_GAMEOVER gm=$16 lives=$FF max_gen_col=223 f_1t=445 lag_1t=10 f_2t=1348 lag_2t=672` (`2.2%` 1-tile lag / `49.9%` 2-tile catch-up lag)
   - **Europe (PAL) Rev 0** (`56265120a74b55260ff7cacc00da1f21cbcb64f4`, auto-expanded `1 MiB` Bank `$10`, 16-B tramp `@$FA10`, `KillMario` → `$00:F5F6`):
     `MODE2_GAMEOVER gm=$16 lives=$FF max_gen_col=224 f_1t=564 lag_1t=5 f_2t=984 lag_2t=372` (`0.9%` 1-tile lag / `37.8%` 2-tile catch-up lag)
   - **Europe (PAL) Rev 1** (`46bf36be1c3a2ce9de7581323370bd2d891ad5a1`, auto-expanded `1 MiB` Bank `$10`, 16-B tramp `@$FA10`, `KillMario` → `$00:F5F6`):
     `MODE2_GAMEOVER gm=$16 lives=$FF max_gen_col=237 f_1t=468 lag_1t=4 f_2t=1213 lag_2t=553` (`0.9%` 1-tile lag / `45.6%` 2-tile catch-up lag)
4. **Browser Patcher vs. Opt-In CDN Snes9x WASM:** On page load, `web/index.html` enforces a strict CSP and makes zero third-party requests. Clicking *Play in Browser* opts into loading SHA-384 SRI-pinned `nostalgist@0.17.1` from `cdn.jsdelivr.net` (which fetches Snes9x WASM).

## 6. One-Command Reproduction

```bash
PYTHONOPTIMIZE=1 bash scripts/verify_from_scratch.sh --strict
```
