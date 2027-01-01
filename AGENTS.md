<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# AGENTS.md — SMW Neural Infinite

This document describes the architecture, methodology, supported ROMs, invariants, and clean-room rules for both human contributors and AI coding agents working on `smw-neural-infinite`.

---

## 1. Goal & Demonstration Scope

`smw-neural-infinite` demonstrates that a **658-byte quantized neural network** (packaged inside a **`5,500 B`** 65C816 streaming engine) can run natively at **60 FPS** on the 1990 Super Nintendo (SNES) Ricoh 5A22 CPU to stream an **endless, never-resetting *Super Mario World* level** with zero Goal Tape, zero black loading screens between laps, a **1-frame `MVN` 12-screen ring-buffer wrap** with NMI-safe SMW CGRAM queue (`$7E:0682`) biome shifts, a **random Boss every 12 screens** (including a 100% original clean-room **`32×32` Armored Battle Mech** Boss in SNES OAM), and **real lives / true SMW Game Over** when your last life is lost.

- **Mode 1 (`./scripts/play.sh --ace`) — Unmodified-ROM ACE + Mesen 2 WRAM Bridge:** Boots a 100% unmodified *Super Mario World (USA Rev 0)* ROM (`0 / 524,288 B` patched), drives pure controller inputs (`data/smw_ace_prefix.r16m`) to trigger the 1990 Yoshi's Island 2 sprite-table ACE exploit (`PC = $00:4A15`), bridges the `5,500 B` 65C816 streaming engine into untouched WRAM (`$7F:9A7C`) via Mesen 2 Lua, displays the live SNES PPU splash screen + Pixel-Bot Giovanni Easter Egg, hooks `GM $12`, `GM $0B`, and post-`GM $14` (`$00:8075`) with `'SMW3'` magic & reset guards, and immediately hands 100% live controller input to the player.
- **Mode 2 (`src/patch_smw.py` & `web/index.html`) — Standalone Multi-Region LoROM Patcher (Zero Lua):** Dynamically locates `GM $12`, `GM $0B`, `GM $14`, `KillMario`, and `InitSpriteTables` (aborting if any signature is missing), packs `3,824 B` code + `1,676 B` data into 2 `$FF` caves (`512 KiB` USA/JP with `24 B` Bank `$00` tramp `@$FF98`) or auto-expands to `1 MiB` Bank `$10` (`16 B` Bank `$00` tramp `@$FA10` + `22 B` Bank `$10:9F00` helper for PAL Rev 0/1), and runs natively (zero Lua) across all 4 official SMW releases in Mesen 2, Snes9x, bsnes, or opt-in Snes9x WASM.
- **Mode 3 (`src/build_smw_pure_ace_r16m.py`) — Pure-Controller `.r16m` ACE Movie PoC:** Deterministic `.r16m` build (`105,168 B`, `6,573` polls) combining `data/smw_ace_prefix.r16m` with a `$4218`/`$4016` serial bootloader (build determinism verified in Stage 6; end-to-end `lsnes` replay remains open).

---

## 2. Supported ROMs & User Responsibility

Users **must supply their own legally dumped ROM locally** inside the gitignored `roms/` directory:

| ROM Variant | Format & SHA-1 (`.sfc` `524,288 B` / `.smc` `524,800 B`) | Mode 1 (`--ace`) | Mode 2 (Patcher & Web UI) | Verification Status |
| --- | --- | --- | --- | --- |
| **Super Mario World (USA / NTSC-U Rev 0)** | `6b47bb75d16514b6a476aa0c73a683a2a4c18765` | Supported | Supported (`512 KiB` LoROM) | **Live-verified in Mesen 2** (Mode 1 3-seed + Mode 2 7/7 checks, `0`-diff Python↔JS) |
| **Super Mario World (Japan / NTSC-J Rev 0)** | `f977afabf24ed269d86366209a460450bbc37e76` | Not supported (USA ACE timing) | Supported (`512 KiB` LoROM, `KillMario` → `$00:F5A6`) | **Live-verified in Mesen 2** (Mode 2 7/7 checks, `0`-diff Python↔JS) |
| **Super Mario World (Europe / PAL Rev 0)** | `56265120a74b55260ff7cacc00da1f21cbcb64f4` | Not supported (USA ACE timing) | Supported (`1 MiB` Bank `$10` auto-expansion + 16-B Bank `$00` tramp, `KillMario` → `$00:F5F6`) | **Live-verified in Mesen 2** (Mode 2 7/7 checks, `0`-diff Python↔JS) |
| **Super Mario World (Europe / PAL Rev 1)** | `46bf36be1c3a2ce9de7581323370bd2d891ad5a1` | Not supported (USA ACE timing) | Supported (`1 MiB` Bank `$10` auto-expansion + 16-B Bank `$00` tramp, `KillMario` → `$00:F5F6`) | **Live-verified in Mesen 2** (Mode 2 7/7 checks, `0`-diff Python↔JS) |

Physical SNES-001 console verification has not yet been performed; all live captures and cycle measurements are from cycle-accurate Mesen 2 SNES.

---

## 3. Core Architectural Invariants (DO NOT BREAK)

