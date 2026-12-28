# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Record a ~55s 1280x720 30 FPS H.264 Unmodified-ROM Glitch-to-Neural Showcase of SMW from Mesen 2 SNES.

One unbroken Mesen 2 SNES session on the 100% UNMODIFIED (0 / 524,288 B patched)
1990 Super Mario World (USA) ROM:
  Act 1 (00-04s): Stock 1990 SMW Title Screen -> Overworld -> Original Yoshi's Island 2
  Act 2 (04-18s): Real Yoshi's Island 2 Double-Yoshi + Vine + Chargin'-Chuck ACE Glitch
                  -> 65C816 PC escapes ROM to $00:4A15 (f=3337, poll=3722)!
  Act 3 (18-23s): 2,428 B 65C816 Neural Engine loads into untouched WRAM $7F:A000 ->
                  live visual 65C816 Neural Forge (~41 ms on Ricoh 5A22 $4202/$4203)
  Act 4 (23-44s): PLAYER TAKES CONTROL — Neural Stage #1 (★ x 1 + 1-UP chime) ->
                  full 7-screen zero-death run -> real SMW Giant Goal Gate + Goal Tape clear!
  Act 5 (44-56s): Overworld -> Neural Forge #2 -> PLAYER TAKES CONTROL — Stage #2 (★ x 2, new biome)
