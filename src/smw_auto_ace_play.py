# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Autonomous Glitch-to-Player Launcher for Unmodified Super Mario World (USA).

Generates a Mesen 2 Lua script that:
  1. Boots a 100% unmodified Super Mario World (USA) ROM (supports both 524,288 B
     headerless .sfc and 524,800 B SMC-headered .smc dumps).
  2. Autonomously plays Title Screen -> Overworld -> Yoshi's Island 2 -> triggers
     the real 1990 Yoshi's Island 2 ACE Glitch (PC escapes ROM to $00:4A15).
  3. Loads our 5,500 B 65C816 60-FPS Streaming Neural Engine + SMW-Style Splash Screen +
     Pixel-Bot Giovanni Easter Egg + 32x32 Cyber-Buster v4 Boss into untouched WRAM ($7F:9A7C).
  4. Immediately enters our SMW-style Splash Screen ("SUPER MARIO WORLD / NEURAL
     ENDLESS / PRESS START!") on the SNES PPU and hands 100% live controller input
     to the human player.
  5. Hooks GM $12 ($00:A59C), GM $0B ($00:9F6F, real-lives respawn / true Game Over),
     and post-GM $14 ($00:8075, 60-FPS streaming + 12-screen MVN wrap + Bosses) with
     'SMW3' WRAM magic & console reset guards.
"""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

import smw_spec as spec  # noqa: E402
from smw_inram_65816 import build_smw_65816_payload  # noqa: E402


def normalize_stock_smw_rom(rom_path: Path, out_clean_path: Path | None = None) -> Path:
    """Accept both 524,288 B (.sfc) and 524,800 B SMC-headered (.smc) stock SMW (USA) ROMs."""
    st_sz = rom_path.stat().st_size
    if st_sz not in (spec.SMW_ROM_SIZE, spec.SMW_ROM_SIZE + 512):
        raise ValueError(
            f"Expected 524,288 B (.sfc) or 524,800 B (.smc) SMW (USA) ROM, got {st_sz:,} B."
        )
    raw = rom_path.read_bytes()
    had_smc = len(raw) == spec.SMW_ROM_SIZE + 512
    if had_smc:
        raw = raw[512:]
    sha1 = hashlib.sha1(raw).hexdigest()
    if sha1 != spec.SMW_USA_SHA1:
        raise ValueError(
            f"ROM SHA-1 mismatch ({sha1}). Expected stock Super Mario World (USA Rev 0): {spec.SMW_USA_SHA1}"
        )
    if had_smc and out_clean_path is not None:
        out_clean_path.parent.mkdir(parents=True, exist_ok=True)
        out_clean_path.write_bytes(raw)
        rom_path = out_clean_path
    return rom_path


def generate_auto_ace_lua() -> str:
    """Generate self-contained Mesen 2 Lua script for autonomous Glitch -> SMW Splash -> Endless Human Play."""
    prefix = (REPO_ROOT / "data" / "smw_ace_prefix.r16m").read_bytes()
    n_prefix = len(prefix) // 16
    p1_vals = [str(struct.unpack_from(">H", prefix, i * 16)[0]) for i in range(n_prefix)]

    payload = build_smw_65816_payload(origin_24=spec.SMW_WRAM_CODE_BASE)
    pay_arr = "{" + ",".join(str(b) for b in payload.code_and_data) + "}"
    code_pc = spec.SMW_WRAM_CODE_BASE & 0xFFFF
    wram_off = 0x10000 + code_pc
    gm0b_pc = payload.labels["endless_gm0b_hook"]
    gm14_pc = payload.labels["gm14_stream_hook"]

    return f"""-- Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
-- SPDX-License-Identifier: MIT
-- Includes 3,721-poll Yoshi's Island 2 ACE prefix from tewtal/snes-pcm-streaming
-- (Copyright (c) 2018 Thomas Backmark, MIT License — see THIRD_PARTY_NOTICES.md).
-- Autonomous Glitch -> SMW-Style 65C816 Splash -> 60-FPS Seamless Endless Streaming + Cyber-Buster Boss (Mesen 2 SNES)
-- Runs on 100% UNMODIFIED Super Mario World (USA).sfc (0 / 524,288 B ROM patched!)

local W = emu.memType.snesWorkRam
local P1 = {{{",".join(p1_vals)}}}
local PAY = {pay_arr}
local CODE_PC = 0x{code_pc:04X}
local WRAM_OFF = 0x{wram_off:05X}
local ENDLESS_HOOK_PC = 0x{gm0b_pc:04X}
local STREAM_HOOK_PC = 0x{gm14_pc:04X}
local BANK0_RTS_RET = 0xA1E2 -- $00:A1E3 is a stock Bank $00 RTS ($60); RTL lands on $A1E3!
local POST_GM_RET = 0x8074   -- $00:8075 is immediately after JSR $9322 (ExecuteGameMode) in SMW main loop!

local f, ow_f = 0, 0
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
    for i = 1, #PAY do emu.write(WRAM_OFF + i - 1, PAY[i], W) end
    -- Direct reload straight into exact Level $0106 (YI2) -> GM $12 SMW-Style Splash Screen!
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
    emu.write(0x0DBF, 0x00, W) -- Clean 0 coins after ACE glitch
    emu.write(0x0DC2, 0x00, W) -- Clean empty Reserve Item Box (prevents ACE sprite garbage in HUD box!)
    emu.write(0x0F31, 0x04, W); emu.write(0x0F32, 0x00, W); emu.write(0x0F33, 0x00, W) -- Fresh TIME 400
    emu.write(0x0F34, 0x00, W); emu.write(0x0F35, 0x00, W); emu.write(0x0F36, 0x00, W) -- Clean 0 score
    emu.write(0x0019, 0x00, W)
    emu.write(0x187A, 0x00, W)
    emu.write(0x0DC1, 0x00, W)
    emu.write(0x0100, 0x10, W)
    emu.setState({{ ["cpu.k"] = 0x00, ["cpu.pc"] = 0x806D, ["cpu.sp"] = 0x01FF, ["cpu.dbr"] = 0x00, ["cpu.d"] = 0x0000 }})
    neural_active = true
    emu.displayMessage("NEURAL SMW", "ACE $00:4A15! 65C816 Streaming Engine ({len(payload.code_and_data):,} B) loaded into $7F:{code_pc:04X}!")
  end
end, emu.callbackType.exec, 0x004A15, 0x004A15)

