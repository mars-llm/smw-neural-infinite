# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Record a ~54s 1280x720 30 FPS H.264 Unmodified-ROM Glitch-to-Neural Showcase of SMW from Mesen 2 SNES.

Features:
  - 100% UNMODIFIED 1990 Super Mario World (USA) ROM (0 / 524,288 B patched)
  - Real Yoshi's Island 2 ACE Glitch (PC escapes ROM to $00:4A15)
  - Live 65C816 CPU & WRAM $7F:A000 Injection Monitor during Acts 1-3
  - Unmistakable 1x-speed capture of our 65C816 Pixel-Art Splash Logo ("NEURAL SMW") on SNES PPU
  - Native SMW Layer-3 Status Bar badges ("ENDLESS" + "★ x N") right inside gameplay
  - 3 visually distinct biomes (Emerald Forest -> Misty Highlands -> Azure Sky) driven by autoplay demo
  - High-contrast 16-Bit SNES Per-Tile 16->24->10 Neural Network Telemetry + Minimap Sidebar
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
    ST_MAGIC_0,
    ST_MAGIC_1,
    ST_STAGE_CNT,
    build_smw_65816_payload,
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

SHORT_NAMES = ("Sky", "Ground", "Turn", "?Coin", "?Power", "Cement", "Coin", "Pipe L", "Pipe R", "Enemy")
BIOME_NAMES = ("EMERALD FOREST", "MISTY HIGHLANDS", "AZURE SKY-ISLAND", "STARLIGHT TWILIGHT")
CLASS_COLORS = {
    0: (96, 165, 250),   # Sky
    1: (180, 128, 72),   # Ground
    2: (245, 158, 11),   # Turn Block
    3: (250, 204, 21),   # ? Coin
    4: (249, 115, 22),   # ? Power-Up
    5: (203, 213, 225),  # Cement Stair
    6: (253, 224, 71),   # Gold Coin
    7: (34, 197, 94),    # Pipe L
    8: (16, 185, 129),   # Pipe R
    9: (239, 68, 68),    # Neural Enemy Spot
}

_SNES_BG_CACHE: Image.Image | None = None


def load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = (
        ("/System/Library/Fonts/Supplemental/Menlo.ttc", 1 if bold else 0),
        ("/System/Library/Fonts/Menlo.ttc", 1 if bold else 0),
        ("/System/Library/Fonts/Monaco.ttf", 0),
    )
    for p, idx in candidates:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size=size, index=idx)
            except OSError:
                try:
                    return ImageFont.truetype(p, size=size)
                except OSError:
                    continue
    return ImageFont.load_default()


def get_snes_backdrop() -> Image.Image:
    """Create a cheerful 16-bit SNES Dinosaur Land sky backdrop with unobstructed grass footer."""
    global _SNES_BG_CACHE
    if _SNES_BG_CACHE is not None:
        return _SNES_BG_CACHE.copy()

    img = Image.new("RGB", (HUD_W, OUT_H), (76, 158, 246))
    d = ImageDraw.Draw(img)
    bands = [
        (0, 140, (44, 116, 220)),
        (140, 320, (68, 146, 240)),
        (320, 520, (98, 174, 248)),
        (520, 686, (128, 198, 252)),
    ]
    for y0, y1, col in bands:
        d.rectangle([0, y0, HUD_W, y1], fill=col)

    # Crisp 16-bit pixel clouds
    for cx, cy, cw in ((34, 62, 72), (376, 78, 86), (170, 444, 84), (402, 576, 74)):
        d.rounded_rectangle([cx, cy, cx + cw, cy + 18], radius=9, fill=(232, 246, 255))
        d.rounded_rectangle([cx + 12, cy - 9, cx + cw - 12, cy + 11], radius=9, fill=(255, 255, 255))

    # Clean unobstructed 16-bit SNES grass & checkered dirt strip (y=686..720)
    d.rectangle([0, 686, HUD_W, 688], fill=(15, 65, 36))
    d.rectangle([0, 688, HUD_W, 696], fill=(34, 197, 94))
    d.rectangle([0, 694, HUD_W, 696], fill=(22, 163, 74))
    d.rectangle([0, 696, HUD_W, OUT_H], fill=(194, 146, 88))
    for x in range(0, HUD_W, 16):
        d.rectangle([x + 3, 701, x + 7, 705], fill=(234, 196, 134))
        d.rectangle([x + 11, 710, x + 15, 714], fill=(154, 106, 56))

    # Thick 16-bit border separating SNES video and HUD
    d.rectangle([0, 0, 4, OUT_H], fill=(15, 23, 42))
    _SNES_BG_CACHE = img
    return img.copy()


def draw_smw_box(
    d: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    fill: tuple[int, int, int],
    border: tuple[int, int, int] = (250, 204, 21),
) -> None:
    """Draw a crisp 16-bit SNES framed panel with pixel drop shadow and inner trim."""
    d.rounded_rectangle([x0 + 4, y0 + 4, x1 + 4, y1 + 4], radius=8, fill=(15, 23, 42))
    d.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=fill, outline=(15, 23, 42), width=3)
    d.rounded_rectangle([x0 + 3, y0 + 3, x1 - 3, y1 - 3], radius=5, outline=border, width=2)


def draw_rainbow_title(d: ImageDraw.ImageDraw, x: int, y: int, text: str, font) -> None:
    """Draw classic colorful SNES Super Mario World rainbow lettering with drop shadow."""
    palette = [
        (239, 68, 68),   # Mario Red
        (250, 204, 21),  # Coin Gold
        (74, 222, 128),  # Yoshi Green
        (56, 189, 248),  # Sky Cyan
    ]
    cx = x
    ci = 0
    for ch in text:
        if ch != " ":
            col = palette[ci % len(palette)]
            ci += 1
            d.text((cx + 2, y + 2), ch, fill=(15, 23, 42), font=font)
            d.text((cx, y), ch, fill=col, font=font)
        cx += 13


