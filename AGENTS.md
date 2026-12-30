<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# AGENTS.md — SMW Neural Infinite

This document describes the architecture, methodology, supported ROMs, invariants, and clean-room rules for both human contributors and AI coding agents working on `smw-neural-infinite`.

---

## 1. Goal & Demonstration Scope

`smw-neural-infinite` demonstrates that a **658-byte quantized neural network** (packaged inside a **`3,856 B`** 65C816 payload) can run natively on the 1990 Super Nintendo (SNES) Ricoh 5A22 CPU to generate endless, 12-screen *Super Mario World* stages, enemy placements, world progression, and real 1990 SMW boss room rotations without column templates at inference time and without external co-processors.

- **Mode 1 (`./scripts/play.sh --ace`) — Unmodified-ROM ACE + Mesen 2 WRAM Bridge:** Boots a 100% unmodified *Super Mario World (USA Rev 0)* ROM (`0 / 524,288 B` patched), drives pure controller inputs (`data/smw_ace_prefix.r16m`) to trigger the 1990 Yoshi's Island 2 sprite-table ACE exploit (`PC = $00:4A15`), bridges the `3,856 B` 65C816 payload into untouched WRAM (`$7F:A000`) via Mesen 2 Lua, displays the live SNES PPU splash screen + Pixel-Bot Giovanni Easter Egg, and immediately hands 100% live controller input to the player.
- **Mode 2 (`src/patch_smw.py` & `web/index.html`) — Standalone 512 KiB LoROM Patcher (Zero Lua):** Dynamically locates `GM $12`, `GM $0B`, and `GM $0C` handlers plus free `$FF` caves across Banks `$0F..$06`, relocates the `3,856 B` 65C816 payload, and runs completely natively (zero Lua) in Mesen 2, Snes9x, bsnes, or in-browser via opt-in Snes9x WASM.
- **Mode 3 (`src/build_smw_pure_ace_r16m.py`) — Pure-Controller `.r16m` ACE Movie PoC:** Deterministic single-stage `.r16m` build (`91,952 B`, `5,747` polls) combining `data/smw_ace_prefix.r16m` with a `$4218`/`$4016` serial bootloader (build determinism verified; end-to-end `lsnes` replay & persistent WRAM hook remain open).

---

## 2. Supported ROMs & User Responsibility

Users **must supply their own legally dumped ROM locally** inside the gitignored `roms/` directory:

| ROM Variant | Format & Size | Mode 1 (`--ace`) | Mode 2 (Patcher & Web UI) | Verification Status |
| --- | --- | --- | --- | --- |
| **Super Mario World (USA / NTSC-U Rev 0)** | `.sfc` (`524,288 B`) or `.smc` (`524,800 B`, auto-stripped) | Supported (exact SHA-1 `6b47bb75d16514b6a476aa0c73a683a2a4c18765`) | Supported | **Live-verified in Mesen 2** (Stages 1–5 Mode 1 + unassisted Mode 2 Goal Tape → Direct Stage 2) |
| **Super Mario World (Japan / NTSC-J Rev 0)** | `.sfc` (`524,288 B`) or `.smc` (`524,800 B`) | Not supported (USA ACE timing) | Dynamic Bank `$0F..$06` relocation | Verified via synthetic USA-derived Bank-`$0E` fixture (`--self-test-regions`); real JP dump pending |
| **Super Mario World (Europe / PAL Rev 0/1)** | `.sfc` (`524,288 B`) or `.smc` (`524,800 B`) | Not supported (USA ACE timing) | Dynamic Bank `$0F..$06` relocation | Verified via synthetic headered PAL-`.smc` fixture (`--self-test-regions`); real PAL dump pending |

Physical SNES-001 console verification has not yet been performed; all live captures and cycle measurements are from cycle-accurate Mesen 2 SNES.

---

## 3. Core Architectural Invariants (DO NOT BREAK)

1. **65C816 Payload & WRAM Budgets:**
   - Total assembled payload (`src/smw_inram_65816.py`) MUST stay **`<= 3,856 B`** (real untouched Bank `$0E` `$FF` cave, hard-asserted in `build_smw_65816_payload`) and **`<= 4,096 B`** (`$7F:A000..$7F:AFFF` WRAM pocket). Current size: **`3,856 B`** (**`1 B` spare in Bank `$0E`**).
   - `ST_GRID` (`10 × 192 = 1,920 B`) lives at `$7F:B200..$7F:B97F`; `ST_SPR_BUF` lives at `$7F:B100..$7F:B1FF`; zero overlap with Map16 `$7F:C800`.
   - All `col` (`0..191`) comparisons MUST use unsigned branches (`BCC`/`BCS`/`BEQ`/`BNE`) — NEVER signed `BMI`/`BPL` (since `col >= 128` sets bit 7).
