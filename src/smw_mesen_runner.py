# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Mode 1: Unmodified-ROM In-WRAM 65C816 Neural Level Forge Verifier (Mesen 2 SNES).

Boots an UNMODIFIED Super Mario World (USA).sfc (0 / 524,288 B ROM patched) in
cycle-accurate Mesen 2, loads the 3,851 B phase-free per-tile 65C816 neural engine
into persistent WRAM ($7F:A000), triggers JSL $7F:A000 at GameMode $12 ($00:A59C,
right after LoadLevel fills $7E:C800/$7F:C800 and before PrepareLevel draws VRAM),
and verifies:
  - 100.000% exact-seed bit parity across all 1,344 forged Map16 tiles
    (2,688 B low+high across Screens 1..7) + final 16-bit Galois LFSR
  - Real 65C816 master cycle count & wall-clock time @ 21.48 MHz (~1.31 s on Stage 2+)
  - Multi-stage uniqueness (Stage 1 != Stage 2)

Note: This Stage-4 verifier injects directly at GM $12 for deterministic parity testing;
controller-only ACE up to PC=$00:4A15 is exercised in src/smw_auto_ace_play.py and
scripts/record_smw_showcase.py.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

try:
    from . import smw_spec as spec
    from .smw_inram_65816 import (
        ST_LAST_SEED_HI,
        ST_LAST_SEED_LO,
        ST_LFSR_HI,
        ST_LFSR_LO,
        ST_STAGE_CNT,
        build_smw_65816_payload,
        simulate_smw_stage_python,
    )
except ImportError:
    import smw_spec as spec
    from smw_inram_65816 import (
        ST_LAST_SEED_HI,
        ST_LAST_SEED_LO,
        ST_LFSR_HI,
        ST_LFSR_LO,
        ST_STAGE_CNT,
        build_smw_65816_payload,
        simulate_smw_stage_python,
    )


def verify_smw_usa_rom(rom_path: Path) -> None:
    raw = rom_path.read_bytes()
    if len(raw) != spec.SMW_ROM_SIZE:
        raise SystemExit(f"Expected {spec.SMW_ROM_SIZE:,} B headerless SMW (USA) ROM, got {len(raw):,} B")
    sha1 = hashlib.sha1(raw).hexdigest()
    if sha1 != spec.SMW_USA_SHA1:
        raise SystemExit(f"ROM SHA-1 mismatch: got {sha1}, expected {spec.SMW_USA_SHA1}")


def extract_forged_region_from_wram_hex(lo_hex: str, hi_hex: str) -> tuple[bytes, bytes]:
    return bytes.fromhex(lo_hex), bytes.fromhex(hi_hex)