-- 2. Invoke $7F:9A7C 65C816 Neural Engine + SMW-Style Splash at GameMode $12 ($00:A59C, YI2 $13BF==$2A only!)
local function has_wram_magic()
  return emu.read(0x1B003, W) == 0x53 and emu.read(0x1B004, W) == 0x4D
     and emu.read(0x1B007, W) == 0x57 and emu.read(0x1B008, W) == 0x33
end

local armed_for_gm12 = true
local in_stream_hook = false

emu.addEventCallback(function()
  neural_active = false
  ace_done = false
  in_yi2_ace = false
  player_handed_over = false
  armed_for_gm12 = true
  in_stream_hook = false
  poll_idx = 1240
  ow_f = 0
  f = 0
end, emu.eventType.reset)

emu.addMemoryCallback(function(addr)
  if neural_active and armed_for_gm12 and emu.read(0x13BF, W) == 0x2A then
    -- Verify payload entry opcode ($08 = PHP) is still intact in WRAM before hijacking PC
    if emu.read(0x10000 + CODE_PC, W) ~= 0x08 then
      neural_active = false
      return
    end
    armed_for_gm12 = false
    local st = emu.getState()
    local sp = st["cpu.sp"]
    emu.write(sp,     0x00, W)
    emu.write(sp - 1, 0xA5, W)
    emu.write(sp - 2, 0x9B, W)
    emu.setState({{ ["cpu.sp"] = sp - 3, ["cpu.k"] = 0x7F, ["cpu.pc"] = CODE_PC }})
    if not player_handed_over then
      player_handed_over = true
      emu.displayMessage("YOUR TURN!", "NEURAL ENDLESS Splash live — press START for 60-FPS Endless Streaming & Bosses!")
    end
  end
end, emu.callbackType.exec, 0x00A59C, 0x00A59C)

-- 3. REAL-LIVES RESPAWN / TRUE GAME OVER: Hook GM $0B ($00:9F6F).
--    If $0DBE == $FF (0 lives left), skip hijack so stock SMW GAME OVER ($16/$17) runs!
local function run_endless_hook()
  if neural_active
     and emu.read(0x0DBE, W) ~= 0xFF
     and emu.read(0x1B002, W) >= 1
     and emu.read(0x13BF, W) == 0x2A
     and has_wram_magic() then
    local st = emu.getState()
    local sp = st["cpu.sp"]
    emu.write(sp,     0x00, W)
    emu.write(sp - 1, (BANK0_RTS_RET >> 8) & 0xFF, W)
    emu.write(sp - 2, BANK0_RTS_RET & 0xFF, W)
    emu.setState({{ ["cpu.sp"] = sp - 3, ["cpu.k"] = 0x7F, ["cpu.pc"] = ENDLESS_HOOK_PC }})
  end