2. **Terrain, Coin, Power-Up & Mosaic Hardware Correctness:**
   - Row 24 (`r = 9`) MUST ALWAYS emit `$0100` (Grass Top), NEVER passable `$003F`.
   - Elevated hills (`r = 6..8`) MUST fill solid down to `r = 9`, convert isolated 1-col pillars to 4-side-solid `$0130` Cement, and wrap edges in 4-side-solid `$0145/$0148/$014B/$014C` foreground hill tiles.
   - Gold coins use `$002B`; Power-Up `?`-blocks use `$011F` (Super Mushroom / Fire Flower, NOT `$0126` Yoshi Egg); FG palette stays locked `$7E:192F = $00`.
   - `GM $12` entry (`src/smw_inram_65816.py`) MUST reset `$0DAE=$00, $0DAF=$00, $0DB0=$F0, $0DB1=$01` before the `nscr < 15` guard so BOTH neural Stages 2+ AND all 4 real Boss Rooms stay 1×1 pixel-sharp (`$0DB0 == $00` in `GM $14`).
   - Clear rows `0..14` across Screens `1..14` (`stray=0`) and zero `$7E:14C8..$14D3` + `$7E:1938..$19B7` at `GM $12` to eliminate ghost stock sprites.
3. **World Pacing, Screen-12 Mini-Bosses & Real 1990 SMW Boss Rooms:**
   - 12 neural screens (`192` cols = `2,304` Map16 tiles), Goal Gate on Screen 13, Walkout on Screen 14 (`15` screens total).
   - World style rotates every 4 stages: `world = ((stage_cnt - 1) >> 2) & 3` (W1 Emerald, W2 Azure, W3 Highlands, W4 Storm).
   - Screen 12 places a guaranteed Power-Up (`col 179`) + 1v1 Mini-Boss Chuck (`col 184`). Regular enemies rotate through 8 verified clean-GFX YI2 sprites (`$04,$05,$06,$07,$08,$09,$0F,$BD`).
   - Hook BOTH `GM $0C` (Goal Tape) and `GM $0B` (death) via `endless_gm0b_hook` (gated on `$13BF == $2A` for soft-reset safety): on `(ST_STAGE_CNT & 3) == 3`, increment `ST_STAGE_CNT` (wrapping `0xFF -> 0x10`), clear Yoshi `$0DC1/$187A`, and warp natively into **4 real 1990 SMW Boss Rooms** (`$0195` Reznor, `$00CC` Morton, `$0193` Wendy, `$01C7` Bowser) by writing `tbl_boss_lo` to `$19B8` and `tbl_boss_hi` to **`$1F11` & `$1F12`** (2P Luigi); otherwise reload Level `$0106` directly in ~53 frames (`0` Overworld bounce) with a clean `400` timer (`$0F31=4, $0F32=0, $0F33=0`).
4. **Python ↔ 65C816 ↔ Browser JS Bit-Parity:**
   - `src/train_smw_neural.py`, `src/smw_inram_65816.py`, and `web/smw_neural_core.js` (loaded by `web/index.html`) MUST stay 0-diff bit-exact across `192`-col stages. Whenever payload or weights change, regenerate `web/smw_patch_payload.bin` and `web/smw_auto_ace_mesen.lua` via `./scripts/play.sh --web --rebuild-web`.

---

## 4. Strict Clean-Room & Legal Hygiene

- **NEVER** commit ROM files (`.sfc`, `.smc`, `.swc`, `.fig`), binary patches (`.ips`, `.bps`, `.ups`, `.xdelta`), save states, emulator captures containing Nintendo graphics/video (`roms/*.mp4`, `roms/*.png`), or any copyrighted Nintendo data.
- Gameplay videos and screenshots belong on external social media (e.g., X) only — link to the X demonstration from `README.md` instead of hosting Nintendo footage in Git.
- Every tracked source file MUST carry the `SPDX-License-Identifier: MIT` header and pass `scripts/check_clean_room.py` (`roms_tracked=0`, both working tree + Git index + nested `.gitignore` check).
- Keep third-party attributions accurate in `THIRD_PARTY_NOTICES.md`.

---

## 5. Canonical Commands

```bash
# Clean-room & license audit
./venv/bin/python scripts/check_clean_room.py

# Full 6-stage from-scratch strict verification (under PYTHONOPTIMIZE=1)
PYTHONOPTIMIZE=1 bash scripts/verify_from_scratch.sh --strict

# Play locally (Mode 1 unmodified ROM ACE / Mode 2 patched ROM / Local Web UI)
./scripts/play.sh --ace "roms/Super Mario World (USA).sfc"
./scripts/play.sh "roms/Super Mario World (USA).sfc"
./scripts/play.sh --web

# Render local showcase video (gitignored roms/smw_neural_x_60s.mp4, for X posting only)
./venv/bin/python scripts/record_smw_showcase.py --base-rom "roms/Super Mario World (USA).sfc" --out "roms/smw_neural_x_60s.mp4"
```