def generate_mesen_smw_lua(payload_bytes: bytes, origin_24: int, max_frames: int = 5400) -> str:
    wram_off = origin_24 - 0x7E0000
    byte_list = ",".join(str(b) for b in payload_bytes)
    return f"""-- Auto-generated Mesen 2 Unmodified-ROM 65C816 In-WRAM Neural Verifier
local W = emu.memType.snesWorkRam
local PAYLOAD = {{{byte_list}}}
local WRAM_OFF = 0x{wram_off:05X}
local ORIGIN_K = 0x{(origin_24 >> 16) & 0xFF:02X}
local ORIGIN_PC = 0x{origin_24 & 0xFFFF:04X}
local MAX_FRAMES = {max_frames}

local f = 0
local ow_f = 0
local loaded_wram = false
local in_forge = false
local forge_start_cyc = 0
local last_forge_cyc = 0
local stages = 0
local last_stage_f = 0
local armed_for_gm12 = true

local function dump_forged_map16()
  local lo_t = {{}}
  local hi_t = {{}}
  for scr = {spec.SMW_FORGE_FIRST_SCREEN}, {spec.SMW_FORGE_FIRST_SCREEN + spec.SMW_FORGE_NUM_SCREENS - 1} do
    for r = {spec.SMW_FORGE_ROW_MIN}, {spec.SMW_FORGE_ROW_MAX + 2} do
      for c = 0, {spec.SMW_SCREEN_COLS - 1} do
        local off = scr * 0x1B0 + r * 16 + c
        lo_t[#lo_t + 1] = string.format("%02X", emu.read(0xC800 + off, W))
        hi_t[#hi_t + 1] = string.format("%02X", emu.read(0x1C800 + off, W))
      end
    end
  end
  return table.concat(lo_t, ""), table.concat(hi_t, "")
end

local function check_stray_tiles()
  local stray = 0
  for scr = 1, 9 do
    for r = 0, 14 do
      for c = 0, 15 do
        local off = scr * 0x1B0 + r * 16 + c
        local t = emu.read(0x1C800 + off, W) * 256 + emu.read(0xC800 + off, W)
        if t ~= 0x0025 then stray = stray + 1 end
      end
    end
  end
  return stray
end

local function trigger_yi2_reload()
  local scr = emu.read(0x0095, W) & 0x1F
  emu.write(0x1F11, 0x01, W)
  emu.write(0x19B8 + scr, 0x06, W)
  emu.write(0x19D8 + scr, 0x00, W)
  emu.write(0x141A, 0x01, W)
  emu.write(0x1B93, 0x00, W)
  emu.write(0x0109, 0x00, W)
  emu.write(0x1425, 0x00, W)
  emu.write(0x13BF, 0x2A, W)
  emu.write(0x13CE, 0x00, W)
  emu.write(0x1493, 0x00, W)
  emu.write(0x0DD5, 0x00, W)
  emu.write(0x0071, 0x00, W)
  emu.write(0x0DBE, 0x04, W)
  emu.write(0x0100, 0x10, W)
end

emu.addEventCallback(function()
  local gm = emu.read(0x0100, W)
  local inp = {{}}
  if gm == 0x07 or gm == 0x08 or gm == 0x0A or gm == 0x0B then
    if (f % 16) < 4 then inp.start = true; inp.a = true end
  elseif gm == 0x14 and ow_f == 0 then
    if (f % 12) < 4 then inp.start = true; inp.a = true end
  elseif gm == 0x0E and ow_f > 0 then
    local dt = f - ow_f
    if dt >= 20 and dt < 65 then inp.right = true
    elseif dt >= 90 and (dt % 16) < 4 then inp.a = true; inp.b = true end
  elseif gm == 0x14 and stages >= 1 then
    inp.right = true
    inp.y = true
    if (f % 48) < 14 then inp.b = true end
  end
  emu.setInput(inp, 0)
end, emu.eventType.inputPolled)

-- Hook GameMode $12 entry ($00:A59C) on UNMODIFIED ROM via JSL into WRAM $7F:A000!
emu.addMemoryCallback(function()
  local nscr = emu.read(0x005D, W)
  if armed_for_gm12 and not in_forge and ow_f > 0 and nscr >= 10 then
    if not loaded_wram then
      loaded_wram = true
      for i = 1, #PAYLOAD do
        emu.write(WRAM_OFF + (i - 1), PAYLOAD[i], W)
      end
      print(string.format("SMW_WRAM_LOAD f=%d addr=$%02X:%04X bytes=%d", f, ORIGIN_K, ORIGIN_PC, #PAYLOAD))
    end
    armed_for_gm12 = false
    in_forge = true
    local st = emu.getState()
    forge_start_cyc = st["cpu.cycleCount"] or 0
    local sp = st["cpu.sp"]
    emu.write(sp, 0x00, W); sp = sp - 1
    emu.write(sp, 0xA5, W); sp = sp - 1
    emu.write(sp, 0x9B, W); sp = sp - 1
    st["cpu.sp"] = sp
    st["cpu.k"] = ORIGIN_K
    st["cpu.pc"] = ORIGIN_PC
    emu.setState(st)
  elseif in_forge then
    in_forge = false
    local st = emu.getState()
    last_forge_cyc = (st["cpu.cycleCount"] or 0) - forge_start_cyc
    stages = stages + 1
    last_stage_f = f
    local seed_lo = emu.read(0x10000 + 0x{ST_LAST_SEED_LO:04X}, W)
    local seed_hi = emu.read(0x10000 + 0x{ST_LAST_SEED_HI:04X}, W)
    local lfsr_lo = emu.read(0x10000 + 0x{ST_LFSR_LO:04X}, W)
    local lfsr_hi = emu.read(0x10000 + 0x{ST_LFSR_HI:04X}, W)
    local stg_cnt = emu.read(0x10000 + 0x{ST_STAGE_CNT:04X}, W)
    local mus = emu.read(0x1DFB, W)
    local fg_pal = emu.read(0x192F, W)
    local stray = check_stray_tiles()
    local lo_hex, hi_hex = dump_forged_map16()
    print(string.format(
      "SMW_FORGE stage=%d f=%d cycles=%d seed=$%02X%02X lfsr_end=$%02X%02X cnt=%d mus=$%02X fg=$%02X stray=%d lo=%s hi=%s",
      stages, f, last_forge_cyc, seed_hi, seed_lo, lfsr_hi, lfsr_lo, stg_cnt, mus, fg_pal, stray, lo_hex, hi_hex
    ))
  end
end, emu.callbackType.exec, 0x00A59C)

emu.addEventCallback(function()
  f = f + 1
  local gm = emu.read(0x0100, W)
  if gm == 0x0E and ow_f == 0 then
    ow_f = f
  end
  if gm == 0x11 then
    armed_for_gm12 = true
  end

  -- Check mosaic register $0DB0 == 0 & brightness $0DAE == $0F in live GM $14 (regression guard for C1!)
  if stages >= 1 and last_stage_f > 0 and (f - last_stage_f) == 100 and gm == 0x14 then
    print(string.format("SMW_MOSAIC stage=%d db0=$%02X dae=$%02X", stages, emu.read(0x0DB0, W), emu.read(0x0DAE, W)))
  end

  -- Chain through Stages 1 -> 2 -> 3 -> 4 (Boss Arena!) to verify ALL 4 biomes & Boss parity!
  if stages >= 1 and stages < 4 and last_stage_f > 0 and (f - last_stage_f) == 120 and gm == 0x14 then
    trigger_yi2_reload()
  end

  if stages >= 4 and last_stage_f > 0 and (f - last_stage_f) >= 120 then
    print(string.format("SMW_SUMMARY status=PASS stages=%d last_cycles=%d frames=%d", stages, last_forge_cyc, f))
    emu.stop(0)
  end

  if f >= MAX_FRAMES then
    print(string.format("SMW_SUMMARY status=FAIL stages=%d frames=%d gm=$%02X", stages, f, gm))
    emu.stop(1)
  end
end, emu.eventType.endFrame)
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify 65C816 In-WRAM SMW neural forge in Mesen 2.")
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--mesen", type=Path, default=Path("/Applications/Mesen.app/Contents/MacOS/Mesen"))
    args = parser.parse_args()

    verify_smw_usa_rom(args.rom)
    payload = build_smw_65816_payload(origin_24=spec.SMW_WRAM_CODE_BASE)
    lua_src = generate_mesen_smw_lua(payload.code_and_data, payload.origin_24)

    with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False) as tf:
        tf.write(lua_src)
        lua_path = Path(tf.name)

    try:
        proc = subprocess.run(
            [str(args.mesen), "--testRunner", str(lua_path), str(args.rom)],
            capture_output=True,
            text=True,
            check=False,
        )
        forged_stages: list[tuple[bytes, bytes]] = []
        mosaic_checked = 0
        for ln in proc.stdout.splitlines():
            if ln.startswith("SMW_MOSAIC "):
                parts = dict(tok.split("=", 1) for tok in ln.split()[1:] if "=" in tok)
                db0 = int(parts["db0"].lstrip("$"), 16)
                dae = int(parts["dae"].lstrip("$"), 16)
                if db0 != 0x00 or dae != 0x0F:
                    raise SystemExit(
                        f"MOSAIC/FADE FAIL stage {parts['stage']}: $0DB0=0x{db0:02X} (exp 0x00), $0DAE=0x{dae:02X} (exp 0x0F)!"
                    )
                mosaic_checked += 1
            elif ln.startswith("SMW_FORGE "):
                parts = dict(tok.split("=", 1) for tok in ln.split()[1:] if "=" in tok)
                cnt = int(parts["cnt"])
                seed_u16 = int(parts["seed"].lstrip("$"), 16)
                lfsr_end = int(parts["lfsr_end"].lstrip("$"), 16)
                cycles = int(parts["cycles"])
                mus = int(parts["mus"].lstrip("$"), 16)
                fg_pal = int(parts["fg"].lstrip("$"), 16)
                stray = int(parts["stray"])
                lo_bytes, hi_bytes = extract_forged_region_from_wram_hex(parts["lo"], parts["hi"])

                exp_lo, exp_hi, grid, edits, exp_lfsr = simulate_smw_stage_python(seed_u16, payload, stage_cnt=cnt)
                if lo_bytes != exp_lo or hi_bytes != exp_hi or lfsr_end != exp_lfsr:
                    first_diff = next((i for i in range(len(lo_bytes)) if lo_bytes[i] != exp_lo[i] or hi_bytes[i] != exp_hi[i]), -1)
                    raise SystemExit(
                        f"EXACT-SEED PARITY FAIL stage {cnt}: "
                        f"seed=0x{seed_u16:04X} lfsr_end=0x{lfsr_end:04X} (exp 0x{exp_lfsr:04X}) "
                        f"first_diff={first_diff}"
                    )
                if stray != 0:
                    raise SystemExit(f"STRAY TILES FAIL stage {cnt}: found {stray} non-sky tiles in rows 0..14!")
                if fg_pal != 0:
                    raise SystemExit(f"FG PALETTE FAIL stage {cnt}: $192F=0x{fg_pal:02X} != 0x00!")
                if (cnt & 3) == 0 and mus != spec.SMW_MUSIC_BOSS:
                    raise SystemExit(f"BOSS MUSIC FAIL stage {cnt}: mus=0x{mus:02X} != 0x{spec.SMW_MUSIC_BOSS:02X}!")
                forged_stages.append((lo_bytes, hi_bytes))
                ms = cycles / 21_477.272  # SNES NTSC master clock = 21.477272 MHz
                n_pits = int((grid[9, :] == spec.CLS_SKY).sum())
                n_pipes = int((grid == spec.CLS_PIPE_L).sum())
                n_pwr = int((grid == spec.CLS_Q_PWR).sum())
                tag = " [BOSS ARENA]" if (cnt & 3) == 0 else ""
                print(
                    f"  -> SMW Stage {cnt}{tag} PER-TILE EXACT-SEED PARITY PASS "
                    f"({len(lo_bytes):,}/{len(lo_bytes):,} Map16 tiles = {len(lo_bytes)*2:,} B, seed=0x{seed_u16:04X}, "
                    f"lfsr_end=0x{lfsr_end:04X}, {cycles:,} cyc = {ms:.2f} ms, mus=$%02X, stray=0, "
                    f"edits={edits}/1120, pipes={n_pipes}, powerups={n_pwr}, pits={n_pits})" % mus
                )
            elif ln.startswith(("SMW_WRAM_LOAD", "SMW_SUMMARY")):
                print(ln)

        if proc.stderr.strip():
            print(proc.stderr)
        if len(forged_stages) < 4:
            raise SystemExit(f"Expected >= 4 forged stages (incl. Boss Stage 4), got {len(forged_stages)}")
        if len(set(forged_stages)) < 4:
            raise SystemExit("Expected all 4 stages to be unique!")
        if mosaic_checked < 4:
            raise SystemExit(f"Expected 4 GM$14 mosaic checks ($0DB0==0), got {mosaic_checked}!")
        print(f"UNIQUENESS, MOSAIC ($0DB0=0 x4) & BOSS ARENA PASS: {len(forged_stages)} distinct stages verified (Stages 1..3 + Boss Stage 4, 0 stray tiles, FG=$00)!")
        if proc.returncode != 0:
            raise SystemExit(proc.returncode)
    finally:
        lua_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