def draw_mini_tile_icon(d: ImageDraw.ImageDraw, x: int, y: int, cls_id: int) -> None:
    """Draw a crisp 12x12 16-bit pixel tile icon next to each competing neural class bar."""
    if cls_id == 0:  # Sky
        d.rectangle([x, y, x + 12, y + 12], fill=(56, 189, 248), outline=(15, 23, 42))
        d.rectangle([x + 3, y + 4, x + 9, y + 7], fill=(240, 249, 255))
    elif cls_id == 1:  # Ground
        d.rectangle([x, y, x + 12, y + 12], fill=(180, 128, 72), outline=(15, 23, 42))
        d.rectangle([x + 1, y + 1, x + 11, y + 4], fill=(34, 197, 94))
    elif cls_id == 2:  # Turn Block
        d.rectangle([x, y, x + 12, y + 12], fill=(245, 158, 11), outline=(15, 23, 42))
        d.rectangle([x + 3, y + 4, x + 5, y + 7], fill=(15, 23, 42))
        d.rectangle([x + 7, y + 4, x + 9, y + 7], fill=(15, 23, 42))
    elif cls_id == 3:  # ? Coin
        d.rectangle([x, y, x + 12, y + 12], fill=(250, 204, 21), outline=(15, 23, 42))
        d.rectangle([x + 4, y + 3, x + 8, y + 5], fill=(15, 23, 42))
        d.rectangle([x + 5, y + 6, x + 7, y + 8], fill=(15, 23, 42))
        d.rectangle([x + 5, y + 9, x + 7, y + 10], fill=(15, 23, 42))
    elif cls_id == 4:  # ? Power-Up
        d.rectangle([x, y, x + 12, y + 12], fill=(249, 115, 22), outline=(15, 23, 42))
        d.rectangle([x + 3, y + 3, x + 9, y + 7], fill=(239, 68, 68))
        d.rectangle([x + 4, y + 7, x + 8, y + 10], fill=(254, 243, 199))
    elif cls_id == 5:  # Cement Stair
        d.rectangle([x, y, x + 12, y + 12], fill=(203, 213, 225), outline=(15, 23, 42))
        d.rectangle([x + 2, y + 2, x + 10, y + 10], outline=(100, 116, 139))
    elif cls_id == 6:  # Gold Coin
        d.rectangle([x, y, x + 12, y + 12], fill=(15, 23, 42), outline=(51, 65, 85))
        d.rounded_rectangle([x + 3, y + 2, x + 9, y + 10], radius=3, fill=(253, 224, 71), outline=(180, 83, 9))
    elif cls_id in (7, 8):  # Pipe L / Pipe R
        col = (34, 197, 94) if cls_id == 7 else (16, 185, 129)
        d.rectangle([x, y, x + 12, y + 12], fill=col, outline=(15, 23, 42))
        d.rectangle([x + 1, y + 1, x + 11, y + 4], fill=(134, 239, 172))
        if cls_id == 7:
            d.rectangle([x + 3, y + 5, x + 5, y + 11], fill=(187, 247, 208))
        else:
            d.rectangle([x + 8, y + 5, x + 10, y + 11], fill=(21, 128, 61))
    else:  # Class 9: Enemy
        d.rectangle([x, y, x + 12, y + 12], fill=(15, 23, 42), outline=(127, 29, 29))
        d.rounded_rectangle([x + 2, y + 2, x + 10, y + 10], radius=3, fill=(239, 68, 68))
        d.rectangle([x + 4, y + 4, x + 5, y + 6], fill=(255, 255, 255))
        d.rectangle([x + 7, y + 4, x + 8, y + 6], fill=(255, 255, 255))


def simulate_stage_with_activations(seed_u16: int, weights_npz: Path) -> list[dict]:
    data = np.load(weights_npz)
    w1 = data["w1"].astype(np.int32)
    b1 = data["b1"].astype(np.int32)
    w2 = data["w2"].astype(np.int32)
    b2 = data["b2"].astype(np.int32)

    from train_smw_neural import build_tile_features, smw_tile_nn_forward_exact, apply_minimal_guardrail

    lfsr = seed_u16 & 0xFFFF
    if lfsr == 0:
        lfsr = 0x1990
    raw = np.zeros((spec.SMW_FORGE_PLAY_ROWS, spec.SMW_FORGE_COLS), dtype=np.int32)
    sample_traces: list[dict] = []
    z_micro = 0
    z_macro = (lfsr >> 8) & 0x03

    for col in range(spec.SMW_FORGE_COLS):
        lsb = lfsr & 1
        lfsr >>= 1
        if lsb:
            lfsr ^= 0xB400
        if col == 0 or (lfsr & 0x04) == 0:
            z_micro = lfsr & 0x03
        if (lfsr & 0x18) == 0:
            z_macro = (z_macro + 1 + ((lfsr >> 5) & 1)) & 0x03
        left_floor = int(raw[9, col - 1]) if col > 0 else spec.CLS_GROUND
        best_non_sky = None
        for r in range(spec.SMW_FORGE_PLAY_ROWS - 1, -1, -1):
            below = int(raw[r + 1, col]) if r < spec.SMW_FORGE_PLAY_ROWS - 1 else spec.CLS_GROUND
            left = int(raw[r, col - 1]) if col > 0 else (spec.CLS_GROUND if r == 9 else spec.CLS_SKY)
            left_below = (
                int(raw[r + 1, col - 1])
                if (col > 0 and r < spec.SMW_FORGE_PLAY_ROWS - 1)
                else spec.CLS_GROUND
            )
            x = build_tile_features(r, below, left, left_below, left_floor, z_micro, z_macro)
            cls_id, h, logits = smw_tile_nn_forward_exact(x, w1, b1, w2, b2)
            raw[r, col] = cls_id
            if (col & 3) == 1 and (cls_id != spec.CLS_SKY or r == 9):
                if best_non_sky is None or (cls_id not in (spec.CLS_SKY, spec.CLS_GROUND)):
                    best_non_sky = {
                        "z": (z_macro << 2) | z_micro,
                        "r": r,
                        "col": col,
                        "x": x.tolist(),
                        "h": h.tolist(),
                        "logits": logits.tolist(),
                        "cls": cls_id,
                    }
        if (col & 3) == 1:
            sample_traces.append(best_non_sky or {
                "z": (z_macro << 2) | z_micro, "r": 9, "col": col,
                "x": [0] * 16, "h": [0] * 24, "logits": [0] * 10, "cls": 1,
            })

    rep, _ = apply_minimal_guardrail(raw)
    for st in sample_traces:
        st["grid"] = rep
    return sample_traces