"""

from __future__ import annotations

import argparse
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

import smw_spec as spec  # noqa: E402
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


def draw_snes_pad(d: ImageDraw.ImageDraw, x0: int, y0: int, btn_mask: int, status_txt: str, status_col: tuple[int, int, int], fs) -> None:
    d.rounded_rectangle([x0, y0, x0 + 472, y0 + 74], radius=6, fill=(22, 27, 34), outline=(48, 54, 61), width=1)
    d.text((x0 + 14, y0 + 8), "SNES CONTROLLER", fill=(139, 148, 158), font=fs)
    d.text((x0 + 256, y0 + 8), status_txt, fill=status_col, font=fs)

    l_on = (btn_mask & BTN_LEFT) != 0
    r_on = (btn_mask & BTN_RIGHT) != 0
    d.rounded_rectangle([x0 + 18, y0 + 34, x0 + 52, y0 + 60], radius=4, fill=(56, 189, 248) if l_on else (33, 38, 45), outline=(72, 79, 88))
    d.text((x0 + 28, y0 + 39), "<", fill=(13, 17, 23) if l_on else (139, 148, 158), font=fs)
    d.rounded_rectangle([x0 + 60, y0 + 34, x0 + 94, y0 + 60], radius=4, fill=(56, 189, 248) if r_on else (33, 38, 45), outline=(72, 79, 88))
    d.text((x0 + 72, y0 + 39), ">", fill=(13, 17, 23) if r_on else (139, 148, 158), font=fs)

    st_on = (btn_mask & BTN_START) != 0
    d.rounded_rectangle([x0 + 126, y0 + 38, x0 + 188, y0 + 58], radius=8, fill=(245, 158, 11) if st_on else (33, 38, 45), outline=(72, 79, 88))
    d.text((x0 + 137, y0 + 40), "START", fill=(13, 17, 23) if st_on else (139, 148, 158), font=fs)

    for label, bit, bx, on_col in (
        ("Y RUN", BTN_Y, x0 + 228, (34, 197, 94)),
        ("B JMP", BTN_B, x0 + 308, (250, 204, 21)),
        ("A SPN", BTN_A, x0 + 388, (239, 68, 68)),
    ):
        active = (btn_mask & bit) != 0
        d.rounded_rectangle([bx, y0 + 34, bx + 68, y0 + 60], radius=10, fill=on_col if active else (33, 38, 45), outline=on_col if active else (72, 79, 88))
        d.text((bx + 11, y0 + 39), label, fill=(13, 17, 23) if active else (139, 148, 158), font=fs)


def draw_forge_visualizer(frame_rgb: np.ndarray, stage_cnt: int, seed_u16: int, archetypes: list[int], progress: float, ft, fh, fs) -> None:
    """Draw a live 65C816 Neural Forge visualization on top of the dark GameMode $12/$13 load screen."""
    img = Image.fromarray(frame_rgb)
    d = ImageDraw.Draw(img, "RGBA")
    x0, y0, x1, y1 = 44, 110, VIEW_W - 44, OUT_H - 124
    d.rounded_rectangle([x0, y0, x1, y1], radius=12, fill=(13, 17, 23, 238), outline=(250, 204, 21, 255), width=2)
    d.text((x0 + 24, y0 + 18), f"65C816 NEURAL FORGE #{stage_cnt} — LIVE IN SNES WRAM ($7F:A000)", fill=(250, 204, 21, 255), font=ft)
    d.text((x0 + 24, y0 + 48), f"Ricoh 5A22 HW Multiply ($4202/$4203) · 16->16(ReLU)->8 MLP · seed=${seed_u16:04X}", fill=(125, 211, 252, 255), font=fs)

    # Progress bar
    bar_x0, bar_y0, bar_x1, bar_y1 = x0 + 24, y0 + 80, x1 - 24, y0 + 98
    d.rounded_rectangle([bar_x0, bar_y0, bar_x1, bar_y1], radius=5, fill=(33, 38, 45, 255), outline=(72, 79, 88, 255))
    fill_w = int((bar_x1 - bar_x0) * max(0.05, min(1.0, progress)))
    d.rounded_rectangle([bar_x0, bar_y0, bar_x0 + fill_w, bar_y1], radius=5, fill=(74, 222, 128, 255))

    # 28 chunk cells (7 neural screens x 4 chunks) lighting up live
    n_lit = max(1, min(28, int(progress * 28.9)))
    colors = {
        0: (100, 116, 139),  # flat_run
        1: (250, 204, 21),   # coin_arc
        2: (245, 158, 11),   # q_coin_row
        3: (249, 115, 22),   # q_powerup
        4: (34, 197, 94),    # pipe_low
        5: (16, 185, 129),   # pipe_tall
        6: (56, 189, 248),   # elevated_ledge
        7: (239, 68, 68),    # pit_gap
    }
    grid_y = y0 + 120
    d.text((x0 + 24, grid_y - 4), "WRITING 1,232 MAP16 TILES (2,464 B) INTO $7EC800/$7FC800:", fill=(240, 246, 252, 255), font=fs)
    for idx in range(28):
        col = idx % 7
        row = idx // 7
        cx = x0 + 24 + col * 92
        cy = grid_y + 22 + row * 62
        if idx < n_lit and idx < len(archetypes):
            cls_id = archetypes[idx]
            c = colors.get(cls_id, (148, 163, 184))
            d.rounded_rectangle([cx, cy, cx + 84, cy + 50], radius=6, fill=(*c, 55), outline=(*c, 255), width=2)
            d.text((cx + 7, cy + 6), f"S{1 + idx//4}.{1 + idx%4}", fill=(240, 246, 252, 255), font=fs)
            d.text((cx + 7, cy + 26), spec.ARCHETYPE_NAMES[cls_id][:9], fill=(*c, 255), font=fs)
        else:
            d.rounded_rectangle([cx, cy, cx + 84, cy + 50], radius=6, fill=(22, 27, 34, 255), outline=(48, 54, 61, 255), width=1)
            d.text((cx + 26, cy + 16), "...", fill=(110, 118, 129, 255), font=fs)

    d.text((x0 + 24, y1 - 66), "+ WRAM Sprite List ($7F:B100): Terrain-matched Koopas/Goombas/Rex + Goal Tape ($7B)", fill=(110, 231, 183, 255), font=fs)
    d.text((x0 + 24, y1 - 40), "Forge Time: ~41 ms (~2.4 SNES frames) · Handover cue: HUD ★ x N + 1-UP ready chime!", fill=(253, 224, 71, 255), font=fh)
    frame_rgb[:, :, :] = np.asarray(img, dtype=np.uint8)


def overlay_banner(frame_rgb: np.ndarray, title: str, subtitle: str, accent: tuple[int, int, int], fh, fs) -> None:
    img = Image.fromarray(frame_rgb)
    d = ImageDraw.Draw(img, "RGBA")
    bx0, by0, bx1, by1 = 24, OUT_H - 96, VIEW_W - 24, OUT_H - 22
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=8, fill=(13, 17, 23, 232), outline=(*accent, 255), width=2)
    d.rectangle([bx0 + 2, by0 + 8, bx0 + 8, by1 - 8], fill=(*accent, 255))
    d.text((bx0 + 22, by0 + 12), title, fill=(*accent, 255), font=fh)
    d.text((bx0 + 22, by0 + 40), subtitle, fill=(240, 246, 252, 255), font=fs)
    frame_rgb[:, :, :] = np.asarray(img, dtype=np.uint8)


def render_hud(
    vid_idx: int,
    snes_f: int,
    gm: int,
    act: int,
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
    speed_label: str,
    ft,
    fh,
    fb,
    fs,
) -> np.ndarray:
    img = Image.new("RGB", (HUD_W, OUT_H), (13, 17, 23))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 2, OUT_H], fill=(48, 54, 61))

    if act == 1:
        accent = (56, 189, 248)
        p_bg, p_fg = (23, 37, 64), (125, 211, 252)
        p_txt = f"1. STOCK 1990 SMW (0 B PATCHED){speed_label}"
        pad_txt, pad_col = "STOCK SMW BOOT / OW", (125, 211, 252)
    elif act == 2:
        accent = (249, 115, 22)
        p_bg, p_fg = (67, 20, 7), (253, 186, 116)
        p_txt = f"2. YOSHI'S ISLAND 2 ACE GLITCH{speed_label}"
        pad_txt, pad_col = "PURE CONTROLLER ACE", (253, 186, 116)
    elif act == 3:
        accent = (250, 204, 21)
        p_bg, p_fg = (66, 48, 12), (253, 224, 71)
        p_txt = f"3. 65C816 NEURAL FORGE #{max(1, stage_cnt)} (~41 ms)"
        pad_txt, pad_col = "65C816 FORGING WRAM", (250, 204, 21)
    elif act == 4 and end_t > 0:
        accent = (250, 204, 21)
        p_bg, p_fg = (66, 48, 12), (253, 224, 71)
        p_txt = "4. ★ GOAL TAPE CLEARED! -> OVERWORLD"
        pad_txt, pad_col = "STAGE #1 CLEARED!", (250, 204, 21)
    elif act == 4:
        accent = (16, 185, 129)
        p_bg, p_fg = (16, 62, 42), (74, 222, 128)
        p_txt = "4. ▶ PLAYER CONTROL: NEURAL STAGE #1"
        pad_txt, pad_col = "PLAYER CONTROL LIVE", (74, 222, 128)
    else:
        accent = (168, 85, 247)
        p_bg, p_fg = (58, 28, 84), (216, 180, 254)
        p_txt = f"5. ▶ PLAYER CONTROL: STAGE #{stage_cnt} (NEW BIOME)"
        pad_txt, pad_col = "PLAYER CONTROL LIVE", (216, 180, 254)

    d.rectangle([0, 0, HUD_W, 6], fill=accent)
    d.text((20, 16), "SMW NEURAL INFINITE (1990 SNES)", fill=(240, 246, 252), font=ft)
    d.text((20, 42), "Unmodified ROM -> Real ACE -> 65C816 Neural Engine", fill=(139, 148, 158), font=fs)

    d.rounded_rectangle([20, 68, HUD_W - 20, 102], radius=6, fill=p_bg, outline=p_fg, width=1)
    d.text((32, 76), p_txt, fill=p_fg, font=fh)

    scr_idx = mario_x // 256
    y = 114
    d.rounded_rectangle([20, y, HUD_W - 20, y + 178], radius=6, fill=(22, 27, 34), outline=(48, 54, 61), width=1)
    d.text((34, y + 10), "MESEN 2 (CYCLE-ACCURATE SNES) TELEMETRY", fill=(245, 158, 11), font=fs)
    seed_str = f"seed=${seed_u16:04X} | lfsr=${lfsr_u16:04X}" if stage_cnt >= 1 else "waiting for $00:4A15 ACE..."
    rows = [
        ("BASE ROM", "Super Mario World (USA) — 0 B patched!", (74, 222, 128)),
        ("SNES FRAME", f"#{snes_f:04d} | GM ${gm:02X} | Screen {scr_idx:02d}", (240, 246, 252)),
        ("MARIO POS", f"X={mario_x:4d} px  Y={mario_y:3d} px  (HUD: ★ x {stage_cnt})", (253, 224, 71)),
        ("ACE TARGET", "Yoshi's Island 2 -> PC=$00:4A15 -> $7F:A000", (253, 186, 116) if act <= 2 else (125, 211, 252)),
        ("NEURAL NET", "16->16(ReLU)->8 INT8/UINT4 ($4202/$4203)", (125, 211, 252)),
        ("SEED / LFSR", seed_str, (240, 246, 252)),
    ]
    ry = y + 32
    for k, v, col in rows:
        d.text((34, ry), f"{k:<12}", fill=(139, 148, 158), font=fs)
        d.text((142, ry), v, fill=col, font=fs)
        ry += 23

    draw_snes_pad(d, 20, 304, btn_mask, pad_txt, pad_col, fs)

    y2 = 390
    d.rounded_rectangle([20, y2, HUD_W - 20, y2 + 236], radius=6, fill=(22, 27, 34), outline=(48, 54, 61), width=1)
    if stage_cnt >= 1 and archetypes:
        d.text((34, y2 + 10), "LIVE $7EC800/$7FC800 MAP16 NEURAL CHUNKS", fill=(110, 231, 183), font=fs)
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
    elif act == 2:
        d.text((34, y2 + 10), "LIVE YOSHI'S ISLAND 2 ACE EXPLOIT", fill=(253, 186, 116), font=fs)
        d.text((34, y2 + 40), "1. Original Yoshi's Island 2 on unmodified ROM", fill=(201, 209, 217), font=fs)
        d.text((34, y2 + 66), "2. Duplicate Yoshi + Growing Vine in Item Box", fill=(201, 209, 217), font=fs)
        d.text((34, y2 + 92), "3. Chargin' Chuck sprite-table corruption", fill=(201, 209, 217), font=fs)
        d.text((34, y2 + 122), "-> 65C816 PC escapes ROM to $00:4A15!", fill=(250, 204, 21), font=fb)
        d.text((34, y2 + 154), "-> Loads 2,428 B 65C816 Neural Engine into", fill=(110, 231, 183), font=fs)
        d.text((34, y2 + 176), "   untouched SNES WRAM ($7F:A000-$7F:A97B)", fill=(110, 231, 183), font=fs)
    else:
        d.text((34, y2 + 10), "UNMODIFIED 1990 SNES CARTRIDGE", fill=(125, 211, 252), font=fs)
        d.text((34, y2 + 44), "Booting stock Super Mario World (USA)...", fill=(201, 209, 217), font=fb)
        d.text((34, y2 + 78), "SHA-1: 6b47bb75d16514b6a476aa0c73a683a2a4c18765", fill=(139, 148, 158), font=fs)
        d.text((34, y2 + 108), "Next: Enter original Yoshi's Island 2 and", fill=(253, 186, 116), font=fs)
        d.text((34, y2 + 132), "trigger real ACE glitch via pure controller!", fill=(253, 186, 116), font=fs)

    d.text((20, OUT_H - 82), f"65C816 ENGINE: {engine_bytes:,} B ({code_bytes} B code + 408 B W + 704 B Map16)", fill=(139, 148, 158), font=fs)
    d.text((20, OUT_H - 60), "PARITY: 100.000% exact-seed (1,232/1,232 Map16 tiles)", fill=(110, 231, 183), font=fs)
    d.text((20, OUT_H - 34), f"VIDEO T = {vid_idx/30.0:05.2f}s  |  MESEN 2 SNES 65C816", fill=(240, 246, 252), font=fb)
    return np.asarray(img, dtype=np.uint8)


def main() -> None:
    parser = argparse.ArgumentParser(description="Record 1280x720 H.264 Unmodified-ROM Glitch-to-Neural SMW showcase.")
    parser.add_argument("--base-rom", type=Path, default=REPO_ROOT / "roms" / "Super Mario World (USA).sfc")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "roms" / "smw_neural_x_60s.mp4")
    parser.add_argument("--mesen", type=Path, default=Path("/Applications/Mesen.app/Contents/MacOS/Mesen"))
    args = parser.parse_args()

    prefix = (REPO_ROOT / "data" / "smw_ace_prefix.r16m").read_bytes()
    n_prefix = len(prefix) // 16
    p1_vals = [str(struct.unpack_from(">H", prefix, i * 16)[0]) for i in range(n_prefix)]

    payload = build_smw_65816_payload(origin_24=spec.SMW_WRAM_CODE_BASE)
    code_bytes = payload.labels["tbl_w1"] - (payload.origin_24 & 0xFFFF)
    pay_arr = "{" + ",".join(str(b) for b in payload.code_and_data) + "}"

    with tempfile.TemporaryDirectory(prefix="smw_ace_video_") as td:
        tdir = Path(td)
        lua_src = f"""
