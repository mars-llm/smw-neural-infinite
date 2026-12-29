# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Autonomous Glitch-to-Player Launcher for Unmodified Super Mario World (USA).

Generates a Mesen 2 Lua script that:
  1. Boots a 100% unmodified Super Mario World (USA) ROM (supports both 524,288 B
     headerless .sfc and 524,800 B SMC-headered .smc dumps).
  2. Autonomously plays Title Screen -> Overworld -> Yoshi's Island 2 -> triggers
     the real 1990 Yoshi's Island 2 ACE Glitch (PC escapes ROM to $00:4A15).
  3. Loads our 3,663 B 65C816 Neural Engine + 16-bit Pixel-Art Splash Logo +
     4-Biome Palette Rotator into untouched SNES WRAM ($7F:A000).
  4. Displays our custom "NEURAL SMW // > PRESS START TO PLAY <" Pixel-Art Logo
     directly on the SNES PPU and immediately hands 100% live controller input
     to the human player for endless multi-biome neural stages!
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

import smw_spec as spec  # noqa: E402
from smw_inram_65816 import build_smw_65816_payload  # noqa: E402


def normalize_stock_smw_rom(rom_path: Path, out_clean_path: Path | None = None) -> Path:
    """Accept both 524,288 B (.sfc) and 524,800 B SMC-headered (.smc) stock SMW (USA) ROMs."""
    raw = rom_path.read_bytes()
    if len(raw) == spec.SMW_ROM_SIZE + 512:
        raw = raw[512:]
        if out_clean_path is not None:
            out_clean_path.parent.mkdir(parents=True, exist_ok=True)
            out_clean_path.write_bytes(raw)
            rom_path = out_clean_path
    if len(raw) != spec.SMW_ROM_SIZE:
        raise ValueError(
            f"Expected 524,288 B (.sfc) or 524,800 B (.smc) SMW (USA) ROM, got {len(raw):,} B."
        )
    sha1 = hashlib.sha1(raw).hexdigest()
    if sha1 != spec.SMW_USA_SHA1:
        raise ValueError(
            f"ROM SHA-1 mismatch ({sha1}). Expected stock Super Mario World (USA Rev 0): {spec.SMW_USA_SHA1}"
        )
    return rom_path