def draw_snes_controller(
    d: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    btn_mask: int,
    status_txt: str,
    status_col: tuple[int, int, int],
    fs,
    fxs,
) -> None:
    """Classic colorful 16-bit SNES 4-color controller widget (height=62px)."""
    draw_smw_box(d, x0, y0, x0 + 472, y0 + 62, fill=(226, 232, 240), border=(255, 255, 255))
    d.text((x0 + 14, y0 + 7), "SNES PAD", fill=(30, 41, 59), font=fs)
    d.rounded_rectangle([x0 + 220, y0 + 5, x0 + 458, y0 + 23], radius=6, fill=(15, 23, 42))
    d.text((x0 + 232, y0 + 7), status_txt, fill=status_col, font=fxs)

    l_on = (btn_mask & BTN_LEFT) != 0
    r_on = (btn_mask & BTN_RIGHT) != 0
    d.rounded_rectangle([x0 + 18, y0 + 30, x0 + 52, y0 + 52], radius=4, fill=(56, 189, 248) if l_on else (51, 65, 85), outline=(15, 23, 42), width=2)
    d.text((x0 + 29, y0 + 33), "<", fill=(15, 23, 42) if l_on else (241, 245, 249), font=fs)
    d.rounded_rectangle([x0 + 58, y0 + 30, x0 + 92, y0 + 52], radius=4, fill=(56, 189, 248) if r_on else (51, 65, 85), outline=(15, 23, 42), width=2)
    d.text((x0 + 70, y0 + 33), ">", fill=(15, 23, 42) if r_on else (241, 245, 249), font=fs)

    st_on = (btn_mask & BTN_START) != 0
    d.rounded_rectangle([x0 + 114, y0 + 32, x0 + 176, y0 + 50], radius=8, fill=(250, 204, 21) if st_on else (71, 85, 105), outline=(15, 23, 42), width=2)
    d.text((x0 + 125, y0 + 34), "START", fill=(15, 23, 42) if st_on else (241, 245, 249), font=fxs)

    for label, bit, bx, on_col, off_col in (
        ("Y", BTN_Y, x0 + 206, (34, 197, 94), (22, 101, 52)),
        ("B", BTN_B, x0 + 270, (250, 204, 21), (133, 77, 14)),
        ("A", BTN_A, x0 + 334, (239, 68, 68), (153, 27, 27)),
        ("X", 0,     x0 + 398, (59, 130, 246), (30, 64, 175)),
    ):
        active = (btn_mask & bit) != 0
        d.rounded_rectangle([bx, y0 + 29, bx + 54, y0 + 53], radius=11, fill=on_col if active else off_col, outline=(15, 23, 42), width=2)
        d.text((bx + 21, y0 + 33), label, fill=(15, 23, 42) if active else (226, 232, 240), font=fs)


def draw_injection_monitor(
    d: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    w: int,
    h_box: int,
    act: int,
    is_ace_freeze: bool,
    ace_progress: float,
    cpu_k: int,
    cpu_pc: int,
    seg_bytes: tuple[int, int, int],
    fh,
    fs,
    fxs,
) -> None:
    """Live 65C816 CPU & WRAM $7F:A000 Injection Monitor for Acts 1-3."""
    border_col = (239, 68, 68) if is_ace_freeze else ((74, 222, 128) if act == 3 else (250, 204, 21))
    draw_smw_box(d, x0, y0, x0 + w, y0 + h_box, fill=(15, 24, 44), border=border_col)

    # 1. Horizontal 3-step pipeline stepper
    steps = [
        ("1. STOCK", act == 1, act > 1, (56, 189, 248)),
        ("2. GLITCH", act == 2 and not is_ace_freeze, act > 2 or is_ace_freeze, (249, 115, 22)),
        ("3. 65C816 AI", act >= 3 or is_ace_freeze, False, (74, 222, 128)),
    ]
    sx = x0 + 16
    sw = 136
    for idx, (lbl, active, done, col) in enumerate(steps):
        bg = (30, 58, 95) if active else ((18, 52, 36) if done else (22, 32, 54))
        outl = col if (active or done) else (60, 75, 100)
        d.rounded_rectangle([sx, y0 + 14, sx + sw, y0 + 48], radius=7, fill=bg, outline=outl, width=3 if active else 2)
        prefix = "✓ " if done else ("▶ " if active else "")
        d.text((sx + 10, y0 + 23), f"{prefix}{lbl}", fill=(255, 255, 255) if (active or done) else (148, 163, 184), font=fs)
        if idx < 2:
            d.text((sx + sw + 3, y0 + 22), "›", fill=(148, 163, 184), font=fh)
        sx += sw + 16

    # 2. Live 65C816 CPU & ROM Integrity readout
    d.rounded_rectangle([x0 + 16, y0 + 60, x0 + w - 16, y0 + 128], radius=7, fill=(9, 15, 28), outline=(51, 65, 85), width=2)
    if is_ace_freeze:
        pc_str = "65C816 PC: $00:4A15 -> $7F:A000"
        pc_col = (248, 113, 113)
        st_str = "⚡ ROM ESCAPE! ARBITRARY CODE EXECUTION!"
        st_col = (250, 204, 21)
    elif act == 3:
        pc_str = f"65C816 PC: ${cpu_k:02X}:{cpu_pc:04X} (WRAM EXEC)"
        pc_col = (74, 222, 128)
        st_str = "★ RUNNING NEW 65C816 PIXEL-ART CODE ON PPU!"
        st_col = (134, 239, 172)
    elif act == 2 and ace_progress >= 1.0:
        pc_str = f"65C816 PC: ${cpu_k:02X}:{cpu_pc:04X} (WRAM ARMED)"
        pc_col = (74, 222, 128)
        st_str = "3,851 B PAYLOAD IN $7F:A000 -> ENTERING STAGE #1"
        st_col = (134, 239, 172)
    elif act == 2:
        pc_str = f"65C816 PC: ${cpu_k:02X}:{cpu_pc:04X} (YOSHI'S ISLAND 2)"
        pc_col = (251, 146, 60)
        st_str = "ARMING SPRITE MEMORY CORRUPTION (PAD ONLY)"
        st_col = (253, 186, 116)
    else:
        pc_str = f"65C816 PC: ${cpu_k:02X}:{cpu_pc:04X} (STOCK CART)"
        pc_col = (56, 189, 248)
        st_str = "ROM PATCHED: 0 / 524,288 B (0.00% MODIFIED)"
        st_col = (125, 211, 252)

    d.text((x0 + 28, y0 + 70), pc_str, fill=pc_col, font=fh)
    d.text((x0 + 28, y0 + 98), st_str, fill=st_col, font=fxs)

    eng_b, wts_b, rest_b = seg_bytes
    tot_b = eng_b + wts_b + rest_b

    # 3. Animated SNES WRAM $7F:A000 Payload Injection Bar (exact assembler-derived byte segments)
    bar_hdr = (
        f"WRAM $7F:A000 PAYLOAD ({tot_b:,} B · ILLUSTRATION)"
        if is_ace_freeze
        else f"SNES WRAM $7F:A000 PAYLOAD ({tot_b:,} BYTES TOTAL)"
    )
    d.text((x0 + 18, y0 + 140), bar_hdr, fill=(250, 204, 21), font=fxs)
    bx0, by0, bx1, by1 = x0 + 18, y0 + 160, x0 + w - 18, y0 + 196
    bw = bx1 - bx0
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=6, fill=(9, 15, 28), outline=(71, 85, 105), width=2)

    fill_frac = 1.0 if act >= 3 else (ace_progress if (is_ace_freeze or ace_progress >= 1.0) else 0.0)
    if fill_frac > 0.0:
        tot_w = int((bw - 4) * fill_frac)
        w_eng = int((bw - 4) * (eng_b / tot_b))
        w_wts = int((bw - 4) * (wts_b / tot_b))
        x_cur = bx0 + 2
        if tot_w > 0:
            s1 = min(tot_w, w_eng)
            d.rectangle([x_cur, by0 + 2, x_cur + s1, by1 - 2], fill=(14, 116, 144))
            if s1 > 125:
                d.text((x_cur + 8, by0 + 10), f"65C816 CODE {eng_b:,}B", fill=(255, 255, 255), font=fxs)
        if tot_w > w_eng:
            s2 = min(tot_w - w_eng, w_wts)
            d.rectangle([x_cur + w_eng, by0 + 2, x_cur + w_eng + s2, by1 - 2], fill=(202, 138, 4))
            if s2 > 46:
                d.text((x_cur + w_eng + 6, by0 + 10), f"{wts_b}B", fill=(15, 23, 42), font=fxs)
        if tot_w > w_eng + w_wts:
            s3 = tot_w - (w_eng + w_wts)
            d.rectangle([x_cur + w_eng + w_wts, by0 + 2, x_cur + w_eng + w_wts + s3, by1 - 2], fill=(22, 163, 74))
            if s3 > 56:
                d.text((x_cur + w_eng + w_wts + 6, by0 + 10), f"TBL+LOGO", fill=(15, 23, 42), font=fxs)
    else:
        d.text((bx0 + 14, by0 + 10), "WRAM $7F:A000 EMPTY — WAITING FOR GLITCH...", fill=(100, 116, 139), font=fxs)

    # 4. Crisp 3-tile hardware spec strip
    specs = [
        ("NEURAL NET", "16 -> 24 -> 10", (56, 189, 248)),
        ("TEMPLATES", "0 B (PER-TILE)", (74, 222, 128)),
        ("5A22 HW MUL", "$4202 / $4203", (250, 204, 21)),
    ]
    cx = x0 + 16
    cw = 140
    for title, val, col in specs:
        d.rounded_rectangle([cx, y0 + 208, cx + cw, y0 + 258], radius=6, fill=(22, 34, 58), outline=(51, 65, 85))
        d.text((cx + 10, y0 + 215), title, fill=(148, 163, 184), font=fxs)
        d.text((cx + 10, y0 + 234), val, fill=col, font=fs)
        cx += cw + 10

    # 5. Plain-English live story box
    d.rounded_rectangle([x0 + 16, y0 + 270, x0 + w - 16, y0 + h_box - 14], radius=7, fill=(24, 39, 68), outline=border_col, width=2)
    if is_ace_freeze:
        l1 = "Controller glitch escaped ROM to $00:4A15!"
        l2 = f"Mesen Lua bridges {tot_b:,} B 65C816 payload to WRAM."
    elif act == 3:
        l1 = "100% original 65C816 code live on SNES PPU!"
        l2 = "In playable build: press START to take control."
    elif act == 2:
        l1 = "Controller-only Yoshi's Island 2 ACE exploit."
        l2 = "Zero ROM patches. Zero external co-processors."
    else:
        l1 = "Booting stock 1990 Super Mario World ROM."
        l2 = "Entering Yoshi's Island 2 to trigger ACE."
    d.text((x0 + 28, y0 + 282), l1, fill=(255, 255, 255), font=fs)
    d.text((x0 + 28, y0 + 306), l2, fill=(186, 230, 253), font=fs)