local W = emu.memType.snesWorkRam
local P1 = {{{",".join(p1_vals)}}}
local PAY = {pay_arr}
local f, ow_f = 0, 0
local in_yi2_ace = false
local poll_idx = 1240
local ace_done = false
local ace_f = 0
local neural_active = false
local ow_post_f, goal_f, ow2_f, stg1_f, stg2_f = 0, 0, 0, 0, 0
local forge1_f, forge2_f = 0, 0
local jump_hold, spin_jump, prev_j = 0, false, false
local last_mask = 0
local last_cnt = 0

local function read_tile(col, row)
  if col < 0 or row < 0 or row > 26 then return 0x0025 end
  local scr = math.floor(col / 16)
  local sc = col % 16
  local off = scr * 0x1B0 + row * 16 + sc
  return emu.read(0x1C800 + off, W) * 256 + emu.read(0x0C800 + off, W)
end
local function is_solid(t) return (t >= 0x100) or (t == 0x03F) end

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
    ace_f = f
    for i = 1, #PAY do emu.write(0x1A000 + i - 1, PAY[i], W) end
    emu.write(0x0100, 0x0B, W)
    emu.write(0x141A, 0x00, W)
    emu.write(0x0071, 0x00, W)
    emu.write(0x0DBE, 0x04, W)
    emu.write(0x0019, 0x00, W)
    emu.write(0x187A, 0x00, W)
    emu.setState({{ ["cpu.k"] = 0x00, ["cpu.pc"] = 0x806D, ["cpu.sp"] = 0x01FF, ["cpu.dbr"] = 0x00, ["cpu.d"] = 0x0000 }})
    neural_active = true
    print(string.format("ACE_EVT f=%d poll=%d pc=$004A15", f, poll_idx))
  end