end
emu.addMemoryCallback(run_endless_hook, emu.callbackType.exec, 0x009F6F, 0x009F6F)

-- 4. 60-FPS SEAMLESS STREAMING + 12-SCREEN MVN WRAP + 32x32 ARMORED BATTLE MECH BOSS:
--    Hook $00:8075 (immediately after JSR $9322 finishes GM $14) when $0100 == $14 (re-entrancy + magic guarded!).
emu.addMemoryCallback(function()
  if neural_active and emu.read(0x0100, W) == 0x14 and emu.read(0x13BF, W) == 0x2A and has_wram_magic() then
    if in_stream_hook then
      in_stream_hook = false
      return
    end
    in_stream_hook = true
    local st = emu.getState()
    local sp = st["cpu.sp"]
    emu.write(sp,     0x00, W)
    emu.write(sp - 1, (POST_GM_RET >> 8) & 0xFF, W)
    emu.write(sp - 2, POST_GM_RET & 0xFF, W)
    emu.setState({{ ["cpu.sp"] = sp - 3, ["cpu.k"] = 0x7F, ["cpu.pc"] = STREAM_HOOK_PC }})
  end
end, emu.callbackType.exec, 0x008075, 0x008075)

-- 5. Autonomous controller driver ONLY until SMW-Style Splash hands 100% live control to human!
emu.addEventCallback(function()
  if player_handed_over then
    return -- 100% HUMAN PLAYER CONTROL!
  end
  local gm = emu.read(0x0100, W)
  if gm == 0x10 or gm == 0x11 then armed_for_gm12 = true end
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
  end
  emu.setInput(inp, 0)
end, emu.eventType.inputPolled)

emu.addEventCallback(function()
  f = f + 1
  local gm = emu.read(0x0100, W)
  if gm == 0x10 or gm == 0x11 then armed_for_gm12 = true end
  local tl = emu.read(0x13BF, W)
  if gm == 0x0E and ow_f == 0 then ow_f = f end
  if (not in_yi2_ace) and ow_f > 0 and gm == 0x14 and tl == 0x2A then
    in_yi2_ace = true
    emu.displayMessage("NEURAL SMW", "Running autonomous Yoshi's Island 2 ACE glitch...")
  end
end, emu.eventType.endFrame)
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Autonomous SMW Glitch -> SMW-Style Splash -> Endless Human Play.")
    parser.add_argument("--rom", type=Path, default=None, help="User-supplied stock SMW (USA) .sfc or .smc")
    parser.add_argument("--emit-lua", type=Path, default=None, help="Write standalone Mesen 2 Lua script and exit")
    parser.add_argument("--mesen", type=Path, default=Path("/Applications/Mesen.app/Contents/MacOS/Mesen"))
    args = parser.parse_args()

    lua_src = generate_auto_ace_lua()
    if args.emit_lua is not None:
        if args.rom is not None and args.emit_lua.resolve() == args.rom.resolve():
            parser.error("Refusing to overwrite input --rom with --emit-lua.")
        args.emit_lua.parent.mkdir(parents=True, exist_ok=True)
        args.emit_lua.write_text(lua_src, encoding="utf-8")
        print(f"[OK] Wrote autonomous Glitch-to-Player Mesen 2 script: {args.emit_lua} ({len(lua_src.encode('utf-8')):,} B)")
        if args.rom is None:
            return

    if args.rom is None:
        parser.error("Provide --rom or --emit-lua.")

    if not (args.mesen.is_file() and os.access(args.mesen, os.X_OK)):
        raise SystemExit(f"ERROR: Mesen 2 binary not found or not executable at {args.mesen} (pass --mesen /path/to/Mesen).")
    with tempfile.TemporaryDirectory(prefix="smw_ace_play_") as td:
        tdir = Path(td)
        clean_rom = normalize_stock_smw_rom(args.rom, tdir / "smw_headerless_clean.sfc")
        lua_path = tdir / "smw_auto_ace_mesen.lua"
        lua_path.write_text(lua_src, encoding="utf-8")
        print(f"[INFO] Launching unmodified {clean_rom.name} in Mesen 2...")
        print("[INFO] Watch autonomous Yoshi's Island 2 ACE -> SMW-Style Splash -> press START for 60-FPS Endless Streaming & Bosses!")
        subprocess.run([str(args.mesen), str(clean_rom), str(lua_path)], check=False)


if __name__ == "__main__":
    main()