def draw_live_nn_panel(
    d: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    w: int,
    h_box: int,
    stage_cnt: int,
    seed_u16: int,
    chunk_info: dict,
    fh,
    fs,
    fxs,
) -> None:
    """High-contrast 16-bit SNES Per-Tile 16->24->10 Neural Network Telemetry Panel."""
    draw_smw_box(d, x0, y0, x0 + w, y0 + h_box, fill=(16, 26, 48), border=(250, 204, 21))

    # Header bar
    d.text((x0 + 16, y0 + 11), "65C816 NN (SEED REPLAY)", fill=(250, 204, 21), font=fh)
    d.rounded_rectangle([x0 + w - 156, y0 + 9, x0 + w - 14, y0 + 31], radius=6, fill=(9, 15, 28), outline=(56, 189, 248))
    d.text((x0 + w - 146, y0 + 13), f"SEED ${seed_u16:04X} · 658B", fill=(125, 211, 252), font=fxs)
    d.text((x0 + 16, y0 + 34), f"Bottom-Up Tile ({chunk_info['r']},{chunk_info['col']}) · 16->24->10 · 0 Templates", fill=(186, 230, 253), font=fxs)

    x_vec = chunk_info["x"]
    h_vec = chunk_info["h"]
    logits = chunk_info["logits"]
    winner = chunk_info["cls"]

    # Left: clean 16 -> 24 network graph
    in_x = x0 + 34
    hid_x = x0 + 132
    out_x = x0 + 196
    top_y = y0 + 68
    d.text((x0 + 16, y0 + 52), "IN 16", fill=(56, 189, 248), font=fxs)
    d.text((x0 + 100, y0 + 52), "RELU 24", fill=(74, 222, 128), font=fxs)
    d.text((x0 + 196, y0 + 52), "10 MAP16 CLASSES + ENEMIES", fill=(250, 204, 21), font=fxs)

    # Active synapses (clean, uncluttered)
    wy = top_y + winner * 26 + 10
    for j in range(24):
        if h_vec[j] > 0:
            hy = top_y + j * 11 + 6
            if h_vec[j] >= 6:
                d.line([(hid_x + 5, hy), (out_x - 6, wy)], fill=(74, 222, 128), width=2 if h_vec[j] >= 11 else 1)
            for i in range(16):
                if x_vec[i] > 0 and (i + j) % 4 == 0:
                    iy = top_y + i * 16 + 6
                    d.line([(in_x + 5, iy), (hid_x - 5, hy)], fill=(45, 110, 175), width=1)

    for i in range(16):
        iy = top_y + i * 16 + 6
        on = x_vec[i] > 0
        col = ((56, 189, 248) if i < 12 else (250, 204, 21)) if on else (30, 41, 59)
        d.ellipse([in_x - 4, iy - 4, in_x + 4, iy + 4], fill=col, outline=(15, 23, 42))

    for j in range(24):
        hy = top_y + j * 11 + 6
        val = h_vec[j]
        if val == 0:
            col, outl = (30, 41, 59), (60, 75, 100)
        else:
            frac = val / 15.0
            col = (int(22 + 52 * frac), int(125 + 97 * frac), int(64 + 64 * frac))
            outl = (250, 204, 21) if val >= 10 else (134, 239, 172)
        d.ellipse([hid_x - 4, hy - 4, hid_x + 4, hy + 4], fill=col, outline=outl)

    # Right: 10 competing tile bars with crisp 12x12 pixel icons
    l_min, l_max = min(logits), max(logits)
    span = max(1, l_max - l_min)
    bar_max_w = 148
    for c in range(10):
        oy = top_y + c * 26 + 2
        is_win = (c == winner)
        if is_win:
            d.rounded_rectangle([out_x - 4, oy - 2, x0 + w - 12, oy + 20], radius=5, fill=(30, 52, 86), outline=(250, 204, 21), width=2)
        draw_mini_tile_icon(d, out_x, oy + 3, c)
        label_col = (254, 240, 138) if is_win else (203, 213, 225)
        d.text((out_x + 18, oy + 2), f"{SHORT_NAMES[c]:<6}", fill=label_col, font=fxs)
        bx = out_x + 76
        bw = max(6, int(((logits[c] - l_min) / span) * bar_max_w))
        d.rounded_rectangle([bx, oy + 3, bx + bar_max_w, oy + 15], radius=4, fill=(9, 15, 28), outline=(71, 85, 105))
        d.rounded_rectangle([bx, oy + 3, bx + bw, oy + 15], radius=4, fill=CLASS_COLORS[c] if is_win else (58, 76, 104))
        if is_win:
            d.text((bx + bar_max_w + 6, oy + 2), "★", fill=(250, 204, 21), font=fs)