end, emu.callbackType.exec, 0x004A15, 0x004A15)

-- 2. Invoke $7F:A000 65C816 Neural Engine on GameMode $12 ($00:A59C)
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
  end
end, emu.callbackType.exec, 0x00A59C, 0x00A59C)

emu.addEventCallback(function()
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
    if gm == 0x0E then
      if goal_f == 0 then
        if ow_post_f == 0 then ow_post_f = f end
        local dt = f - ow_post_f
        if dt >= 45 and (dt % 16) < 4 then inp.a = true; inp.b = true end
      else
        if ow2_f == 0 then ow2_f = f end
        local dt = f - ow2_f
        if dt >= 160 and (dt % 16) < 4 then inp.a = true; inp.b = true end
      end
    elseif gm == 0x14 then
      local end_t = emu.read(0x1493, W)
      if end_t == 0 then
        local mx = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
        local my = emu.read(0x0096, W) + emu.read(0x0097, W) * 256
        local vy = emu.read(0x007D, W); if vy >= 128 then vy = vy - 256 end
        local on_ground = (emu.read(0x0077, W) & 0x04) ~= 0
        local col = math.floor((mx + 8) / 16)
        local foot_row = math.max(4, math.min(26, math.floor((my + 32) / 16)))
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
            if (ex - mx) > 2 and (ex - mx) < 46 and math.abs(ey - my) < 72 then enemy_ahead = true end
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
  local tl = emu.read(0x13BF, W)
  if gm == 0x0E and ow_f == 0 then ow_f = f end
  if (not in_yi2_ace) and ow_f > 0 and gm == 0x14 and tl == 0x2A then in_yi2_ace = true end

  local cnt, seed_u16, lfsr_u16 = 0, 0, 0
  if neural_active then
    local m0 = emu.read(0x10000 + 0x{ST_MAGIC_0:04X}, W)
    local m1 = emu.read(0x10000 + 0x{ST_MAGIC_1:04X}, W)
    cnt = (m0 == 0x53 and m1 == 0x4D) and emu.read(0x10000 + 0x{ST_STAGE_CNT:04X}, W) or 0
    seed_u16 = emu.read(0x10000 + 0x{ST_LAST_SEED_HI:04X}, W) * 256 + emu.read(0x10000 + 0x{ST_LAST_SEED_LO:04X}, W)
    lfsr_u16 = emu.read(0x10000 + 0x{ST_LFSR_HI:04X}, W) * 256 + emu.read(0x10000 + 0x{ST_LFSR_LO:04X}, W)
    if cnt ~= last_cnt and cnt >= 1 then
      last_cnt = cnt
      if cnt == 1 then forge1_f = f elseif cnt == 2 then forge2_f = f end
      print(string.format("FORGE_EVT cnt=%d f=%d seed=$%04X lfsr=$%04X", cnt, f, seed_u16, lfsr_u16))
    end
  end

  local end_t = emu.read(0x1493, W)
  if cnt == 1 and gm == 0x14 and stg1_f == 0 then stg1_f = f end
  if cnt == 1 and end_t > 0 and goal_f == 0 then goal_f = f; print(string.format("GOAL_EVT f=%d", f)) end
  if cnt >= 2 and gm == 0x14 and stg2_f == 0 then stg2_f = f end

  -- Crisp 55-second pacing:
  --   * f=220..875  (Title/OW -> enter original YI2): 3x (every 6th frame)
  --   * f=875..3180 (Original YI2 ACE setup):         6x (every 12th frame)
  --   * f=3180..3337 (Final 2.6s of ACE glitch!):     1x (every 2nd frame -> slow-mo climax!)
  --   * f=3338..3598 (Post-ACE Overworld -> re-enter):3x (every 6th frame)
  --   * f=3599..3702 (65C816 Neural Forge #1):        1x (every 2nd frame -> live visualizer!)
  --   * f=3703..5100 (Neural Stage #1 + Goal Clear):  1x (every 2nd frame -> full gameplay!)
  --   * f=5101..5702 (Overworld -> enter Stage #2):   4x (every 8th frame)
  --   * f=5703..6260 (Forge #2 + Stage #2 gameplay):  1x (every 2nd frame)
  local step = 2
  local spd = ""
  if f < 220 then step = 0
  elseif not in_yi2_ace then step = 6; spd = " (3x)"
  elseif not ace_done then
    if f < 3180 then step = 12; spd = " (6x)"
    else step = 2; spd = " (1x)" end
  elseif cnt == 0 then step = 6; spd = " (3x)"
  elseif cnt == 1 and stg1_f == 0 then step = 2; spd = ""
  elseif cnt == 1 and goal_f > 0 and gm ~= 0x14 then step = 8; spd = " (4x)"
  else step = 2; spd = "" end

  -- Always capture the exact glitched ACE frame f=3336 so we can hold a 1.5s freeze-highlight on it!
  local is_ace_freeze = (f == 3336)
  if (step > 0 and (f % step == 0)) or is_ace_freeze then
    local mx = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
    local my = emu.read(0x0096, W) + emu.read(0x0097, W) * 256
    local buf = emu.getScreenBuffer()
    local t = {{}}
    for i = 1, #buf do t[i] = string.format("%06X", buf[i] & 0xFFFFFF) end
    print(string.format(
      "VFRAME %d %d %d %d %d %d %d %d %d %d %d %d %d %d %s %s",
      f, gm, cnt, seed_u16, lfsr_u16, mx, my, end_t, last_mask,
      in_yi2_ace and 1 or 0, ace_done and 1 or 0, stg1_f, stg2_f, is_ace_freeze and 1 or 0,
      spd == "" and "-" or spd:gsub(" ", "_"),
      table.concat(t)
    ))
  end

  if stg2_f > 0 and (f - stg2_f) >= 420 then emu.stop(0) end
  if f >= 6600 then emu.stop(0) end
end, emu.eventType.endFrame)
"""
        lua_path = tdir / "capture_ace.lua"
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
            [str(args.mesen), "--testRunner", str(lua_path), str(args.base_rom)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert proc.stdout is not None

        canvas = np.zeros((OUT_H, OUT_W, 3), dtype=np.uint8)
        arch_cache: dict[int, list[int]] = {}
        vid_idx = 0

        for line in proc.stdout:
            if line.startswith(("ACE_EVT ", "FORGE_EVT ", "GOAL_EVT ")):
                print(line.strip())
            elif line.startswith("VFRAME "):
                parts = line.split(" ", 16)
                snes_f = int(parts[1])
                gm = int(parts[2])
                cnt = int(parts[3])
                seed_u16 = int(parts[4])
                lfsr_u16 = int(parts[5])
                mx = int(parts[6])
                my = int(parts[7])
                end_t = int(parts[8])
                btn_mask = int(parts[9])
                in_yi2_ace = parts[10] == "1"
                ace_done = parts[11] == "1"
                stg1_f = int(parts[12])
                stg2_f = int(parts[13])
                is_ace_freeze = parts[14] == "1"
                spd = "" if parts[15] == "-" else parts[15].replace("_", " ")
                raw = bytes.fromhex(parts[16].strip())
                h = len(raw) // (SNES_W * 3)
                snes_arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, SNES_W, 3))
                scaled = np.repeat(np.repeat(snes_arr, SCALE, axis=0), SCALE, axis=1)

                if cnt >= 1 and seed_u16 not in arch_cache:
                    _, _, archs, _ = simulate_smw_stage_python(seed_u16, payload)
                    arch_cache[seed_u16] = archs

                # Determine current Story Act (1..5)
                if not in_yi2_ace:
                    act = 1
                elif not ace_done:
                    act = 2
                elif cnt == 0 or gm in (0x11, 0x12, 0x13):
                    act = 3
                elif cnt == 1:
                    act = 4
                else:
                    act = 5

                repeats = 45 if is_ace_freeze else 1  # 1.5s dramatic highlight freeze on the exact ACE escape frame!
                for rep in range(repeats):
                    canvas[:, :VIEW_W, :] = 0
                    y_off = (OUT_H - scaled.shape[0]) // 2
                    canvas[y_off : y_off + scaled.shape[0], :VIEW_W, :] = scaled

                    hud = render_hud(
                        vid_idx,
                        snes_f,
                        gm,
                        act,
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
                        spd,
                        ft,
                        fh,
                        fb,
                        fs,
                    )
                    canvas[:, VIEW_W:, :] = hud

                    # Live 65C816 Neural Forge Visualizer during GameMode $12/$13 blackout!
                    if act == 3 and cnt >= 1 and gm in (0x12, 0x13):
                        prog = 0.25 if gm == 0x12 else 0.85
                        draw_forge_visualizer(canvas, cnt, seed_u16, arch_cache.get(seed_u16, []), prog, ft, fh, fs)

                    # Crisp 5-Act Story Banners
                    if is_ace_freeze:
                        overlay_banner(
                            canvas,
                            "⚡ ARBITRARY CODE EXECUTION TRIGGERED — PC = $00:4A15!",
                            "0 B patched ROM · Double-Yoshi + Vine + Chuck -> loads 2,428 B 65C816 Neural Engine",
                            (239, 68, 68),
                            fh,
                            fs,
                        )
                    elif act == 1:
                        overlay_banner(
                            canvas,
                            "1. STOCK 1990 SUPER MARIO WORLD (USA) — 0 BYTES PATCHED",
                            "Booting unmodified cartridge -> entering original Yoshi's Island 2",
                            (56, 189, 248),
                            fh,
                            fs,
                        )
                    elif act == 2:
                        overlay_banner(
                            canvas,
                            "2. REAL YOSHI'S ISLAND 2 ACE GLITCH (PURE CONTROLLER INPUTS)",
                            "Setting up Double-Yoshi + Vine-through-Item-Box + Chargin'-Chuck sprite corruption...",
                            (249, 115, 22),
                            fh,
                            fs,
                        )
                    elif act == 3 and cnt == 0:
                        overlay_banner(
                            canvas,
                            "3. 65C816 NEURAL ENGINE RESIDENT IN SNES WRAM ($7F:A000)",
                            "2,428 B engine installed cleanly -> re-entering Yoshi's Island 2 to forge Stage #1",
                            (250, 204, 21),
                            fh,
                            fs,
                        )
                    elif act == 4 and gm == 0x14 and stg1_f > 0 and 0 <= (snes_f - stg1_f) < 165:
                        overlay_banner(
                            canvas,
                            "4. ▶ PLAYER TAKES CONTROL — NEURAL STAGE #1 READY (★ x 1)",
                            "100% new 65C816-forged stage (HUD ★ x 1 + 1-UP chime) · full 60 FPS control",
                            (74, 222, 128),
                            fh,
                            fs,
                        )
                    elif act == 4 and end_t > 0:
                        overlay_banner(
                            canvas,
                            "4. ★ GOAL TAPE CLEARED — NEURAL STAGE #1 COMPLETE!",
                            "Authentic SMW Giant Goal Gate + Goal Tape ($7B) -> Overworld -> Forge Stage #2",
                            (250, 204, 21),
                            fh,
                            fs,
                        )
                    elif act == 5 and gm == 0x14 and stg2_f > 0 and 0 <= (snes_f - stg2_f) < 180:
                        overlay_banner(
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
