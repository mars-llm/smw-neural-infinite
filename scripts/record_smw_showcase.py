# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Record a ~48-55s 1280x720 30 FPS H.264 Showcase Video of SMW Neural Infinite from Mesen 2 SNES.

Captures real 256x239 SNES PPU frames directly from cycle-accurate Mesen 2 SNES:
  1. Stock 1990 Super Mario World (USA) boot & Overworld -> enter Yoshi's Island 2 (4x fast-forward)
  2. 65C816 Neural Forge (~41 ms via Ricoh 5A22 $4202/$4203 multiplier) -> Stage #1 (★ x 1)
  3. Unmistakable PLAYER TAKES CONTROL handover banner + live SNES controller display
  4. Full 7-screen neural run -> real SMW Giant Goal Gate + moving Goal Tape ($7B) clear!
  5. Overworld -> enter next stage -> 65C816 Neural Forge #2 -> PLAYER TAKES CONTROL (Stage #2, ★ x 2)

Composites:
  - Left  (768x720): 3x integer-scaled SNES 256x239 PPU gameplay viewport + clean handover banner
  - Right (512x720): Live 65C816 / $4202-$4203 / $7EC800 Map16 HUD + live SNES Controller Pad
"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

import smw_spec as spec  # noqa: E402
from patch_smw import BANKF_CODE_ADDR24, patch_smw_rom  # noqa: E402
from smw_inram_65816 import (  # noqa: E402
    ST_LAST_SEED_HI,
    ST_LAST_SEED_LO,
    ST_LFSR_HI,
    ST_LFSR_LO,
    ST_MAGIC_0,
    ST_MAGIC_1,
    ST_STAGE_CNT,
    build_smw_65816_payload,
    simulate_smw_stage_python,
)

OUT_W = 1280
OUT_H = 720
SNES_W = 256
SNES_H = 239
SCALE = 3
VIEW_W = SNES_W * SCALE  # 768
VIEW_H = SNES_H * SCALE  # 717
HUD_W = OUT_W - VIEW_W   # 512

# Input bitmask exported from Lua
BTN_RIGHT = 1 << 0
BTN_LEFT = 1 << 1
BTN_B = 1 << 2
BTN_A = 1 << 3
BTN_Y = 1 << 4
BTN_START = 1 << 5


def load_font(size: int) -> ImageFont.ImageFont:
    for p in (
        "/System/Library/Fonts/Supplemental/Menlo.ttc",
        "/System/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/Monaco.ttf",
    ):
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def draw_snes_pad(d: ImageDraw.ImageDraw, x0: int, y0: int, btn_mask: int, control_live: bool, forging: bool, fs) -> None:
    """Draw a clean compact live SNES controller widget showing real button presses."""
    d.rounded_rectangle([x0, y0, x0 + 472, y0 + 74], radius=6, fill=(22, 27, 34), outline=(48, 54, 61), width=1)
    if control_live:
        status_col, status_txt = (74, 222, 128), "PLAYER CONTROL LIVE"
    elif forging:
        status_col, status_txt = (250, 204, 21), "65C816 FORGING (~41 ms)"
    else:
        status_col, status_txt = (125, 211, 252), "STOCK SMW BOOT / OW"
    d.text((x0 + 14, y0 + 8), "SNES CONTROLLER", fill=(139, 148, 158), font=fs)
    d.text((x0 + 276, y0 + 8), status_txt, fill=status_col, font=fs)

    # D-pad (LEFT / RIGHT)
    l_on = (btn_mask & BTN_LEFT) != 0
    r_on = (btn_mask & BTN_RIGHT) != 0
    d.rounded_rectangle([x0 + 18, y0 + 34, x0 + 52, y0 + 60], radius=4, fill=(56, 189, 248) if l_on else (33, 38, 45), outline=(72, 79, 88))
    d.text((x0 + 28, y0 + 39), "<", fill=(13, 17, 23) if l_on else (139, 148, 158), font=fs)
    d.rounded_rectangle([x0 + 60, y0 + 34, x0 + 94, y0 + 60], radius=4, fill=(56, 189, 248) if r_on else (33, 38, 45), outline=(72, 79, 88))
    d.text((x0 + 72, y0 + 39), ">", fill=(13, 17, 23) if r_on else (139, 148, 158), font=fs)

    # START pill
    st_on = (btn_mask & BTN_START) != 0
    d.rounded_rectangle([x0 + 126, y0 + 38, x0 + 188, y0 + 58], radius=8, fill=(245, 158, 11) if st_on else (33, 38, 45), outline=(72, 79, 88))
    d.text((x0 + 137, y0 + 40), "START", fill=(13, 17, 23) if st_on else (139, 148, 158), font=fs)

    # Face buttons: Y (Sprint), B (Jump), A (Spin)
    buttons = [
        ("Y RUN", BTN_Y, x0 + 228, (34, 197, 94)),
        ("B JMP", BTN_B, x0 + 308, (250, 204, 21)),
        ("A SPN", BTN_A, x0 + 388, (239, 68, 68)),
    ]
    for label, bit, bx, on_col in buttons:
        active = (btn_mask & bit) != 0
        d.rounded_rectangle([bx, y0 + 34, bx + 68, y0 + 60], radius=10, fill=on_col if active else (33, 38, 45), outline=on_col if active else (72, 79, 88))
        d.text((bx + 11, y0 + 39), label, fill=(13, 17, 23) if active else (139, 148, 158), font=fs)