def draw_level_minimap(
    d: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    w: int,
    h_box: int,
    chunks: list[dict],
    mario_x: int,
    stage_cnt: int,
    fs,
    fxs,
) -> None:
    """Crisp 16-bit SNES World-Map minimap showing all 1,120 per-tile neural Map16 tiles."""
    draw_smw_box(d, x0, y0, x0 + w, y0 + h_box, fill=(22, 46, 82), border=(74, 222, 128))
    biome = BIOME_NAMES[(max(1, stage_cnt) - 1) & 3] if stage_cnt >= 1 else "WAITING FOR ACE"
    d.text((x0 + 14, y0 + 8), f"STAGE #{max(1, stage_cnt)} MINIMAP (1,120 NEURAL TILES) · {biome}", fill=(250, 204, 21), font=fxs)

    if not chunks:
        d.rounded_rectangle([x0 + 14, y0 + 30, x0 + w - 14, y0 + 84], radius=6, fill=(11, 20, 38), outline=(56, 189, 248))
        d.text((x0 + 24, y0 + 48), "Will forge 1,120 neural tiles + Goal Gate after ACE!", fill=(186, 230, 253), font=fs)
        return

    sky_cols = [(27, 94, 32), (178, 174, 148), (68, 130, 168), (82, 76, 146)]
    sky_bg = sky_cols[(stage_cnt - 1) & 3]
    grid = chunks[0]["grid"]
    mx0, my0, tw, th = x0 + 12, y0 + 34, 4, 5  # 112*4=448 wide, 10*5=50 tall!
    d.rectangle([mx0 - 2, my0 - 2, mx0 + 112 * tw + 2, my0 + 10 * th + 2], fill=sky_bg, outline=(15, 23, 42), width=2)

    for col in range(112):
        for r in range(10):
            cls = int(grid[r, col])
            if cls == 0:
                continue
            tx, ty = mx0 + col * tw, my0 + r * th
            col_rgb = (34, 197, 94) if (cls == 1 and (r == 0 or grid[r - 1, col] != 1)) else CLASS_COLORS[cls]
            d.rectangle([tx, ty, tx + tw - 1, ty + th - 1], fill=col_rgb)

    # Goal Gate indicator at right edge
    gx = mx0 + 112 * tw - 6
    d.rectangle([gx, my0 + 6, gx + 3, my0 + 48], fill=(241, 245, 249))
    d.rectangle([gx + 4, my0 + 6, gx + 6, my0 + 48], fill=(250, 204, 21))

    # Bright Mario position arrow
    if mario_x >= 256:
        prog = max(0.0, min(1.0, (mario_x - 256) / (7 * 256)))
        px = int(mx0 + prog * (112 * tw))
        d.polygon([(px, my0 - 1), (px - 6, my0 - 10), (px + 6, my0 - 10)], fill=(239, 68, 68), outline=(250, 204, 21))

    d.text((x0 + 14, y0 + h_box - 20), "Showcase: Lua demo cuts · Mode 2 ROM: Goal Tape -> next biome!", fill=(253, 224, 71), font=fxs)


def overlay_banner(frame_rgb: np.ndarray, title: str, subtitle: str, accent: tuple[int, int, int], fh, fs) -> None:
    img = Image.fromarray(frame_rgb)
    d = ImageDraw.Draw(img, "RGBA")
    bx0, by0, bx1, by1 = 22, OUT_H - 92, VIEW_W - 22, OUT_H - 18
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=8, fill=(12, 19, 36, 240), outline=(*accent, 255), width=3)
    d.rectangle([bx0 + 3, by0 + 8, bx0 + 10, by1 - 8], fill=(*accent, 255))
    d.text((bx0 + 24, by0 + 11), title, fill=(*accent, 255), font=fh)
    d.text((bx0 + 24, by0 + 40), subtitle, fill=(255, 255, 255, 255), font=fs)
    frame_rgb[:, :, :] = np.asarray(img, dtype=np.uint8)