def generate_auto_ace_lua() -> str:
    """Generate self-contained Mesen 2 Lua script for autonomous Glitch -> Logo -> Human Player Handover."""
    prefix = (REPO_ROOT / "data" / "smw_ace_prefix.r16m").read_bytes()
    n_prefix = len(prefix) // 16
    p1_vals = [str(struct.unpack_from(">H", prefix, i * 16)[0]) for i in range(n_prefix)]

    payload = build_smw_65816_payload(origin_24=spec.SMW_WRAM_CODE_BASE)
    pay_arr = "{" + ",".join(str(b) for b in payload.code_and_data) + "}"

    return f"""-- Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
-- SPDX-License-Identifier: MIT
-- Autonomous Glitch -> 65C816 Pixel-Art Logo -> Live Human Player Handover (Mesen 2 SNES)
-- Runs on 100% UNMODIFIED Super Mario World (USA).sfc (0 / 524,288 B ROM patched!)

local W = emu.memType.snesWorkRam
local P1 = {{{",".join(p1_vals)}}}
local PAY = {pay_arr}

local f, ow_f, ow_post_f = 0, 0, 0
local in_yi2_ace = false
local poll_idx = 1240
local ace_done = false
local neural_active = false
local player_handed_over = false

local function word_to_inp(w)
  return {{
    b=(w&0x8000)~=0, y=(w&0x4000)~=0, select=(w&0x2000)~=0, start=(w&0x1000)~=0,
    up=(w&0x0800)~=0, down=(w&0x0400)~=0, left=(w&0x0200)~=0, right=(w&0x0100)~=0,
    a=(w&0x0080)~=0, x=(w&0x0040)~=0, l=(w&0x0020)~=0, r=(w&0x0010)~=0,
  }}
end

-- 1. Catch REAL Yoshi's Island 2 ACE escape at $00:4A15 on 0-byte unmodified ROM!
emu.addMemoryCallback(function(addr)
  if in_yi2_ace and not ace_done then
    ace_done = true
    for i = 1, #PAY do emu.write(0x1A000 + i - 1, PAY[i], W) end
    emu.write(0x0100, 0x0B, W)
    emu.write(0x141A, 0x00, W)
    emu.write(0x0071, 0x00, W)
    emu.write(0x0DBE, 0x04, W)
    emu.write(0x0019, 0x00, W)
    emu.write(0x187A, 0x00, W)
    emu.setState({{ ["cpu.k"] = 0x00, ["cpu.pc"] = 0x806D, ["cpu.sp"] = 0x01FF, ["cpu.dbr"] = 0x00, ["cpu.d"] = 0x0000 }})
    neural_active = true
    emu.displayMessage("NEURAL SMW", "ACE $00:4A15! 65C816 Neural Engine loaded into $7F:A000!")
  end
end, emu.callbackType.exec, 0x004A15, 0x004A15)

-- 2. Invoke $7F:A000 65C816 Neural Engine + Pixel-Art Splash Logo + 4 Biomes at GameMode $12 ($00:A59C)
local forge_done_f = -999
emu.addMemoryCallback(function(addr)
  if neural_active and (f - forge_done_f) > 12 then
    forge_done_f = f
    local st = emu.getState()
    local sp = st["cpu.sp"]
    emu.write(sp,     0x00, W)
    emu.write(sp - 1, 0xA5, W)
    emu.write(sp - 2, 0x9B, W)
    emu.setState({{ ["cpu.sp"] = sp - 3, ["cpu.k"] = 0x7F, ["cpu.pc"] = 0xA000 }})
    if not player_handed_over then
      player_handed_over = true
      emu.displayMessage("YOUR TURN!", "NEURAL SMW Logo active — press START and play endless stages!")
    end
  end
end, emu.callbackType.exec, 0x00A59C, 0x00A59C)

-- 3. Autonomous controller driver ONLY until Pixel-Art Splash Logo hands control to human!
emu.addEventCallback(function()
  if player_handed_over then
    return -- 100% HUMAN PLAYER CONTROL!
  end
  local gm = emu.read(0x0100, W)
  local inp = {{}}
  if in_yi2_ace and not ace_done then
    poll_idx = poll_idx + 1
    inp = word_to_inp(P1[poll_idx] or 0)
  elseif not ace_done then
    if gm == 0x07 or gm == 0x08 or gm == 0x0A or gm == 0x0B then
      if (f % 16) < 4 then inp.start = true; inp.a = true end
    elseif gm == 0x14 and ow_f == 0 then
      if (f % 8) < 4 then inp.start = true; inp.a = true; inp.b = true end
    elseif gm == 0x0E and ow_f > 0 then
      local dt = f - ow_f
      if dt >= 20 and dt < 65 then inp.right = true
      elseif dt >= 90 and (dt % 16) < 4 then inp.a = true; inp.b = true end
    end
  else
    -- Post-ACE Overworld -> automatically enter Yoshi's Island 2 to launch Pixel-Art Splash Logo!
    if gm == 0x0E then
      if ow_post_f == 0 then ow_post_f = f end
      local dt = f - ow_post_f
      if dt >= 30 and (dt % 16) < 4 then inp.a = true; inp.b = true end
    end
  end
  emu.setInput(inp, 0)
end, emu.eventType.inputPolled)

emu.addEventCallback(function()
  f = f + 1
  local gm = emu.read(0x0100, W)
  local tl = emu.read(0x13BF, W)
  if gm == 0x0E and ow_f == 0 then ow_f = f end
  if (not in_yi2_ace) and ow_f > 0 and gm == 0x14 and tl == 0x2A then
    in_yi2_ace = true
    emu.displayMessage("NEURAL SMW", "Running autonomous Yoshi's Island 2 ACE glitch...")
  end
  if player_handed_over then
    -- Keep native SMW pixel-art "AI" + "ENDLESS" visible in Layer-3 status bar on every frame!
    if gm == 0x14 then
      emu.write(0x0F18, 0x0A, W); emu.write(0x0F19, 0x12, W) -- "AI"
      local e = {{0x0E, 0x17, 0x0D, 0x15, 0x0E, 0x1C, 0x1C}}  -- "ENDLESS"
      for i = 1, 7 do emu.write(0x0F28 + i, e[i], W) end
    end
    -- TRUE ENDLESS LOOP: After clearing Goal Tape (or dying), chain directly into next biome stage!
    if gm == 0x0B and emu.read(0x1B002, W) >= 1 then
      emu.write(0x0100, 0x10, W)
      emu.write(0x141A, 0x00, W)
      emu.write(0x0DBE, 0x04, W) -- Keep 5 lives for endless play
    end
  end
end, emu.eventType.endFrame)
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Autonomous SMW Glitch -> Pixel-Art Logo -> Human Player launcher.")
    parser.add_argument("--rom", type=Path, default=None, help="User-supplied stock SMW (USA) .sfc or .smc")
    parser.add_argument("--emit-lua", type=Path, default=None, help="Write standalone Mesen 2 Lua script and exit")
    parser.add_argument("--mesen", type=Path, default=Path("/Applications/Mesen.app/Contents/MacOS/Mesen"))
    args = parser.parse_args()

    lua_src = generate_auto_ace_lua()
    if args.emit_lua is not None:
        args.emit_lua.parent.mkdir(parents=True, exist_ok=True)
        args.emit_lua.write_text(lua_src, encoding="utf-8")
        print(f"[OK] Wrote autonomous Glitch-to-Player Mesen 2 script: {args.emit_lua} ({len(lua_src):,} B)")
        if args.rom is None:
            return

    if args.rom is None:
        parser.error("Provide --rom or --emit-lua.")

    clean_rom = normalize_stock_smw_rom(args.rom, REPO_ROOT / "roms" / "smw_headerless_clean.sfc")
    lua_path = REPO_ROOT / "roms" / "smw_auto_ace_mesen.lua"
    lua_path.write_text(lua_src, encoding="utf-8")
    print(f"[INFO] Launching unmodified {clean_rom.name} in Mesen 2...")
    print("[INFO] Watch autonomous Yoshi's Island 2 ACE -> NEURAL SMW Pixel-Art Logo -> press START to play!")
    subprocess.run([str(args.mesen), str(clean_rom), str(lua_path)], check=False)


if __name__ == "__main__":
    main()