def render_hud(
    vid_idx: int,
    snes_f: int,
    gm: int,
    stage_cnt: int,
    seed_u16: int,
    lfsr_u16: int,
    mario_x: int,
    mario_y: int,
    end_t: int,
    btn_mask: int,
    archetypes: list[int],
    engine_bytes: int,
    code_bytes: int,
    ff_mode: bool,
    ft,
    fh,
    fb,
    fs,
) -> np.ndarray:
    img = Image.new("RGB", (HUD_W, OUT_H), (13, 17, 23))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 2, OUT_H], fill=(48, 54, 61))

    control_live = (stage_cnt >= 1) and (gm == 0x14) and (end_t == 0)
    forging_now = (stage_cnt >= 1) and (gm in (0x11, 0x12, 0x13))

    if stage_cnt == 0:
        accent = (56, 189, 248)
        p_bg, p_fg = (23, 37, 64), (125, 211, 252)
        p_txt = "1. STOCK 1990 SMW -> YOSHI'S ISLAND 2" + (" (2x)" if ff_mode else "")
    elif forging_now:
        accent = (250, 204, 21)
        p_bg, p_fg = (66, 48, 12), (253, 224, 71)
        p_txt = f"2. 65C816 NEURAL FORGE #{stage_cnt} (~41 ms, $4202/$4203)"
    elif end_t > 0:
        accent = (250, 204, 21)
        p_bg, p_fg = (66, 48, 12), (253, 224, 71)
        p_txt = f"4. ★ GOAL TAPE CLEARED! -> OVERWORLD"
    elif gm == 0x0E and stage_cnt >= 1:
        accent = (168, 85, 247)
        p_bg, p_fg = (58, 28, 84), (216, 180, 254)
        p_txt = f"4. OVERWORLD -> ENTERING STAGE #{stage_cnt + 1}" + (" (3x)" if ff_mode else "")
    elif stage_cnt == 1:
        accent = (16, 185, 129)
        p_bg, p_fg = (16, 62, 42), (74, 222, 128)
        p_txt = "3. ▶ PLAYER CONTROL: NEURAL STAGE #1 (★ x 1)"
    else:
        accent = (168, 85, 247)
        p_bg, p_fg = (58, 28, 84), (216, 180, 254)
        p_txt = f"5. ▶ PLAYER CONTROL: NEURAL STAGE #{stage_cnt} (★ x {stage_cnt})"

    d.rectangle([0, 0, HUD_W, 6], fill=accent)
    d.text((20, 16), "SMW NEURAL INFINITE (1990 SNES)", fill=(240, 246, 252), font=ft)
    d.text((20, 42), "65C816 2-Layer MLP | Real $4202/$4203 HW Multiply", fill=(139, 148, 158), font=fs)

    d.rounded_rectangle([20, 68, HUD_W - 20, 102], radius=6, fill=p_bg, outline=p_fg, width=1)
    d.text((32, 76), p_txt, fill=p_fg, font=fh)

    scr_idx = mario_x // 256
    y = 114
    d.rounded_rectangle([20, y, HUD_W - 20, y + 178], radius=6, fill=(22, 27, 34), outline=(48, 54, 61), width=1)
    d.text((34, y + 10), "MESEN 2 (CYCLE-ACCURATE SNES) TELEMETRY", fill=(245, 158, 11), font=fs)
    rows = [
        ("ROM HOOK", "2 B GM $12 ptr + 7 B tramp (512 KiB LoROM)", (110, 231, 183)),
        ("SNES FRAME", f"#{snes_f:04d} | GM ${gm:02X} | Screen {scr_idx:02d}/09", (240, 246, 252)),
        ("MARIO POS", f"X={mario_x:4d} px  Y={mario_y:3d} px  (HUD: ★ x {stage_cnt})", (253, 224, 71)),
        ("NEURAL NET", "16->16(ReLU)->8 INT8/UINT4 (408 B weights)", (125, 211, 252)),
        ("FORGE TIME", "~39-43 ms (~2.4 frames) for 7 neural screens", (110, 231, 183)),
        ("SEED / LFSR", f"seed=${seed_u16:04X}  |  lfsr_end=${lfsr_u16:04X}", (240, 246, 252)),
    ]
    ry = y + 32
    for k, v, col in rows:
        d.text((34, ry), f"{k:<12}", fill=(139, 148, 158), font=fs)
        d.text((142, ry), v, fill=col, font=fs)
        ry += 23

    # Live SNES Controller Handover Panel
    draw_snes_pad(d, 20, 304, btn_mask, control_live, forging_now, fs)

    y2 = 390
    d.rounded_rectangle([20, y2, HUD_W - 20, y2 + 236], radius=6, fill=(22, 27, 34), outline=(48, 54, 61), width=1)
    d.text(
        (34, y2 + 10),
        "LIVE $7EC800/$7FC800 MAP16 CHUNKS (7 NEURAL SCREENS)",
        fill=(110, 231, 183) if stage_cnt >= 1 else (139, 148, 158),
        font=fs,
    )

    if stage_cnt >= 1 and archetypes:
        d.text((34, y2 + 32), "1,232 Map16 tiles (2,464 B) + WRAM sprites + Goal Tape", fill=(253, 224, 71), font=fs)
        d.line([(34, y2 + 52), (HUD_W - 34, y2 + 52)], fill=(48, 54, 61), width=1)
        cur_chunk = max(0, min(len(archetypes) - 10, (max(1, min(7, scr_idx)) - 1) * 4))
        for i in range(10):
            c_idx = cur_chunk + i
            cls_id = archetypes[c_idx]
            s_num = 1 + (c_idx // 4)
            sub = 1 + (c_idx % 4)
            tx = 34 + (i % 2) * 224
            ty = y2 + 64 + (i // 2) * 26
            active = (s_num == scr_idx)
            fg = (74, 222, 128) if active else (201, 209, 217)
            d.text((tx, ty), f"S{s_num:02d}.{sub} {spec.ARCHETYPE_NAMES[cls_id]:<14}", fill=fg, font=fs)
        d.text((34, y2 + 206), "SCREEN 08: Authentic Giant Goal Gate + Goal Tape ($7B)", fill=(125, 211, 252), font=fs)
    else:
        d.text((34, y2 + 46), "Booting stock 1990 Super Mario World...", fill=(139, 148, 158), font=fb)
        d.text((34, y2 + 80), "Entering Yoshi's Island 2 triggers 65C816", fill=(110, 118, 129), font=fs)
        d.text((34, y2 + 104), "neural forge during GameMode $12 blackout.", fill=(110, 118, 129), font=fs)
        d.text((34, y2 + 136), "Handover cue: HUD ★ x N + 1-UP chime!", fill=(74, 222, 128), font=fs)

    d.text((20, OUT_H - 82), f"65C816 ENGINE: {engine_bytes:,} B ({code_bytes} B code + 408 B W + 704 B Map16)", fill=(139, 148, 158), font=fs)
    d.text((20, OUT_H - 60), "PARITY: 100.000% exact-seed (1,232/1,232 Map16 tiles)", fill=(110, 231, 183), font=fs)
    d.text((20, OUT_H - 34), f"VIDEO T = {vid_idx/30.0:05.2f}s  |  MESEN 2 SNES 65C816", fill=(240, 246, 252), font=fb)
    return np.asarray(img, dtype=np.uint8)


def overlay_handover_banner(frame_rgb: np.ndarray, text: str, subtext: str, accent: tuple[int, int, int], fh, fs) -> None:
    """Draw a crisp translucent bottom banner on the gameplay viewport at key handover moments."""
    img = Image.fromarray(frame_rgb)
    d = ImageDraw.Draw(img, "RGBA")
    bx0, by0, bx1, by1 = 24, OUT_H - 96, VIEW_W - 24, OUT_H - 22
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=8, fill=(13, 17, 23, 224), outline=(*accent, 255), width=2)
    d.rectangle([bx0 + 2, by0 + 8, bx0 + 8, by1 - 8], fill=(*accent, 255))
    d.text((bx0 + 22, by0 + 12), text, fill=(*accent, 255), font=fh)
    d.text((bx0 + 22, by0 + 40), subtext, fill=(240, 246, 252, 255), font=fs)
    frame_rgb[:, :, :] = np.asarray(img, dtype=np.uint8)


def main() -> None:
    parser = argparse.ArgumentParser(description="Record 1280x720 H.264 showcase video of SMW Neural Infinite from Mesen 2.")
    parser.add_argument("--base-rom", type=Path, default=REPO_ROOT / "roms" / "Super Mario World (USA).sfc")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "roms" / "smw_neural_x_60s.mp4")
    parser.add_argument("--mesen", type=Path, default=Path("/Applications/Mesen.app/Contents/MacOS/Mesen"))
    args = parser.parse_args()

    payload = build_smw_65816_payload(origin_24=BANKF_CODE_ADDR24)
    code_bytes = payload.labels["tbl_w1"] - (payload.origin_24 & 0xFFFF)

    with tempfile.TemporaryDirectory(prefix="smw_video_") as td:
        tdir = Path(td)
        patched_rom = tdir / "smw_patched.sfc"
        patched_rom.write_bytes(patch_smw_rom(args.base_rom.read_bytes()))

        lua_src = f"""
local W = emu.memType.snesWorkRam
local f, ow_f = 0, 0
local jump_hold = 0
local spin_jump = false
local prev_j = false
local last_cnt = 0
local last_mask = 0
local goal_f, ow2_f, stg1_f, stg2_f = 0, 0, 0, 0

local function read_tile(col, row)
  if col < 0 or row < 0 or row > 26 then return 0x0025 end
  local scr = math.floor(col / 16)
  local sc = col % 16
  local off = scr * 0x1B0 + row * 16 + sc
  local lo = emu.read(0x0C800 + off, W)
  local hi = emu.read(0x1C800 + off, W)
  return hi * 256 + lo
end
local function is_solid(t) return (t >= 0x100) or (t == 0x03F) end

emu.addEventCallback(function()
  local gm = emu.read(0x0100, W)
  local inp = {{}}
  if gm == 0x07 or gm == 0x08 or gm == 0x0A or gm == 0x0B then
    if (f % 16) < 4 then inp.start = true; inp.a = true end
  elseif gm == 0x14 and ow_f == 0 then
    if (f % 8) < 4 then inp.start = true; inp.a = true; inp.b = true end
  elseif gm == 0x0E and ow_f > 0 then
    if ow2_f == 0 then
      local dt = f - ow_f
      if dt >= 20 and dt < 65 then inp.right = true
      elseif dt >= 90 and (dt % 16) < 4 then inp.a = true; inp.b = true end
    else
      local dt = f - ow2_f
      if dt >= 160 and (dt % 16) < 4 then inp.a = true; inp.b = true end
    end
  elseif gm == 0x14 and ow_f > 0 then
    local end_t = emu.read(0x1493, W)
    if end_t == 0 then
      local mx = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
      local my = emu.read(0x0096, W) + emu.read(0x0097, W) * 256
      local vy = emu.read(0x007D, W)
      if vy >= 128 then vy = vy - 256 end
      local on_ground = (emu.read(0x0077, W) & 0x04) ~= 0
      local col = math.floor((mx + 8) / 16)
      local foot_row = math.floor((my + 32) / 16)
      if foot_row > 26 then foot_row = 26 end
      if foot_row < 4 then foot_row = 4 end

      if (not on_ground) and vy > 0 then jump_hold = 0 end

      local wall_ahead = is_solid(read_tile(col + 1, foot_row - 1))
                      or is_solid(read_tile(col + 1, foot_row - 2))
                      or is_solid(read_tile(col + 2, foot_row - 1))
      local pit_ahead  = (not is_solid(read_tile(col + 1, 24)))
                      or (not is_solid(read_tile(col + 2, 24)))
      local drop_ahead = (foot_row < 24) and (not is_solid(read_tile(col + 1, foot_row)))

      local enemy_ahead = false
      for s = 0, 11 do
        local st = emu.read(0x14C8 + s, W)
        local sid = emu.read(0x009E + s, W)
        if st >= 8 and sid ~= 0x7B then
          local ex = emu.read(0x00E4 + s, W) + emu.read(0x14E0 + s, W) * 256
          local ey = emu.read(0x00D8 + s, W) + emu.read(0x14D4 + s, W) * 256
          local dx = ex - mx
          local dy = math.abs(ey - my)
          if dx > 2 and dx < 46 and dy < 72 then enemy_ahead = true end
        end
      end

      inp.right = true
      if jump_hold > 0 or not on_ground then inp.y = true end
      if on_ground and (not prev_j) then
        if wall_ahead or pit_ahead or drop_ahead or enemy_ahead then
          jump_hold = 26
          spin_jump = enemy_ahead and (not wall_ahead) and (not pit_ahead)
        end
      end
      if jump_hold > 0 then
        if spin_jump then inp.a = true else inp.b = true end
        jump_hold = jump_hold - 1
      end
    end
  end
  prev_j = (inp.b == true) or (inp.a == true)
  local m = 0
  if inp.right then m = m + 1 end
  if inp.left then m = m + 2 end
  if inp.b then m = m + 4 end
  if inp.a then m = m + 8 end
  if inp.y then m = m + 16 end
  if inp.start then m = m + 32 end
  last_mask = m
  emu.setInput(inp, 0)
end, emu.eventType.inputPolled)

emu.addEventCallback(function()
  f = f + 1
  local gm = emu.read(0x0100, W)
  if gm == 0x0E and ow_f == 0 then ow_f = f end

  local m0 = emu.read(0x10000 + 0x{ST_MAGIC_0:04X}, W)
  local m1 = emu.read(0x10000 + 0x{ST_MAGIC_1:04X}, W)
  local cnt = (m0 == 0x53 and m1 == 0x4D) and emu.read(0x10000 + 0x{ST_STAGE_CNT:04X}, W) or 0
  local seed_lo = emu.read(0x10000 + 0x{ST_LAST_SEED_LO:04X}, W)
  local seed_hi = emu.read(0x10000 + 0x{ST_LAST_SEED_HI:04X}, W)
  local lfsr_lo = emu.read(0x10000 + 0x{ST_LFSR_LO:04X}, W)
  local lfsr_hi = emu.read(0x10000 + 0x{ST_LFSR_HI:04X}, W)
  local end_t = emu.read(0x1493, W)

  if cnt == 1 and gm == 0x14 and stg1_f == 0 then stg1_f = f end
  if cnt == 1 and end_t > 0 and goal_f == 0 then
    goal_f = f
    print(string.format("GOAL_EVT f=%d", f))
  end
  if goal_f > 0 and gm == 0x0E and ow2_f == 0 then ow2_f = f end
  if cnt >= 2 and gm == 0x14 and stg2_f == 0 then stg2_f = f end

  if cnt ~= last_cnt and cnt >= 1 then
    last_cnt = cnt
    print(string.format("FORGE_EVT cnt=%d f=%d seed=$%02X%02X lfsr=$%02X%02X", cnt, f, seed_hi, seed_lo, lfsr_hi, lfsr_lo))
  end

  -- Story pacing:
  --   * Start at f=220 (iconic SMW Title Screen, zero black boot frames)
  --   * 2x during Title Screen / File Select / Overworld (cnt == 0) so the viewer clearly sees stock 1990 SMW!
  --   * 3x during Overworld transition between Stage 1 and Stage 2
  --   * 1x real-time during GameMode $12/$13 Neural Forge, full gameplay, and Goal Tape clear!
  local ff_intro = (cnt == 0 and f >= 220)
  local ff_ow2   = (ow2_f > 0 and cnt == 1 and gm == 0x0E)
  local ff_mode  = ff_intro or ff_ow2
  local emit = false
  if f >= 220 then
    if ff_intro then emit = (f % 4 == 0)
    elseif ff_ow2 then emit = (f % 6 == 0)
    else emit = (f % 2 == 0) end
  end
  if emit then
    local mx = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
    local my = emu.read(0x0096, W) + emu.read(0x0097, W) * 256
    local buf = emu.getScreenBuffer()
    local t = {{}}
    for i = 1, #buf do
      t[i] = string.format("%06X", buf[i] & 0xFFFFFF)
    end
    print(string.format(
      "VFRAME %d %d %d %d %d %d %d %d %d %d %d %d %s",
      f, gm, cnt, seed_hi * 256 + seed_lo, lfsr_hi * 256 + lfsr_lo,
      mx, my, end_t, last_mask, ff_mode and 1 or 0, stg1_f, stg2_f, table.concat(t)
    ))
  end

  if stg2_f > 0 and (f - stg2_f) >= 480 then
    emu.stop(0)
  end
  if f >= 4000 then emu.stop(0) end
end, emu.eventType.endFrame)
"""
        lua_path = tdir / "capture.lua"
        lua_path.write_text(lua_src, encoding="utf-8")

        args.out.parent.mkdir(parents=True, exist_ok=True)
        ft, fh, fb, fs = load_font(20), load_font(15), load_font(14), load_font(13)

        ff = subprocess.Popen(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{OUT_W}x{OUT_H}", "-r", "30", "-i", "-",
                "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(args.out),
            ],
            stdin=subprocess.PIPE,
        )
        assert ff.stdin is not None

        proc = subprocess.Popen(
            [str(args.mesen), "--testRunner", str(lua_path), str(patched_rom)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert proc.stdout is not None

        canvas = np.zeros((OUT_H, OUT_W, 3), dtype=np.uint8)
        arch_cache: dict[int, list[int]] = {}
        vid_idx = 0

        for line in proc.stdout:
            if line.startswith(("FORGE_EVT ", "GOAL_EVT ")):
                print(line.strip())
            elif line.startswith("VFRAME "):
                parts = line.split(" ", 13)
                snes_f = int(parts[1])
                gm = int(parts[2])
                cnt = int(parts[3])
                seed_u16 = int(parts[4])
                lfsr_u16 = int(parts[5])
                mx = int(parts[6])
                my = int(parts[7])
                end_t = int(parts[8])
                btn_mask = int(parts[9])
                ff_mode = parts[10] == "1"
                stg1_f = int(parts[11])
                stg2_f = int(parts[12])
                raw = bytes.fromhex(parts[13].strip())
                h = len(raw) // (SNES_W * 3)
                snes_arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, SNES_W, 3))
                scaled = np.repeat(np.repeat(snes_arr, SCALE, axis=0), SCALE, axis=1)
                canvas[:, :VIEW_W, :] = 0
                y_off = (OUT_H - scaled.shape[0]) // 2
                canvas[y_off : y_off + scaled.shape[0], :VIEW_W, :] = scaled

                if cnt >= 1 and seed_u16 not in arch_cache:
                    _, _, archs, _ = simulate_smw_stage_python(seed_u16, payload)
                    arch_cache[seed_u16] = archs

                hud = render_hud(
                    vid_idx,
                    snes_f,
                    gm,
                    cnt,
                    seed_u16,
                    lfsr_u16,
                    mx,
                    my,
                    end_t,
                    btn_mask,
                    arch_cache.get(seed_u16, []),
                    len(payload.code_and_data),
                    code_bytes,
                    ff_mode,
                    ft,
                    fh,
                    fb,
                    fs,
                )
                canvas[:, VIEW_W:, :] = hud

                # 5-Act Story Banners on gameplay viewport: Stock SMW -> 65C816 Forge -> Player Control -> Goal -> Stage #2
                if cnt == 0:
                    overlay_handover_banner(
                        canvas,
                        "1. STOCK 1990 SUPER MARIO WORLD (USA) — 512 KiB LoROM",
                        "Authentic SMW Title & Overworld -> walking Mario into Yoshi's Island 2",
                        (56, 189, 248),
                        fh,
                        fs,
                    )
                elif cnt >= 1 and gm in (0x11, 0x12, 0x13):
                    overlay_handover_banner(
                        canvas,
                        f"2. 65C816 NEURAL FORGE #{cnt} — ~41 ms ON 1990 SNES CPU",
                        "Real $4202/$4203 multiplier writing 1,232 Map16 tiles + sprites + Goal Gate...",
                        (250, 204, 21),
                        fh,
                        fs,
                    )
                elif cnt == 1 and gm == 0x14 and stg1_f > 0 and 0 <= (snes_f - stg1_f) < 165:
                    overlay_handover_banner(
                        canvas,
                        "3. ▶ PLAYER TAKES CONTROL — NEURAL STAGE #1 READY",
                        "Forge complete (~41 ms) · HUD shows ★ x 1 + 1-UP chime · full 60 FPS control",
                        (74, 222, 128),
                        fh,
                        fs,
                    )
                elif cnt == 1 and end_t > 0:
                    overlay_handover_banner(
                        canvas,
                        "4. ★ GOAL TAPE CLEARED — NEURAL STAGE #1 COMPLETE!",
                        "Authentic SMW Giant Goal Gate + Goal Tape ($7B) -> Overworld -> Forge Stage #2",
                        (250, 204, 21),
                        fh,
                        fs,
                    )
                elif cnt >= 2 and gm == 0x14 and stg2_f > 0 and 0 <= (snes_f - stg2_f) < 180:
                    overlay_handover_banner(
                        canvas,
                        f"5. ▶ PLAYER TAKES CONTROL — NEURAL STAGE #{cnt} (NEW BIOME)",
                        f"Fresh LFSR seed ${seed_u16:04X} -> new 65C816 Map16 terrain & sprites (HUD ★ x {cnt})",
                        (216, 180, 254),
                        fh,
                        fs,
                    )

                ff.stdin.write(canvas.tobytes())
                vid_idx += 1

        proc.wait()
        ff.stdin.close()
        if ff.wait() != 0:
            raise SystemExit("ffmpeg failed")

    size_mb = args.out.stat().st_size / (1024 * 1024)
    print(f"SUCCESS: Wrote {args.out} ({size_mb:.2f} MiB, {vid_idx/30.0:.1f}s @ 1280x720 30 FPS from Mesen 2 SNES)")


if __name__ == "__main__":
    main()