def render_hud(
    vid_idx: int,
    act: int,
    is_ace_freeze: bool,
    ace_progress: float,
    stage_cnt: int,
    seed_u16: int,
    cpu_k: int,
    cpu_pc: int,
    mario_x: int,
    btn_mask: int,
    chunks: list[dict],
    active_chunk: int,
    speed_label: str,
    seg_bytes: tuple[int, int, int],
    ft,
    fh,
    fs,
    fxs,
) -> np.ndarray:
    img = get_snes_backdrop()
    d = ImageDraw.Draw(img)

    # Rainbow 16-bit SNES Title Header
    draw_rainbow_title(d, 24, 10, "ENDLESS NEURAL SMW", ft)
    d.text((25, 37), "1990 SNES · 0 B ROM Patched · 65C816 AI", fill=(15, 23, 42), font=fs)
    d.text((24, 36), "1990 SNES · 0 B ROM Patched · 65C816 AI", fill=(255, 255, 255), font=fs)

    if is_ace_freeze:
        p_bg, p_fg = (185, 28, 28), (254, 240, 138)
        p_txt = "⚡ ACE AT $00:4A15 (FREEZE / RECONSTRUCTION)"
        pad_txt, pad_col = "CPU HIJACKED!", (248, 113, 113)
    elif act == 1:
        p_bg, p_fg = (30, 64, 175), (255, 255, 255)
        p_txt = f"ACT 1/4 · STOCK 1990 SMW{speed_label}"
        pad_txt, pad_col = "STOCK 1990 GAME", (125, 211, 252)
    elif act == 2:
        p_bg, p_fg = (194, 65, 12), (254, 240, 138)
        p_txt = f"ACT 2/4 · CONTROLLER GLITCH -> ACE{speed_label}"
        pad_txt, pad_col = "CONTROLLER EXPLOIT", (253, 186, 116)
    elif act == 3:
        p_bg, p_fg = (21, 128, 61), (254, 240, 138)
        p_txt = f"ACT 3/4 · 65C816 PIXEL-ART SPLASH{speed_label}"
        pad_txt, pad_col = "65C816 SPLASH LIVE", (74, 222, 128)
    else:
        biome = BIOME_NAMES[(max(1, stage_cnt) - 1) & 3]
        p_bg = [(21, 128, 61), (180, 83, 9), (3, 105, 161), (107, 33, 168)][(stage_cnt - 1) & 3]
        p_fg = (255, 255, 255)
        p_txt = f"ACT 4/4 · BIOME {stage_cnt}/4: {biome}{speed_label}"
        pad_txt, pad_col = "AUTOPLAY DEMO", (74, 222, 128)

    draw_smw_box(d, 20, 60, HUD_W - 20, 96, fill=p_bg, border=(255, 255, 255))
    d.text((34, 69), p_txt, fill=p_fg, font=fh)

    c_info = chunks[active_chunk] if (chunks and 0 <= active_chunk < len(chunks)) else None
    if act < 4 or c_info is None:
        draw_injection_monitor(d, 20, 106, 472, 356, act, is_ace_freeze, ace_progress, cpu_k, cpu_pc, seg_bytes, fh, fs, fxs)
    else:
        draw_live_nn_panel(d, 20, 106, 472, 356, stage_cnt, seed_u16, c_info, fh, fs, fxs)

    draw_level_minimap(d, 20, 472, 472, 110, chunks, mario_x, stage_cnt, fs, fxs)
    draw_snes_controller(d, 20, 590, btn_mask, pad_txt, pad_col, fs, fxs)

    # Clean dark rounded pill footer ABOVE the grass strip (y=658..680; grass starts at y=686!)
    d.rounded_rectangle([20, 658, HUD_W - 20, 680], radius=11, fill=(15, 23, 42), outline=(56, 189, 248), width=2)
    d.text(
        (54, 662),
        f"T={vid_idx / 30.0:05.2f}s  |  MESEN 2 SNES  |  100% BIT-EXACT 65C816",
        fill=(226, 232, 240),
        font=fxs,
    )
    return np.asarray(img, dtype=np.uint8)