1. **65C816 Payload & WRAM Budgets:**
   - Assembled payload (`src/smw_inram_65816.py` + `smw_streaming_65816.py` + `smw_cyber_buster_65816.py` + `smw_splash_65816.py`): **`5,500 B` total** = **`3,824 B` code** (`<= 3,840 B` Bank `$0E` safe cave with 16-B sentinel guard, `16 B` spare) + **`1,676 B` read-only data** (`tbl_w1..tbl_sp_cmds`, `<= 2,048 B` Bank `$07` safe cave). Fits contiguously inside untouched WRAM `$7F:9A7C..$7F:AFF7` (`5,508 B` window, `8 B` spare before `$7F:B000`).
   - `ST_GRID` (`256 cols × 10 rows = 2,560 B`) lives at `$7F:B200..$7F:BBFF` (zeroed at `GM $12` boot so 1-frame `MVN` wrap has `0` uninitialized RAM reads); Battle Mech state (`CB_*`) lives at `$7F:B0B0..$7F:B0CF`; zero overlap with Map16 `$7F:C800`.
   - All `col` (`0..255`) comparisons MUST use unsigned branches (`BCC`/`BCS`/`BEQ`/`BNE`) — NEVER signed `BMI`/`BPL`.
2. **60-FPS Streaming, 1-Frame `MVN` Wrap & Real Lives:**
   - `GM $12` forges `48` cols (`3` screens, `~3.5 s`), clears rows `0..14` across all `16` ring-buffer screens (`stray=0`), resets `$0DAE/$0DAF/$0DB0/$0DB1` for crisp `1×1` mosaic, and initializes `5` real lives (`$0DBE = 4`) on cold boot ONLY.
   - `gm14_stream_hook` runs after stock `GM $14` (`JSR gm14_orig; JSL gm14_stream_hook; RTS`), guarded on `$13BF == $2A`, `'SMW3'` magic, `ST_GEN_ACTIVE`, `$13D4 == 0`, `$0071 == 0`: forges `1` tile/frame (`2` tiles/frame if within `24` cols of `ST_GEN_COL`, keeping `D=$0000` NMI-safe), keeping `44` cols forged ahead of Mario.
   - At `$95 >= 12` (Screen 12) and `ST_GEN_COL >= 224`, a single-frame `MVN` shifts Map16 Screens `12..15 -> 0..3`, `ST_GRID` cols `192..255 -> 0..63`, Mario X / L1 Cam (`-12` screens), L2 Cam (`-6` screens), active sprites, and the Battle Mech cleanly with zero black frames and tops up the `400` timer.
   - `endless_gm0b_hook` checks `$0DBE == $FF`: if last life is lost, returns `A = 0` to let stock SMW **`GAME OVER` (`GM $16/$17`)** run; otherwise respawns seamlessly into Level `$0106`.
3. **Random 12-Screen Boss + Clean-Room `32×32` Armored Battle Mech Boss:**
   - At `mario_col >= 168`, spawns `(LFSR ^ WRAP_CNT) & 3` on a solid neural arena (`cols 174..191`, Power-Up `?`-block at `col 177`, boss at `col 184`): `0` = `32×32` 8-color Armored Battle Mech (18 3bpp→4bpp OBJ tiles `$E0..$E7`/`$F0..$F7`/`$FE`/`$FF` + dedicated Gunmetal/Titanium/Crimson/Amber OBJ Pal 6 uploaded inside NMI/IRQ-safe VBlank forced blank, 6 HP + persistent 6-segment Armor Bar, heavy mech stride bob, grounded thruster-boost dash, horizontal + diagonal Jump-Jet salvos with bottom-edge despawn, Phase-2 OVERDRIVE @ `HP <= 3`, 40-frame dual-ring 16-orb Reactor Meltdown in OAM slots `96..111` touched only while active), `1..3` = native 3-HP SMW Boss Chucks (`$91/$93/$98`, initialized via `JSL $07F7D2`).
4. **Python ↔ 65C816 ↔ Browser JS Bit-Parity:**
   - `src/patch_smw.py` and `web/smw_neural_core.js` MUST stay 0-diff bit-exact across `SMW3` 2-cave patching, double-patch rejection, and `192`-col neural rollout. Regenerate `web/smw_patch_payload.bin` and `web/smw_auto_ace_mesen.lua` whenever 65C816 code or weights change.

5. **Showcase & Boss-Duel Integrity (Enforced by `scripts/check_clean_room.py` + `record_smw_showcase.py`):**
   - **Zero Showcase Cheats:** `scripts/record_smw_showcase.py` MUST NEVER write non-zero values to `$1497` (which makes Mario blink invisible) and MUST NEVER teleport Mario (`$0094`/`$0096`) during live gameplay or boss fights.
   - **One Uncut `1×` Post-Glitch Take:** After the `PC = $00:4A15` glitch and live SNES PPU splash, the showcase video MUST run as one continuous, uninterrupted `1×` real-time take (zero mid-gameplay chapter cards, zero speed jumps, `0` `ffmpeg blackdetect` segments, `0` unintended deaths).
   - **Mandatory Closeup Visual Audit:** Every visual, boss, or showcase change MUST be audited on extracted closeup frames (not just thumbnails) before being considered verified.

---

## 4. Strict Clean-Room & Legal Hygiene

- **NEVER** commit ROM files (`.sfc`, `.smc`, `.swc`, `.fig`), binary patches (`.ips`, `.bps`, `.ups`, `.xdelta`), save states, emulator captures containing copyrighted graphics/video (`roms/*.mp4`, `roms/*.png`), or any copyrighted data.
- Every tracked source file MUST carry the `SPDX-License-Identifier: MIT` header and pass `scripts/check_clean_room.py` (`roms_tracked=0`).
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