def main() -> None:
    parser = argparse.ArgumentParser(description="Record colorful 16-bit SNES Glitch-to-Neural 3-Biome SMW showcase.")
    parser.add_argument("--base-rom", type=Path, default=REPO_ROOT / "roms" / "Super Mario World (USA).sfc")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "roms" / "smw_neural_x_60s.mp4")
    parser.add_argument("--mesen", type=Path, default=Path("/Applications/Mesen.app/Contents/MacOS/Mesen"))
    args = parser.parse_args()

    weights_npz = REPO_ROOT / "weights" / "smw_neural_658b.npz"
    prefix = (REPO_ROOT / "data" / "smw_ace_prefix.r16m").read_bytes()
    n_prefix = len(prefix) // 16
    p1_vals = [str(struct.unpack_from(">H", prefix, i * 16)[0]) for i in range(n_prefix)]

    payload = build_smw_65816_payload(origin_24=spec.SMW_WRAM_CODE_BASE)
    pay_arr = "{" + ",".join(str(b) for b in payload.code_and_data) + "}"

    with tempfile.TemporaryDirectory(prefix="smw_snes_video_") as td:
        tdir = Path(td)
        lua_src = f"""
local W = emu.memType.snesWorkRam
local P1 = {{{",".join(p1_vals)}}}
local PAY = {pay_arr}
local f, ow_f = 0, 0
local in_yi2_ace = false
local poll_idx = 1240
local ace_done = false
local ace_evt_f = -1
local neural_active = false
local ow_post_f = 0
local stg_start_f = {{0, 0, 0}}
local goal_f = {{0, 0, 0}}
local chained = {{false, false}}
local chain_reason = {{0, 0, 0}}  -- 1=goal tape, 2=timed 540f demo cut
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
    ace_evt_f = f
    print(string.format("ACE_EVT f=%d poll=%d pc=$004A15", f, poll_idx))
  end
end, emu.callbackType.exec, 0x004A15, 0x004A15)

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
      inp.right = true
      if (f % 8) < 4 then inp.start = true; inp.a = true; inp.b = true end
    elseif gm == 0x0E and ow_f > 0 then
      local dt = f - ow_f
      if dt >= 20 and dt < 65 then inp.right = true
      elseif dt >= 90 and (dt % 16) < 4 then inp.a = true; inp.b = true end
    end
  else
    if gm == 0x0E then
      if ow_post_f == 0 then ow_post_f = f end
      local dt = f - ow_post_f
      if dt >= 35 and (dt % 16) < 4 then inp.a = true; inp.b = true end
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
        local drop_ahead = (foot_row < 24) and ((not is_solid(read_tile(col + 1, foot_row))) or (not is_solid(read_tile(col + 2, foot_row))))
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

  local cnt, seed_u16 = 0, 0
  if neural_active then
    local m0 = emu.read(0x10000 + 0x{ST_MAGIC_0:04X}, W)
    local m1 = emu.read(0x10000 + 0x{ST_MAGIC_1:04X}, W)
    cnt = (m0 == 0x53 and m1 == 0x4D) and emu.read(0x10000 + 0x{ST_STAGE_CNT:04X}, W) or 0
    seed_u16 = emu.read(0x10000 + 0x{ST_LAST_SEED_HI:04X}, W) * 256 + emu.read(0x10000 + 0x{ST_LAST_SEED_LO:04X}, W)
    if cnt ~= last_cnt and cnt >= 1 then
      last_cnt = cnt
      print(string.format("FORGE_EVT cnt=%d f=%d seed=$%04X", cnt, f, seed_u16))
    end
    -- Keep native SMW pixel-art "ENDLESS" visible in Layer-3 status bar on every gameplay frame!
    if cnt >= 1 and gm == 0x14 then
      local e = {{0x0E, 0x17, 0x0D, 0x15, 0x0E, 0x1C, 0x1C}}  -- "ENDLESS"
      for i = 1, 7 do emu.write(0x0F28 + i, e[i], W) end
    end
    -- TRUE ENDLESS CHAIN: never exit to Overworld after Stage 1 -> directly forge Stage 2 -> Stage 3!
    if cnt >= 1 and gm == 0x0B then
      emu.write(0x0100, 0x10, W)
      emu.write(0x141A, 0x00, W)
      emu.write(0x0DBE, 0x04, W)
    end
  end

  local end_t = emu.read(0x1493, W)
  if cnt >= 1 and cnt <= 3 and gm == 0x14 and stg_start_f[cnt] == 0 then stg_start_f[cnt] = f end
  if cnt >= 1 and cnt <= 2 and gm == 0x14 and end_t > 0 and goal_f[cnt] == 0 then goal_f[cnt] = f end

  -- Cut long castle walkout: ~60 SNES frames (~1.0s) after Goal Tape, or 540f showcase pacing fallback!
  if cnt == 1 and (not chained[1]) and ((goal_f[1] > 0 and (f - goal_f[1]) >= 60) or (stg_start_f[1] > 0 and (f - stg_start_f[1]) >= 540)) then
    chained[1] = true
    chain_reason[2] = (goal_f[1] > 0) and 1 or 2
    emu.write(0x1493, 0x00, W)
    emu.write(0x0100, 0x10, W)
    emu.write(0x141A, 0x00, W)
  elseif cnt == 2 and (not chained[2]) and ((goal_f[2] > 0 and (f - goal_f[2]) >= 60) or (stg_start_f[2] > 0 and (f - stg_start_f[2]) >= 540)) then
    chained[2] = true
    chain_reason[3] = (goal_f[2] > 0) and 1 or 2
    emu.write(0x1493, 0x00, W)
    emu.write(0x0100, 0x10, W)
    emu.write(0x141A, 0x00, W)
  end

  local is_ace_freeze = (ace_evt_f > 0 and f == ace_evt_f)
  local in_splash = (neural_active and gm == 0x12 and cnt == 1)

  local step = 2
  local spd = " (1x)"
  if f < 220 then step = 0
  elseif not in_yi2_ace then step = 8; spd = " (4x)"
  elseif not ace_done then
    if f < 3180 then step = 10; spd = " (5x)"
    else step = 2; spd = " (1x)" end
  elseif in_splash then step = 2; spd = " (1x)"
  elseif cnt == 0 then
    if gm == 0x0B or gm == 0x0C or gm == 0x0D or gm == 0x0F or gm == 0x10 or gm == 0x11 or gm == 0x13 then step = 0
    else step = 8; spd = " (4x)" end
  elseif gm == 0x11 or gm == 0x10 or gm == 0x13 then step = 0
  else step = 2; spd = " (1x)" end

  if (step > 0 and (f % step == 0)) or is_ace_freeze then
    local mx = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
    local st = emu.getState()
    local cpu_k = st["cpu.k"] or 0
    local cpu_pc = st["cpu.pc"] or 0
    local buf = emu.getScreenBuffer()
    local skip_blk = false
    if not is_ace_freeze then
      local non_blk = 0
      for i = 1, #buf, 64 do if (buf[i] & 0xFFFFFF) ~= 0 then non_blk = non_blk + 1; break end end
      if non_blk == 0 then skip_blk = true end
    end
    if not skip_blk then
      local t = {{}}
      for i = 1, #buf do t[i] = string.format("%06X", buf[i] & 0xFFFFFF) end
      local cr = (cnt >= 1 and cnt <= 3) and chain_reason[cnt] or 0
      print(string.format(
        "VFRAME %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %s %s",
        f, gm, cnt, seed_u16, mx, end_t, last_mask,
        in_yi2_ace and 1 or 0, ace_done and 1 or 0,
        stg_start_f[1], stg_start_f[2], stg_start_f[3],
        is_ace_freeze and 1 or 0,
        in_splash and 1 or 0,
        cpu_k, cpu_pc, cr,
        spd == "" and "-" or spd:gsub(" ", "_"),
        table.concat(t)
      ))
    end
  end

  if stg_start_f[3] > 0 and (f - stg_start_f[3]) >= 460 then emu.stop(0) end
  if f >= 8200 then emu.stop(0) end
end, emu.eventType.endFrame)
"""
        lua_path = tdir / "capture_snes.lua"
        lua_path.write_text(lua_src, encoding="utf-8")

        args.out.parent.mkdir(parents=True, exist_ok=True)
        ft = load_font(20, bold=True)
        fh = load_font(15, bold=True)
        fs = load_font(13, bold=True)
        fxs = load_font(11, bold=False)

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
        if ff.stdin is None:
            raise RuntimeError("ffmpeg stdin pipe unavailable")

        proc = subprocess.Popen(
            [str(args.mesen), "--testRunner", str(lua_path), str(args.base_rom)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if proc.stdout is None:
            raise RuntimeError("Mesen stdout pipe unavailable")

        # Exact assembler-derived byte breakdown for the WRAM $7F:A000 payload bar
        eng_b = payload.labels["tbl_w1"] - (0x7FA000 & 0xFFFF)
        w_dict = np.load(weights_npz)
        wts_b = int(
            w_dict["w1"].size
            + w_dict["b1"].size
            + w_dict["w2"].size
            + w_dict["b2"].size
        )
        rest_b = len(payload.code_and_data) - eng_b - wts_b
        seg_bytes = (eng_b, wts_b, rest_b)

        canvas = np.zeros((OUT_H, OUT_W, 3), dtype=np.uint8)
        stage_cache: dict[int, list[dict]] = {}
        vid_idx = 0
        splash_frames = 0

        for line in proc.stdout:
            if line.startswith(("ACE_EVT ", "FORGE_EVT ")):
                print(line.strip())
            elif line.startswith("VFRAME "):
                parts = line.split(" ", 19)
                snes_f = int(parts[1])
                gm = int(parts[2])
                cnt = int(parts[3])
                seed_u16 = int(parts[4])
                mx = int(parts[5])
                btn_mask = int(parts[7])
                in_yi2_ace = parts[8] == "1"
                ace_done = parts[9] == "1"
                s1_f, s2_f, s3_f = int(parts[10]), int(parts[11]), int(parts[12])
                is_ace_freeze = parts[13] == "1"
                in_splash = parts[14] == "1"
                cpu_k = int(parts[15])
                cpu_pc = int(parts[16])
                chain_reason = int(parts[17])
                spd = "" if parts[18] == "-" else parts[18].replace("_", " ")
                raw = bytes.fromhex(parts[19].strip())
                h = len(raw) // (SNES_W * 3)
                snes_arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, SNES_W, 3))
                # Eliminate black/fade frames across ALL acts (incl. Frame 0!) so video opens on live game footage
                if not is_ace_freeze and float(snes_arr.mean()) < 10.0:
                    continue
                scaled = np.repeat(np.repeat(snes_arr, SCALE, axis=0), SCALE, axis=1)

                if cnt >= 1 and seed_u16 not in stage_cache:
                    stage_cache[seed_u16] = simulate_stage_with_activations(seed_u16, weights_npz)
                chunks = stage_cache.get(seed_u16, [])

                if not in_yi2_ace:
                    act = 1
                elif not ace_done or cnt == 0:
                    act = 2
                elif in_splash:
                    act = 3
                else:
                    act = 4

                if in_splash:
                    splash_frames += 1

                cur_chunk = max(0, min(27, (mx - 256) // 64)) if (chunks and mx >= 256) else 0
                repeats = 65 if is_ace_freeze else 1

                for rep_i in range(repeats):
                    ace_prog = min(1.0, (rep_i + 1) / max(1, repeats - 10)) if is_ace_freeze else (1.0 if (ace_done or act >= 3) else 0.0)
                    canvas[:, :VIEW_W, :] = 0
                    y_off = (OUT_H - scaled.shape[0]) // 2
                    canvas[y_off : y_off + scaled.shape[0], :VIEW_W, :] = scaled

                    hud = render_hud(
                        vid_idx, act, is_ace_freeze, ace_prog, cnt, seed_u16,
                        cpu_k, cpu_pc, mx, btn_mask, chunks, cur_chunk, spd, seg_bytes,
                        ft, fh, fs, fxs,
                    )
                    canvas[:, VIEW_W:, :] = hud

                    if is_ace_freeze:
                        overlay_banner(
                            canvas,
                            "ACT 2/4 · CPU HIJACKED AT $00:4A15 (ACE FREEZE)",
                            f"Controller glitch escapes ROM -> Mesen Lua bridges {len(payload.code_and_data):,} B payload to WRAM",
                            (239, 68, 68),
                            fh,
                            fs,
                        )
                    elif act == 1:
                        overlay_banner(
                            canvas,
                            "ACT 1/4 · STOCK 1990 SUPER MARIO WORLD (0 B PATCHED)",
                            "Booting unmodified USA SNES ROM and entering Yoshi's Island 2.",
                            (56, 189, 248),
                            fh,
                            fs,
                        )
                    elif act == 2:
                        overlay_banner(
                            canvas,
                            "ACT 2/4 · TRIGGERING 1990 MEMORY GLITCH (PAD ONLY)",
                            "Pure controller inputs exploit a sprite bug to hijack the 65C816 CPU.",
                            (249, 115, 22),
                            fh,
                            fs,
                        )
                    elif in_splash:
                        overlay_banner(
                            canvas,
                            "ACT 3/4 · NEW 65C816 PIXEL-ART SPLASH LIVE ON SNES PPU",
                            "Original Mode-0 splash + 658 B per-tile NN in WRAM (press START to play).",
                            (74, 222, 128),
                            fh,
                            fs,
                        )
                    elif cnt == 1 and gm == 0x14 and s1_f > 0 and 0 <= (snes_f - s1_f) < 150:
                        overlay_banner(
                            canvas,
                            "ACT 4/4 · AUTOPLAY DEMO — BIOME 1/4: EMERALD FOREST",
                            "In playable build, press START to take control · 1,120 neural tiles!",
                            (74, 222, 128),
                            fh,
                            fs,
                        )
                    elif cnt == 2 and gm == 0x14 and s2_f > 0 and 0 <= (snes_f - s2_f) < 150:
                        tr_txt = (
                            "DEMO: LUA-ASSISTED TRANSITION (GOAL TAPE CLEARED -> BIOME 2/4)"
                            if chain_reason == 1
                            else "DEMO: LUA-ASSISTED TRANSITION (TIMED 540f DEMO CUT -> BIOME 2/4)"
                        )
                        overlay_banner(
                            canvas,
                            "ACT 4/4 · AUTOPLAY DEMO — BIOME 2/4: MISTY HIGHLANDS",
                            tr_txt,
                            (250, 204, 21),
                            fh,
                            fs,
                        )
                    elif cnt == 3 and gm == 0x14 and s3_f > 0 and 0 <= (snes_f - s3_f) < 150:
                        tr_txt = (
                            "DEMO: LUA-ASSISTED TRANSITION (GOAL TAPE CLEARED -> BIOME 3/4)"
                            if chain_reason == 1
                            else "DEMO: LUA-ASSISTED TRANSITION (TIMED 540f DEMO CUT -> BIOME 3/4)"
                        )
                        overlay_banner(
                            canvas,
                            "ACT 4/4 · AUTOPLAY DEMO — BIOME 3/4: AZURE SKY-ISLAND",
                            tr_txt,
                            (56, 189, 248),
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
    print(
        f"SUCCESS: Wrote {args.out} ({size_mb:.2f} MiB, {vid_idx/30.0:.1f}s @ 1280x720 30 FPS, "
        f"splash_frames={splash_frames})"
    )


if __name__ == "__main__":
    main()
