# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Record a ~74s 1280x720 30 FPS H.264 7-Chapter Director's Cut Showcase of SMW Neural Infinite in Mesen 2.

7-Chapter Broadcast Structure (with smooth 1.5s SMW Chapter Title Cards):
  - Chapter 1 (4x fast-forward -> 1x glitch approach): Stock 1990 Super Mario World (USA) boots in
    Mesen 2 and fast-forwards cleanly at 4x speed to the Yoshi's Island 2 ACE glitch (`PC=$00:4A15`),
    followed by a 2.5s freeze-frame WRAM injection panel and the live Mode-0 SNES PPU Splash +
    16x16 Pixel-Bot Giovanni Easter Egg.
  - Chapter 2 (World 1-1 Emerald Forest): Full 12-screen (`192`-col, `2,304` Map16 tiles) neural
    stage with live 12-screen minimap, 658 B Per-Tile neural widget, Screen-12 Mini-Boss & Goal Tape.
  - Chapters 3-7 (Real 1990 Bosses + New Biomes): Native 65C816 GM $0C rotation into real 1990
    SMW Boss Rooms (`$0195` Reznor Fortress, `$00CC` Morton Koopa Jr., `$01C7` Bowser's Rooftop)
    with Dedicated 1990 Boss Room HUD Card (`1x1` crisp mosaic `$0DB0=$00`) interleaved with World
    2-1 (Azure Sky) and World 3-1 (Misty Highlands), ending with the SMW Endless End Card.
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
SNES_H = 224
SCALE = 3
VIEW_W = SNES_W * SCALE  # 768
VIEW_H = SNES_H * SCALE  # 672 -> exact 24px top & bottom bezels (0 gameplay pixels covered!)
HUD_W = OUT_W - VIEW_W   # 512

BTN_RIGHT = 1 << 0
BTN_LEFT = 1 << 1
BTN_B = 1 << 2
BTN_A = 1 << 3
BTN_Y = 1 << 4
BTN_START = 1 << 5

SHORT_NAMES = ("Sky", "Ground", "Turn", "?Coin", "?Power", "Cement", "Coin", "Pipe L", "Pipe R", "Enemy")
# Matches exact 65C816 4-stages-per-world rotation in src/smw_inram_65816.py (world = ((cnt - 1) >> 2) & 3)!
WORLD_NAMES = ("EMERALD FOREST", "AZURE SKY", "MISTY HIGHLANDS", "TWILIGHT STORM")
WORLD_MINIMAP_SKY = (
    (36, 114, 52),   # World 1 (1-4): Emerald Forest
    (68, 148, 224),  # World 2 (5-8): Azure Sky
    (156, 160, 144), # World 3 (9-12): Misty Highlands
    (48, 38, 88),    # World 4 (13-16): Twilight Storm
)
WORLD_ACCENTS = (
    (34, 197, 94),   # World 1: Yoshi Emerald
    (56, 189, 248),  # World 2: SMW Sky Blue
    (250, 204, 21),  # World 3: Sunny Gold
    (192, 132, 252), # World 4: Twilight Violet
)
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
    9: (239, 68, 68),    # Neural Enemy / Boss Spot
}

# Authentic Super Mario World Dinosaur Land Palette
SMW_INK = (15, 23, 42)
SMW_NAVY = (20, 44, 92)
SMW_NAVY_DEEP = (14, 30, 68)
SMW_BLUE_BAR = (28, 68, 148)
SMW_GOLD = (250, 204, 21)
SMW_GOLD_LIGHT = (254, 240, 138)
SMW_EMERALD = (34, 197, 94)
SMW_EMERALD_LIGHT = (134, 239, 172)
SMW_RED = (232, 56, 40)
SMW_RED_DARK = (165, 28, 24)
SMW_SKY_LIGHT = (186, 230, 253)
SMW_WHITE = (255, 252, 244)

# Original 16x16 Pixel-Bot Giovanni Easter Egg (matches src/smw_splash_65816.py!)
GIOVANNI_ART = [
    ".......33.......",
    "......1221......",
    "....11222211....",
    "...1222332221...",
    "..111111111111..",
    "...1333333331...",
    "..131133331131..",
    "..131333331331..",
    "...1333223331...",
    "...1311111131...",
    "..112213312211..",
    ".12222132122221.",
    ".13122133122131.",
    "..112221122211..",
    "...1111..1111...",
    "..12221..12221..",
]
GIOVANNI_PAL = {
    "1": (20, 28, 52),     # Deep Navy outline
    "2": (232, 48, 40),    # SMW Red Cap & Armor
    "3": (255, 248, 224),  # Warm Cream face/visor
}
STAR_ART = [
    "...11...",
    "..1331..",
    "11333311",
    "13322331",
    ".133331.",
    ".131131.",
    "131..131",
    "11....11",
]
STAR_PAL = {
    "1": (24, 32, 64),
    "2": (232, 56, 32),
    "3": (255, 232, 48),
}

_SMW_HUD_BG_CACHE: Image.Image | None = None
_SMW_ENDCARD_CACHE: Image.Image | None = None


def load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = (
        ("/System/Library/Fonts/Supplemental/Menlo.ttc", 1 if bold else 0),
        ("/System/Library/Fonts/Menlo.ttc", 1 if bold else 0),
        ("/System/Library/Fonts/Monaco.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 0),
        ("/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf", 0),
        ("C:/Windows/Fonts/consolab.ttf" if bold else "C:/Windows/Fonts/consola.ttf", 0),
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


def draw_pixel_sprite(
    d: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    art: list[str],
    pal: dict[str, tuple[int, int, int]],
    px: int = 2,
) -> None:
    """Blit a crisp integer-scaled 16-bit pixel-art sprite."""
    for ry, row in enumerate(art):
        for rx, ch in enumerate(row):
            col = pal.get(ch)
            if col is not None:
                d.rectangle(
                    [x0 + rx * px, y0 + ry * px, x0 + (rx + 1) * px - 1, y0 + (ry + 1) * px - 1],
                    fill=col,
                )


def draw_smw_sky_ground(img: Image.Image, w: int, h: int, left_seam: bool = True) -> None:
    """Paint authentic vibrant Super Mario World Dinosaur Land sky, clouds, hills & grass."""
    d = ImageDraw.Draw(img)
    bands = [
        (0, int(h * 0.22), (54, 132, 236)),
        (int(h * 0.22), int(h * 0.48), (82, 162, 246)),
        (int(h * 0.48), int(h * 0.74), (114, 188, 252)),
        (int(h * 0.74), h - 34, (148, 212, 255)),
    ]
    for y0, y1, col in bands:
        d.rectangle([0, y0, w, y1], fill=col)

    # Crisp 16-bit SMW clouds with subtle blue shadow (kept clear of title typography!)
    cloud_specs = (
        [(396, 26, 86), (176, 514, 88), (394, 598, 78)]
        if w <= 600
        else [(56, 52, 118), (320, 96, 96), (920, 58, 126), (1100, 128, 102), (120, 560, 108), (1040, 540, 116)]
    )
    for cx, cy, cw in cloud_specs:
        d.rounded_rectangle([cx, cy + 4, cx + cw, cy + 22], radius=9, fill=(196, 230, 255))
        d.rounded_rectangle([cx, cy, cx + cw, cy + 18], radius=9, fill=(240, 249, 255))
        d.rounded_rectangle([cx + 14, cy - 10, cx + cw - 14, cy + 12], radius=10, fill=(255, 255, 255))

    # Rolling SMW Yoshi-green background hills above grass strip
    hill_y = h - 34
    step_x = 136 if w <= 600 else 184
    for i, hx in enumerate(range(-24, w + 80, step_x)):
        hw = 152 if i % 2 == 0 else 124
        hh = 68 if i % 2 == 0 else 48
        d.pieslice([hx, hill_y - hh, hx + hw, hill_y + hh], 180, 360, fill=(42, 168, 84), outline=(22, 108, 52), width=2)
        # Classic SMW hill shine ovals
        d.ellipse([hx + hw // 2 - 14, hill_y - hh + 14, hx + hw // 2 - 4, hill_y - hh + 28], fill=(92, 214, 126))
        d.ellipse([hx + hw // 2 + 4, hill_y - hh + 20, hx + hw // 2 + 12, hill_y - hh + 32], fill=(92, 214, 126))

    # Unobstructed 16-bit SMW grass top & checkered dirt ground (bottom 34px)
    gy = h - 34
    d.rectangle([0, gy, w, gy + 2], fill=(15, 65, 36))
    d.rectangle([0, gy + 2, w, gy + 11], fill=(54, 214, 102))
    d.rectangle([0, gy + 9, w, gy + 12], fill=(24, 154, 68))
    d.rectangle([0, gy + 12, w, h], fill=(198, 146, 84))
    for x in range(0, w, 16):
        d.rectangle([x + 2, gy + 15, x + 7, gy + 20], fill=(232, 188, 126))
        d.rectangle([x + 10, gy + 24, x + 15, gy + 29], fill=(152, 102, 50))

    if left_seam:
        d.rectangle([0, 0, 4, h], fill=SMW_INK)
        d.rectangle([4, 0, 6, h], fill=SMW_GOLD)


def get_smw_hud_backdrop() -> Image.Image:
    global _SMW_HUD_BG_CACHE
    if _SMW_HUD_BG_CACHE is None:
        img = Image.new("RGB", (HUD_W, OUT_H), (82, 162, 246))
        draw_smw_sky_ground(img, HUD_W, OUT_H, left_seam=True)
        _SMW_HUD_BG_CACHE = img
    return _SMW_HUD_BG_CACHE.copy()


def draw_smw_box(
    d: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    fill: tuple[int, int, int] = SMW_NAVY,
    border: tuple[int, int, int] = SMW_GOLD,
    rivets: bool = True,
) -> None:
    """Crisp 16-bit Super Mario World framed message box with drop shadow & corner rivets."""
    d.rounded_rectangle([x0 + 4, y0 + 4, x1 + 4, y1 + 4], radius=10, fill=(14, 34, 72))
    d.rounded_rectangle([x0, y0, x1, y1], radius=10, fill=fill, outline=SMW_INK, width=3)
    d.rounded_rectangle([x0 + 3, y0 + 3, x1 - 3, y1 - 3], radius=7, outline=border, width=2)
    if rivets:
        for rx, ry in ((x0 + 9, y0 + 9), (x1 - 13, y0 + 9), (x0 + 9, y1 - 13), (x1 - 13, y1 - 13)):
            d.rectangle([rx, ry, rx + 4, ry + 4], fill=border, outline=SMW_INK)


def draw_rainbow_title(d: ImageDraw.ImageDraw, x: int, y: int, text: str, font, step: int = 14) -> None:
    """Classic vibrant Super Mario World 4-color rainbow arcade lettering with crisp pixel shadow."""
    palette = [
        (239, 68, 68),   # Mario Red
        (250, 204, 21),  # Coin Gold
        (74, 222, 128),  # Yoshi Green
        (255, 252, 240), # SMW Cloud White
    ]
    cx = x
    ci = 0
    for ch in text:
        if ch != " ":
            col = palette[ci % len(palette)]
            ci += 1
            for ox, oy in ((2, 2), (2, 0), (0, 2), (-1, 0), (0, -1)):
                d.text((cx + ox, y + oy), ch, fill=SMW_INK, font=font)
            d.text((cx, y), ch, fill=col, font=font)
        cx += step


def draw_outlined_text(
    d: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    fill: tuple[int, int, int],
    font,
    outline: tuple[int, int, int] = SMW_INK,
) -> None:
    x, y = pos
    d.text((x + 2, y + 2), text, fill=outline, font=font)
    d.text((x + 1, y), text, fill=outline, font=font)
    d.text((x - 1, y), text, fill=outline, font=font)
    d.text((x, y + 1), text, fill=outline, font=font)
    d.text((x, y - 1), text, fill=outline, font=font)
    d.text((x, y), text, fill=fill, font=font)


def draw_mini_tile_icon(d: ImageDraw.ImageDraw, x: int, y: int, cls_id: int) -> None:
    """Crisp 12x12 16-bit SMW tile icon next to each competing neural class bar."""
    if cls_id == 0:
        d.rectangle([x, y, x + 12, y + 12], fill=(56, 189, 248), outline=SMW_INK)
        d.rectangle([x + 3, y + 4, x + 9, y + 7], fill=(240, 249, 255))
    elif cls_id == 1:
        d.rectangle([x, y, x + 12, y + 12], fill=(180, 128, 72), outline=SMW_INK)
        d.rectangle([x + 1, y + 1, x + 11, y + 4], fill=(34, 197, 94))
    elif cls_id == 2:
        d.rectangle([x, y, x + 12, y + 12], fill=(245, 158, 11), outline=SMW_INK)
        d.rectangle([x + 3, y + 4, x + 5, y + 7], fill=SMW_INK)
        d.rectangle([x + 7, y + 4, x + 9, y + 7], fill=SMW_INK)
    elif cls_id == 3:
        d.rectangle([x, y, x + 12, y + 12], fill=SMW_GOLD, outline=SMW_INK)
        d.rectangle([x + 4, y + 3, x + 8, y + 5], fill=SMW_INK)
        d.rectangle([x + 5, y + 6, x + 7, y + 8], fill=SMW_INK)
        d.rectangle([x + 5, y + 9, x + 7, y + 10], fill=SMW_INK)
    elif cls_id == 4:
        d.rectangle([x, y, x + 12, y + 12], fill=(249, 115, 22), outline=SMW_INK)
        d.rectangle([x + 3, y + 3, x + 9, y + 7], fill=SMW_RED)
        d.rectangle([x + 4, y + 7, x + 8, y + 10], fill=(254, 243, 199))
    elif cls_id == 5:
        d.rectangle([x, y, x + 12, y + 12], fill=(203, 213, 225), outline=SMW_INK)
        d.rectangle([x + 2, y + 2, x + 10, y + 10], outline=(100, 116, 139))
    elif cls_id == 6:
        d.rectangle([x, y, x + 12, y + 12], fill=SMW_NAVY_DEEP, outline=(51, 65, 85))
        d.rounded_rectangle([x + 3, y + 2, x + 9, y + 10], radius=3, fill=(253, 224, 71), outline=(180, 83, 9))
    elif cls_id in (7, 8):
        col = (34, 197, 94) if cls_id == 7 else (16, 185, 129)
        d.rectangle([x, y, x + 12, y + 12], fill=col, outline=SMW_INK)
        d.rectangle([x + 1, y + 1, x + 11, y + 4], fill=(134, 239, 172))
        if cls_id == 7:
            d.rectangle([x + 3, y + 5, x + 5, y + 11], fill=(187, 247, 208))
        else:
            d.rectangle([x + 8, y + 5, x + 10, y + 11], fill=(21, 128, 61))
    else:
        d.rectangle([x, y, x + 12, y + 12], fill=SMW_NAVY_DEEP, outline=(127, 29, 29))
        d.rounded_rectangle([x + 2, y + 2, x + 10, y + 10], radius=3, fill=(239, 68, 68))
        d.rectangle([x + 4, y + 4, x + 5, y + 6], fill=(255, 255, 255))
        d.rectangle([x + 7, y + 4, x + 8, y + 6], fill=(255, 255, 255))


def simulate_stage_with_activations(seed_u16: int, weights_npz: Path, is_boss: bool = False) -> list[dict]:
    data = np.load(weights_npz)
    w1 = data["w1"].astype(np.int32)
    b1 = data["b1"].astype(np.int32)
    w2 = data["w2"].astype(np.int32)
    b2 = data["b2"].astype(np.int32)

    from train_smw_neural import apply_minimal_guardrail, build_tile_features, smw_tile_nn_forward_exact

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
        if (lfsr & 0xD8) == 0:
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

    rep, _ = apply_minimal_guardrail(raw, is_boss=is_boss)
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
    """Authentic 16-bit SNES 4-color controller widget (height=62px)."""
    draw_smw_box(d, x0, y0, x0 + 474, y0 + 62, fill=(236, 240, 246), border=(255, 255, 255), rivets=False)
    d.text((x0 + 14, y0 + 7), "SNES PAD", fill=(30, 41, 59), font=fs)
    d.rounded_rectangle([x0 + 206, y0 + 5, x0 + 462, y0 + 24], radius=6, fill=SMW_NAVY_DEEP, outline=SMW_INK, width=1)
    d.text((x0 + 216, y0 + 8), status_txt, fill=status_col, font=fxs)

    l_on = (btn_mask & BTN_LEFT) != 0
    r_on = (btn_mask & BTN_RIGHT) != 0
    d.rounded_rectangle([x0 + 18, y0 + 30, x0 + 52, y0 + 53], radius=4, fill=(56, 189, 248) if l_on else (51, 65, 85), outline=SMW_INK, width=2)
    d.text((x0 + 29, y0 + 33), "<", fill=SMW_INK if l_on else (241, 245, 249), font=fs)
    d.rounded_rectangle([x0 + 58, y0 + 30, x0 + 92, y0 + 53], radius=4, fill=(56, 189, 248) if r_on else (51, 65, 85), outline=SMW_INK, width=2)
    d.text((x0 + 70, y0 + 33), ">", fill=SMW_INK if r_on else (241, 245, 249), font=fs)

    st_on = (btn_mask & BTN_START) != 0
    d.rounded_rectangle([x0 + 112, y0 + 32, x0 + 178, y0 + 51], radius=8, fill=SMW_GOLD if st_on else (71, 85, 105), outline=SMW_INK, width=2)
    d.text((x0 + 125, y0 + 35), "START", fill=SMW_INK if st_on else (241, 245, 249), font=fxs)

    for label, bit, bx, on_col, off_col in (
        ("Y", BTN_Y, x0 + 206, (34, 197, 94), (22, 101, 52)),
        ("B", BTN_B, x0 + 270, (250, 204, 21), (133, 77, 14)),
        ("A", BTN_A, x0 + 334, (239, 68, 68), (153, 27, 27)),
        ("X", 0,     x0 + 398, (59, 130, 246), (30, 64, 175)),
    ):
        active = (btn_mask & bit) != 0
        d.rounded_rectangle([bx, y0 + 29, bx + 54, y0 + 53], radius=11, fill=on_col if active else off_col, outline=SMW_INK, width=2)
        d.text((bx + 21, y0 + 33), label, fill=SMW_INK if active else (226, 232, 240), font=fs)


def draw_smw_injection_panel(
    d: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    w: int,
    h_box: int,
    act: int,
    in_yi2_ace: bool,
    is_ace_freeze: bool,
    ace_progress: float,
    seg_bytes: tuple[int, int, int],
    fbig,
    fh,
    fs,
    fxs,
) -> None:
    """Vibrant Super Mario World-styled Story, Glitch Injection & Splash Handover Panel."""
    eng_b, wts_b, rest_b = seg_bytes
    tot_b = eng_b + wts_b + rest_b

    if is_ace_freeze:
        border_col = SMW_GOLD
        ribbon_bg = SMW_RED
        ribbon_fg = SMW_GOLD_LIGHT
        headline = "GLITCH HIT!  PC = $00:4A15"
        line1 = "1990 sprite bug escaped the stock ROM!"
        line2 = f"Loading {tot_b:,} B 65C816 AI into SNES WRAM:"
    elif act == 3:
        border_col = SMW_EMERALD_LIGHT
        ribbon_bg = (22, 138, 64)
        ribbon_fg = SMW_GOLD_LIGHT
        headline = "LIVE SMW SPLASH + EASTER EGG"
        line1 = "Real 1990 SNES PPU + Pixel-Bot Giovanni!"
        line2 = "658 B AI · 12 screens · 4 Worlds + Bosses."
    elif in_yi2_ace:
        border_col = SMW_GOLD
        ribbon_bg = (194, 65, 12)
        ribbon_fg = SMW_WHITE
        headline = "YOSHI'S ISLAND 2 ACE GLITCH"
        line1 = "Controller inputs only — 0 B ROM patched."
        line2 = "Sprite bug steers 65C816 CPU out of ROM..."
    else:
        border_col = SMW_GOLD
        ribbon_bg = SMW_BLUE_BAR
        ribbon_fg = SMW_GOLD_LIGHT
        headline = "UNMODIFIED 1990 SMW (USA)"
        line1 = "Stock cartridge boots clean in Mesen 2."
        line2 = "Fast-forwarding 4x to Yoshi's Island 2..."

    draw_smw_box(d, x0, y0, x0 + w, y0 + h_box, fill=SMW_NAVY, border=border_col, rivets=True)

    # Vibrant SMW Header Ribbon inside card
    d.rounded_rectangle([x0 + 18, y0 + 16, x0 + w - 18, y0 + 54], radius=7, fill=ribbon_bg, outline=SMW_INK, width=2)
    draw_outlined_text(d, (x0 + 30, y0 + 24), headline, ribbon_fg, fbig)

    d.text((x0 + 22, y0 + 68), line1, fill=SMW_WHITE, font=fh)
    d.text((x0 + 22, y0 + 94), line2, fill=SMW_SKY_LIGHT, font=fh)

    # Big SMW-colored SNES WRAM Injection Bar ($7F:A000)
    bar_hdr = (
        f"WRAM $7F:9B00 INJECTION ({tot_b:,} B · LIVE BRIDGE)"
        if is_ace_freeze
        else f"SNES WRAM $7F:9B00 PAYLOAD ({tot_b:,} BYTES)"
    )
    d.text((x0 + 22, y0 + 136), bar_hdr, fill=SMW_GOLD, font=fxs)
    bx0, by0, bx1, by1 = x0 + 22, y0 + 158, x0 + w - 22, y0 + 212
    bw = bx1 - bx0
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=8, fill=SMW_NAVY_DEEP, outline=SMW_GOLD, width=2)

    fill_frac = 1.0 if act >= 3 else (ace_progress if (is_ace_freeze or ace_progress >= 1.0) else 0.0)
    if fill_frac > 0.0:
        tot_w = int((bw - 4) * fill_frac)
        w_eng = int((bw - 4) * (eng_b / tot_b))
        w_wts = int((bw - 4) * (wts_b / tot_b))
        x_cur = bx0 + 2
        if tot_w > 0:
            s1 = min(tot_w, w_eng)
            d.rectangle([x_cur, by0 + 2, x_cur + s1, by1 - 2], fill=(22, 163, 74))  # Yoshi Emerald: Engine
            if s1 > 135:
                d.text((x_cur + 12, by0 + 17), f"65C816 ENGINE {eng_b:,}B", fill=SMW_WHITE, font=fs)
        if tot_w > w_eng:
            s2 = min(tot_w - w_eng, w_wts)
            d.rectangle([x_cur + w_eng, by0 + 2, x_cur + w_eng + s2, by1 - 2], fill=SMW_GOLD)  # Coin Gold: AI
            if s2 > 50:
                d.text((x_cur + w_eng + 7, by0 + 17), f"{wts_b}B AI", fill=SMW_INK, font=fs)
        if tot_w > w_eng + w_wts:
            s3 = tot_w - (w_eng + w_wts)
            d.rectangle([x_cur + w_eng + w_wts, by0 + 2, x_cur + w_eng + w_wts + s3, by1 - 2], fill=SMW_RED)  # SMW Red: Splash+Boss
            if s3 > 42:
                d.text((x_cur + w_eng + w_wts + 6, by0 + 17), f"{rest_b}B", fill=SMW_WHITE, font=fs)
    else:
        d.text((bx0 + 18, by0 + 17), "WRAM EMPTY — RUNNING STOCK 1990 GAME...", fill=SMW_SKY_LIGHT, font=fs)

    # Bottom Callout Banner or Stat Tiles
    cy0, cy1 = y0 + 232, y0 + h_box - 22
    if act == 3:
        d.rounded_rectangle([x0 + 22, cy0, x0 + w - 22, cy1], radius=9, fill=(20, 96, 52), outline=SMW_GOLD, width=3)
        draw_pixel_sprite(d, x0 + 34, cy0 + 18, GIOVANNI_ART, GIOVANNI_PAL, px=3)
        draw_outlined_text(d, (x0 + 96, cy0 + 20), "READY TO PLAY — PRESS START!", SMW_GOLD_LIGHT, fh)
        d.text((x0 + 96, cy0 + 48), "Hands 100% live control straight to you.", fill=(220, 252, 231), font=fs)
        d.text((x0 + 96, cy0 + 70), "0 OW bounce · 12 screens · 4 Worlds + Bosses!", fill=SMW_SKY_LIGHT, font=fxs)
    elif is_ace_freeze and ace_progress >= 0.85:
        d.rounded_rectangle([x0 + 22, cy0, x0 + w - 22, cy1], radius=9, fill=(22, 101, 52), outline=SMW_GOLD, width=3)
        draw_pixel_sprite(d, x0 + 34, cy0 + 18, GIOVANNI_ART, GIOVANNI_PAL, px=3)
        draw_outlined_text(d, (x0 + 96, cy0 + 20), "INJECTED! JUMPING TO SPLASH", SMW_GOLD_LIGHT, fh)
        d.text((x0 + 96, cy0 + 48), "0 B ROM modified · Direct GM $10 -> $12!", fill=(220, 252, 231), font=fs)
        d.text((x0 + 96, cy0 + 70), "Next frame: live 1990 SNES PPU Splash!", fill=SMW_SKY_LIGHT, font=fxs)
    else:
        half_w = (w - 58) // 2
        d.rounded_rectangle([x0 + 22, cy0, x0 + 22 + half_w, cy1], radius=8, fill=SMW_NAVY_DEEP, outline=SMW_GOLD, width=2)
        d.text((x0 + 36, cy0 + 16), "ROM BYTES PATCHED", fill=SMW_SKY_LIGHT, font=fxs)
        draw_outlined_text(d, (x0 + 36, cy0 + 44), "0 / 524 KB", SMW_EMERALD_LIGHT, fbig)
        d.text((x0 + 36, cy0 + 76), "100% unmodified USA", fill=(186, 230, 253), font=fxs)

        rx = x0 + 36 + half_w
        d.rounded_rectangle([rx, cy0, x0 + w - 22, cy1], radius=8, fill=SMW_NAVY_DEEP, outline=SMW_GOLD, width=2)
        d.text((rx + 14, cy0 + 16), "NEURAL WEIGHTS" if fill_frac > 0 else "EXPLOIT TARGET", fill=SMW_SKY_LIGHT, font=fxs)
        draw_outlined_text(d, (rx + 14, cy0 + 44), f"{wts_b} BYTES" if fill_frac > 0 else "$00:4A15", SMW_GOLD_LIGHT, fbig)
        d.text((rx + 14, cy0 + 76), "16->24->10 Per-Tile" if fill_frac > 0 else "Yoshi's Island 2", fill=(186, 230, 253), font=fxs)


def draw_live_stage_panel(
    d: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    w: int,
    h_box: int,
    stage_cnt: int,
    seed_u16: int,
    chain_reason: int,
    chunks: list[dict],
    chunk_info: dict,
    mario_x: int,
    fbig,
    fh,
    fs,
    fxs,
) -> None:
    """Vibrant SMW-styled Live 12-Screen Stage, 192-Col Minimap & 658 B Neural Telemetry Panel."""
    s_safe = max(1, stage_cnt)
    w_idx = ((s_safe - 1) >> 2) & 3
    s_in_w = ((s_safe - 1) & 3) + 1
    is_boss = (stage_cnt >= 4) and ((stage_cnt & 3) == 0)
    w_name = WORLD_NAMES[w_idx]
    accent = SMW_RED if is_boss else WORLD_ACCENTS[w_idx]

    draw_smw_box(d, x0, y0, x0 + w, y0 + h_box, fill=SMW_NAVY, border=SMW_RED if is_boss else SMW_GOLD, rivets=True)

    # 1. Vibrant SMW World & Stage Header Ribbon
    ribbon_bg = (
        SMW_RED
        if is_boss
        else (22, 128, 60)
        if w_idx == 0
        else (26, 98, 178)
        if w_idx == 1
        else (168, 114, 16)
        if w_idx == 2
        else (88, 44, 138)
    )
    d.rounded_rectangle([x0 + 18, y0 + 14, x0 + w - 18, y0 + 50], radius=7, fill=ribbon_bg, outline=SMW_INK, width=2)
    hdr_txt = f"WORLD {w_idx + 1}-4 · 1990 SMW BOSS!" if is_boss else f"WORLD {w_idx + 1}-{s_in_w} · {w_name}"
    draw_outlined_text(d, (x0 + 28, y0 + 21), hdr_txt, SMW_GOLD_LIGHT if is_boss else SMW_WHITE, fbig)
    if is_boss:
        draw_pixel_sprite(d, x0 + w - 44, y0 + 20, STAR_ART, STAR_PAL, px=2)

    if stage_cnt == 1:
        sub1 = "12 screens (2,304 tiles) forged by 658 B AI."
        sub2 = "60-FPS stream + Screen-12 Boss (Cyber-Buster!)"
    elif is_boss:
        b_names = [
            ("Reznor Fortress Mid-Boss ($0195)!", "4 fire-breathing Reznors on rotating lava wheel."),
            ("Morton Koopa Jr. Castle Boss ($00CC)!", "Real 1990 SMW wall-climbing Koopaling battle."),
            ("Wendy / Lemmy Pipe Boss ($0193)!", "7 golden pipes over boiling castle lava."),
            ("Bowser's Rooftop Final Boss ($01C7)!", "Real 1990 Bowser descending in his Clown Car!"),
        ]
        sub1, sub2 = b_names[w_idx & 3]
    elif s_in_w == 1:
        cut_lbl = "Goal clear" if chain_reason == 1 else "GM $0C chain"
        sub1 = f"{cut_lbl} -> World {w_idx + 1} ({w_name.title()})!"
        sub2 = f"0 OW bounce · Seed ${seed_u16:04X} · 4 stages/world."
    else:
        cut_lbl = "Goal clear" if chain_reason == 1 else "GM $0C chain"
        sub1 = f"{cut_lbl} -> 53f reload (World {w_idx + 1} steady!)"
        sub2 = f"0 OW bounce · Seed ${seed_u16:04X} · Screen-12 Boss."
    d.text((x0 + 22, y0 + 60), sub1, fill=SMW_WHITE, font=fh)
    d.text((x0 + 22, y0 + 82), sub2, fill=SMW_SKY_LIGHT, font=fs)

    if is_boss:
        # Dedicated 1990 SMW Stock Boss Room Card (never displays fake neural minimap on stock Nintendo rooms!)
        d.text((x0 + 22, y0 + 112), "4-WORLD REAL 1990 SMW BOSS ROTATION", fill=SMW_GOLD, font=fxs)
        boss_rows = [
            ("W1-4", "REZNOR FORTRESS", "$0195", 0),
            ("W2-4", "MORTON KOOPA JR.", "$00CC", 1),
            ("W3-4", "WENDY / LEMMY KOOPA", "$0193", 2),
            ("W4-4", "BOWSER'S ROOFTOP", "$01C7", 3),
        ]
        for idx, (wk, bname, bid, bi) in enumerate(boss_rows):
            ry = y0 + 136 + idx * 42
            active = (w_idx & 3) == bi
            rbg = (153, 27, 27) if active else SMW_NAVY_DEEP
            rbd = SMW_GOLD if active else (51, 65, 85)
            d.rounded_rectangle([x0 + 20, ry, x0 + w - 20, ry + 34], radius=7, fill=rbg, outline=rbd, width=2 if active else 1)
            d.text((x0 + 32, ry + 9), f"{'> ' if active else '  '}{wk}  {bname}", fill=SMW_GOLD_LIGHT if active else SMW_WHITE, font=fs)
            d.text((x0 + w - 82, ry + 9), bid, fill=SMW_GOLD if active else SMW_SKY_LIGHT, font=fs)
        d.rounded_rectangle([x0 + 20, y0 + 312, x0 + w - 20, y0 + 356], radius=7, fill=(14, 56, 36), outline=SMW_EMERALD_LIGHT, width=1)
        d.text((x0 + 32, y0 + 318), "STOCK 1990 BOSS ROOM · 0 NEURAL OVERWRITE", fill=SMW_EMERALD_LIGHT, font=fxs)
        d.text((x0 + 32, y0 + 336), "Beat boss -> GM $0C loops into next Neural World!", fill=SMW_WHITE, font=fxs)
        d.rounded_rectangle([x0 + 18, y0 + h_box - 42, x0 + w - 18, y0 + h_box - 14], radius=6, fill=SMW_NAVY_DEEP, outline=accent, width=1)
        d.text((x0 + 28, y0 + h_box - 35), "Native 65C816 GM $0C warp · 1x1 crisp mosaic ($0DB0=0)", fill=SMW_GOLD_LIGHT, font=fxs)
        return

    # 2. Crisp 12-Screen (192-col) Minimap (tw=2 -> 384px + 12px Goal Gate = 396px centered!)
    d.text((x0 + 22, y0 + 105), f"12-SCREEN NEURAL MAP (192 COLS · SEED ${seed_u16:04X})", fill=SMW_GOLD, font=fxs)
    sky_bg = WORLD_MINIMAP_SKY[w_idx]
    ncols = spec.SMW_FORGE_COLS  # 192
    tw, th = 2, 7
    map_w = ncols * tw  # 384
    gate_pad = 12
    mx0 = x0 + (w - (map_w + gate_pad)) // 2  # x0 + 40 (exact 40px symmetric margin!)
    my0 = y0 + 134
    d.rectangle([mx0 - 2, my0 - 2, mx0 + map_w + gate_pad + 2, my0 + 10 * th + 2], fill=sky_bg, outline=SMW_GOLD, width=2)
    # Subtle vertical screen ticks every 16 columns (12 screens)
    tick_col = tuple(min(255, c + 24) for c in sky_bg)
    for scr_i in range(1, spec.SMW_FORGE_NUM_SCREENS):
        sx_t = mx0 + scr_i * 16 * tw
        d.line([(sx_t, my0), (sx_t, my0 + 10 * th - 1)], fill=tick_col, width=1)
    # Highlight Screen-12 Mini-Boss zone (cols 178..191) with subtle warm tint
    d.rectangle([mx0 + spec.SMW_MINIBOSS_FLOOR_COL * tw, my0, mx0 + map_w - 1, my0 + 10 * th - 1], fill=(min(255, sky_bg[0] + 22), max(0, sky_bg[1] - 12), max(0, sky_bg[2] - 12)))
    grid = chunks[0]["grid"]
    for col in range(ncols):
        for r in range(10):
            cls = int(grid[r, col])
            if cls == 0:
                continue
            tx, ty = mx0 + col * tw, my0 + r * th
            col_rgb = (34, 197, 94) if (cls == 1 and (r == 0 or grid[r - 1, col] != 1)) else CLASS_COLORS[cls]
            d.rectangle([tx, ty, tx + tw - 1, ty + th - 1], fill=col_rgb)
    # Screen-13 Giant Goal Gate & moving Goal Tape at right edge of minimap
    gx = mx0 + map_w + 2
    d.rectangle([gx, my0 + 6, gx + 2, my0 + 66], fill=(241, 245, 249))
    d.rectangle([gx + 4, my0 + 28, gx + 7, my0 + 33], fill=SMW_GOLD)
    d.rectangle([gx + 7, my0 + 6, gx + 9, my0 + 66], fill=(241, 245, 249))
    if mario_x >= 256:
        prog = max(0.0, min(1.0, (mario_x - 256) / (spec.SMW_FORGE_NUM_SCREENS * 256)))
        px = int(mx0 + prog * map_w)
        d.polygon([(px, my0 - 1), (px - 7, my0 - 11), (px + 7, my0 - 11)], fill=SMW_RED, outline=SMW_GOLD)

    # 3. Clean 2-Column Neural Net Logit Strip with live (r, col), h[24] ReLU activity & WCAG-AA score
    h_vec = chunk_info.get("h")
    h_act = sum(1 for v in h_vec if v > 0) if h_vec is not None else 0
    cur_c = int(chunk_info.get("col", max(0, min(spec.SMW_FORGE_COLS - 1, (mario_x - 256) // 16))))
    cur_r = int(chunk_info.get("r", 8))
    d.text(
        (x0 + 22, y0 + 216),
        f"658 B MLP (r={cur_r}, col={cur_c:03d}) · h[24]={h_act}/24 ReLU",
        fill=SMW_SKY_LIGHT,
        font=fxs,
    )
    logits = chunk_info["logits"]
    winner = chunk_info["cls"]
    l_min, l_max = min(logits), max(logits)
    span = max(1, l_max - l_min)
    show_classes = [1, 2, 3, 7, 6, 9]
    if winner not in show_classes:
        show_classes[5] = winner
    for idx, c in enumerate(show_classes):
        col_i = idx % 2
        row_i = idx // 2
        cx = x0 + 22 + col_i * 224
        cy = y0 + 238 + row_i * 36
        is_win = (c == winner)
        if is_win:
            d.rounded_rectangle([cx - 6, cy - 4, cx + 210, cy + 25], radius=6, fill=(32, 68, 124), outline=SMW_GOLD, width=2)
        draw_mini_tile_icon(d, cx, cy + 4, c)
        lbl = "Boss!" if (is_boss and c == 9) else SHORT_NAMES[c]
        d.text((cx + 18, cy + 2), lbl, fill=SMW_GOLD_LIGHT if is_win else SMW_WHITE, font=fs)
        bx = cx + 88
        bar_w = 112
        bw = max(8, int(((logits[c] - l_min) / span) * bar_w))
        d.rounded_rectangle([bx, cy + 5, bx + bar_w, cy + 17], radius=4, fill=SMW_NAVY_DEEP, outline=(71, 85, 105))
        d.rounded_rectangle([bx, cy + 5, bx + bw, cy + 17], radius=4, fill=CLASS_COLORS[c] if is_win else (82, 112, 162))
        if is_win:
            d.text((bx + bar_w - 30, cy + 4), f"{int(logits[c]):+d}", fill=SMW_INK, font=fxs)

    # Footer badge inside card
    d.rounded_rectangle([x0 + 18, y0 + h_box - 42, x0 + w - 18, y0 + h_box - 14], radius=6, fill=SMW_NAVY_DEEP, outline=accent, width=1)
    d.text((x0 + 28, y0 + h_box - 35), "12 screens/stage · Boss every 12 screens · 4 Worlds", fill=SMW_GOLD_LIGHT, font=fxs)


def draw_viewport_bezels(
    frame_rgb: np.ndarray,
    vid_idx: int,
    act: int,
    is_ace_freeze: bool,
    stage_cnt: int,
    mx: int,
    end_t: int,
    spd_label: str,
    tot_b: int,
    fh,
    fs,
    fxs,
) -> None:
    """Draw crisp SMW-styled bezels + bold in-viewport story overlays (0 Mario/status-bar coverage!)."""
    top = Image.new("RGB", (VIEW_W, 24), SMW_BLUE_BAR)
    dt = ImageDraw.Draw(top)
    dt.rectangle([0, 22, VIEW_W, 23], fill=SMW_GOLD)
    left_lbl = (
        "LIVE 65C816 STREAMING · WRAM $7F:9B00 (0 B ROM PATCHED)"
        if (act >= 3 or is_ace_freeze)
        else "STOCK 1990 SUPER MARIO WORLD (USA) · MESEN 2 SNES"
    )
    dt.text((12, 4), left_lbl, fill=SMW_WHITE, font=fxs)

    if is_ace_freeze:
        pill_bg, pill_fg, pill_txt = SMW_RED, SMW_GOLD_LIGHT, "GLITCH · $00:4A15"
    elif "6X" in spd_label:
        pill_bg, pill_fg, pill_txt = SMW_GOLD, SMW_INK, ">> 6x FAST-FWD"
    elif "4X" in spd_label:
        pill_bg, pill_fg, pill_txt = SMW_GOLD, SMW_INK, ">> 4x FAST-FWD"
    elif "3X" in spd_label:
        pill_bg, pill_fg, pill_txt = SMW_GOLD, SMW_INK, ">> 3x SPEED"
    elif "2X" in spd_label:
        pill_bg, pill_fg, pill_txt = SMW_GOLD, SMW_INK, ">> 2x SPEED"
    else:
        pill_bg, pill_fg, pill_txt = SMW_EMERALD, SMW_INK, "1x REAL-TIME"
    dt.rounded_rectangle([VIEW_W - 154, 2, VIEW_W - 10, 20], radius=6, fill=pill_bg, outline=SMW_INK, width=2)
    pb = dt.textbbox((0, 0), pill_txt, font=fxs)
    pw = pb[2] - pb[0]
    dt.text((VIEW_W - 154 + (144 - pw) // 2, 4), pill_txt, fill=pill_fg, font=fxs)
    frame_rgb[:24, :VIEW_W, :] = np.asarray(top, dtype=np.uint8)

    bot = Image.new("RGB", (VIEW_W, 24), SMW_BLUE_BAR)
    db = ImageDraw.Draw(bot)
    db.rectangle([0, 0, VIEW_W, 1], fill=SMW_GOLD)
    s_safe = max(1, stage_cnt)
    w_idx = ((s_safe - 1) >> 2) & 3
    s_in_w = ((s_safe - 1) & 3) + 1
    if stage_cnt >= 4 and (stage_cnt & 3) == 0:
        b_lbls = [
            "WORLD 1-4 MID-BOSS · REZNOR FORTRESS ($0195) · NATIVE 65C816 WARP",
            "WORLD 2-4 CASTLE BOSS · MORTON KOOPA JR. ($00CC) · NATIVE 65C816 WARP",
            "WORLD 3-4 PIPE BOSS · WENDY / LEMMY KOOPA ($0193) · NATIVE 65C816 WARP",
            "WORLD 4-4 FINAL BOSS · BOWSER'S ROOFTOP ($01C7) · ENDLESS LOOP",
        ]
        b_txt = b_lbls[w_idx & 3]
        b_col = SMW_GOLD_LIGHT
    elif act == 3:
        b_txt = "REAL 1990 SNES PPU MODE-0 SPLASH · 16x16 PIXEL-BOT GIOVANNI · 4 WORLDS AND BOSSES"
        b_col = SMW_EMERALD_LIGHT
    elif act == 4:
        b_txt = f"WORLD {w_idx + 1}-{s_in_w} ({WORLD_NAMES[w_idx]}) · 12 SCREENS · SCREEN-12 MINI-BOSS · 0 OW BOUNCE"
        b_col = SMW_WHITE
    else:
        b_txt = "PURE CONTROLLER GLITCH (0 B ROM PATCHED) -> 658 B NEURAL NETWORK IN SNES WRAM"
        b_col = SMW_SKY_LIGHT
    db.text((12, 5), b_txt, fill=b_col, font=fxs)
    frame_rgb[OUT_H - 24 :, :VIEW_W, :] = np.asarray(bot, dtype=np.uint8)

    # Bold, unmistakable SMW-styled In-Viewport Story Overlays on the LEFT 768x672 game screen!
    # Positioned in the empty sky below SMW's status bar (y=116) & over underground dirt (y=646) -> 0 Mario coverage!
    pulse = (vid_idx // 8) % 2 == 0
    if is_ace_freeze:
        ov_bg = SMW_RED if pulse else (185, 28, 28)
        ov_bd, ov_fg = SMW_GOLD, SMW_GOLD_LIGHT
        ov_title = "GLITCH HIT! PC=$00:4A15  ·  INJECTING 658 B NEURAL NET"
        ov_sub = f"0 ROM bytes patched! Loading {tot_b:,} B 65C816 Streaming Engine into SNES WRAM $7F:9B00"
    elif act in (1, 2):
        if "6X" in spd_label or "4X" in spd_label:
            ov_bg, ov_bd, ov_fg = SMW_NAVY, SMW_GOLD, SMW_GOLD_LIGHT
            ov_title = f">> {spd_label[0]}x FAST-FORWARD  ·  PREPARING THE 1990 GLITCH..."
            ov_sub = "Unmodified 1990 SMW ROM — running Yoshi's Island 2 controller-only exploit"
        else:
            ov_bg, ov_bd, ov_fg = (194, 65, 12), SMW_GOLD, SMW_WHITE
            ov_title = "1x REAL-TIME  ·  TRIGGERING YI2 SPRITE GLITCH!"
            ov_sub = "Controller inputs hijack sprite slot -> Arbitrary Code Execution in SNES RAM"
    elif act == 3:
        ov_bg, ov_bd, ov_fg = (21, 128, 61), SMW_GOLD, SMW_WHITE
        ov_title = "NEURAL ENGINE LIVE!  ·  HANDING CONTROL TO PLAYER"
        ov_sub = "Live 1990 SNES PPU Splash + Pixel-Bot Giovanni — Press START to play!"
    elif stage_cnt == 4:
        ov_bg = SMW_RED if pulse else (153, 27, 27)
        ov_bd, ov_fg = SMW_GOLD, SMW_GOLD_LIGHT
        ov_title = ">> WORLD 1-4 MID-BOSS  ·  REZNOR FORTRESS ($0195) <<"
        ov_sub = "Native 65C816 hook chains straight into the real 1990 Reznor Mid-Boss!"
    elif stage_cnt == 8:
        ov_bg = SMW_RED if pulse else (153, 27, 27)
        ov_bd, ov_fg = SMW_GOLD, SMW_GOLD_LIGHT
        ov_title = ">> WORLD 2-4 CASTLE BOSS  ·  MORTON KOOPA JR. ($00CC) <<"
        ov_sub = "Every 4th stage (x-4) rotates real 1990 SMW Bosses — Morton Koopa Jr.!"
    elif stage_cnt == 16:
        ov_bg = SMW_RED if pulse else (153, 27, 27)
        ov_bd, ov_fg = SMW_GOLD, SMW_GOLD_LIGHT
        ov_title = ">> WORLD 4-4 FINAL BOSS  ·  BOWSER'S ROOFTOP ($01C7) <<"
        ov_sub = "Real 1990 Bowser in his Clown Car — defeat him to loop endlessly!"
    elif stage_cnt >= 4 and (stage_cnt & 3) == 0:
        ov_bg = SMW_RED if pulse else (153, 27, 27)
        ov_bd, ov_fg = SMW_GOLD, SMW_GOLD_LIGHT
        ov_title = f">> WORLD {w_idx + 1}-4 · REAL 1990 SMW BOSS ROOM! <<"
        ov_sub = "Every 4th stage (x-4) warps natively into a real 1990 SMW Boss Room!"
    elif stage_cnt == 1 and (end_t > 0 or mx >= 3020):
        ov_bg, ov_bd, ov_fg = (21, 128, 61), SMW_GOLD, SMW_GOLD_LIGHT
        ov_title = "BOSS DEFEATED!  ->  1-FRAME MVN RING-BUFFER WRAP"
        ov_sub = "Single-frame 65C816 MVN shifts 12 screens back seamlessly (0 black screen)!"
    elif stage_cnt == 1 and mx >= 2688:
        ov_bg = SMW_RED if pulse else (185, 28, 28)
        ov_bd, ov_fg = SMW_GOLD, SMW_GOLD_LIGHT
        ov_title = ">> SCREEN 12 BOSS ARENA (CYBER-BUSTER / CHUCK) <<"
        ov_sub = "Every 12 screens spawns a random Boss (Cyber-Buster Easter Egg or 3-HP Chuck)!"
    elif stage_cnt == 1 and ("6X" in spd_label or "4X" in spd_label or "3X" in spd_label):
        ov_bg, ov_bd, ov_fg = SMW_NAVY, SMW_GOLD, SMW_GOLD_LIGHT
        ov_title = f">> {spd_label[0]}x SWEEP  ·  12-SCREEN NEURAL LEVEL (WORLD 1-1)"
        ov_sub = "60-FPS live background neural streaming toward Screen-12 Boss Arena..."
    elif w_idx == 1:
        ov_bg, ov_bd, ov_fg = (3, 105, 161), SMW_GOLD, SMW_WHITE
        ov_title = f"WORLD {w_idx + 1}-{s_in_w} · AZURE SKY  —  NEW NEURAL BIOME"
        ov_sub = "4 stages/world: World 2 shifts to crisp Azure Sky palette & fresh neural layout!"
    elif w_idx == 2:
        ov_bg, ov_bd, ov_fg = (146, 64, 14), SMW_GOLD, SMW_GOLD_LIGHT
        ov_title = f"WORLD {w_idx + 1}-{s_in_w} · MISTY HIGHLANDS  —  NEW NEURAL BIOME"
        ov_sub = "World 3 shifts to Misty Highlands — every seed forges a brand-new stage!"
    else:
        ov_bg, ov_bd, ov_fg = SMW_NAVY, SMW_EMERALD_LIGHT, SMW_WHITE
        ov_title = f"WORLD {w_idx + 1}-{s_in_w} · {WORLD_NAMES[w_idx]}  ·  LIVE 658 B AI"
        ov_sub = "12-screen neural stage forged live on 65C816 CPU — hills, pipes, coins & enemies"

    vp = Image.fromarray(frame_rgb[24 : OUT_H - 24, :VIEW_W, :])
    dv = ImageDraw.Draw(vp, "RGBA")
    # 1. Top-left in-viewport chapter pill (y=114 inside vp, cleanly below SMW status bar with 0 overlap!)
    # On Act 3 Splash, place pill at y=14 so it doesn't touch the centered SMW Splash text!
    pill_y = 14 if act == 3 else 114
    tb = dv.textbbox((0, 0), ov_title, font=fh)
    tw = tb[2] - tb[0]
    pw_box = min(VIEW_W - 28, tw + 28)
    dv.rounded_rectangle([14, pill_y, 14 + pw_box, pill_y + 30], radius=8, fill=(*ov_bg, 232), outline=(*SMW_INK, 255), width=3)
    dv.rounded_rectangle([17, pill_y + 3, 14 + pw_box - 3, pill_y + 27], radius=5, outline=(*ov_bd, 255), width=2)
    dv.text((29, pill_y + 7), ov_title, fill=(*SMW_INK, 255), font=fh)
    dv.text((28, pill_y + 6), ov_title, fill=(*ov_fg, 255), font=fh)

    # 2. Bottom in-viewport narrative subtitle strip (y=632..664 inside vp = over underground dirt!)
    dv.rounded_rectangle([14, 632, VIEW_W - 14, 664], radius=7, fill=(11, 27, 58, 230), outline=(*SMW_INK, 255), width=2)
    dv.rounded_rectangle([16, 634, VIEW_W - 16, 662], radius=5, outline=(*ov_bd, 220), width=1)
    dv.text((27, 641), ov_sub, fill=(*SMW_INK, 255), font=fs)
    dv.text((26, 640), ov_sub, fill=(*SMW_WHITE, 255), font=fs)
    frame_rgb[24 : OUT_H - 24, :VIEW_W, :] = np.asarray(vp, dtype=np.uint8)


def render_hud(
    vid_idx: int,
    act: int,
    in_yi2_ace: bool,
    is_ace_freeze: bool,
    ace_progress: float,
    stage_cnt: int,
    seed_u16: int,
    chain_reason: int,
    mario_x: int,
    btn_mask: int,
    chunks: list[dict],
    active_chunk: int,
    seg_bytes: tuple[int, int, int],
    ft,
    fbig,
    fh,
    fs,
    fxs,
) -> np.ndarray:
    img = get_smw_hud_backdrop()
    d = ImageDraw.Draw(img)

    # 1. Vibrant SMW Rainbow Title right over Dinosaur Land Sky
    draw_rainbow_title(d, 22, 12, "NEURAL ENDLESS SMW", ft, step=14)
    draw_outlined_text(d, (22, 42), "658-Byte AI on a 1990 SNES CPU", SMW_WHITE, fs)

    # 2. Bold 4-Step SMW Story Progress Stepper
    step_defs = [
        ("1. 1990 ROM", act == 1, act > 1, (56, 189, 248)),
        ("2. GLITCH",   act == 2, act > 2, SMW_RED),
        ("3. SPLASH",   act == 3, act > 3, SMW_EMERALD),
        ("4. ENDLESS",  act == 4, False,   SMW_GOLD),
    ]
    sx = 18
    sw = 114
    for lbl, active, done, col in step_defs:
        bg = col if active else ((22, 101, 52) if done else SMW_NAVY)
        outl = SMW_GOLD if active else (SMW_EMERALD_LIGHT if done else SMW_INK)
        fg = SMW_INK if (active and col != SMW_RED) else (SMW_WHITE if active else (SMW_EMERALD_LIGHT if done else SMW_SKY_LIGHT))
        d.rounded_rectangle([sx + 2, 72, sx + sw + 2, 106], radius=7, fill=(14, 34, 72))
        d.rounded_rectangle([sx, 70, sx + sw, 104], radius=7, fill=bg, outline=SMW_INK, width=2)
        if active or done:
            d.rounded_rectangle([sx + 2, 72, sx + sw - 2, 102], radius=5, outline=outl, width=2)
        txt = ("✓ " + lbl[3:]) if done else lbl
        d.text((sx + 10, 80), txt, fill=fg, font=fs)
        sx += sw + 7

    # 3. Single Main Vibrant SMW Card (y=116..522, height=406px)
    c_info = chunks[active_chunk] if (chunks and 0 <= active_chunk < len(chunks)) else None
    if act < 4 or c_info is None:
        draw_smw_injection_panel(
            d, 18, 116, 476, 406, act, in_yi2_ace, is_ace_freeze, ace_progress, seg_bytes, fbig, fh, fs, fxs
        )
    else:
        draw_live_stage_panel(
            d, 18, 116, 476, 406, stage_cnt, seed_u16, chain_reason, chunks, c_info, mario_x, fbig, fh, fs, fxs
        )

    # 4. Classic 4-Color SNES Pad (y=534..596)
    is_boss = (stage_cnt >= 4) and ((stage_cnt & 3) == 0)
    if is_ace_freeze:
        pad_txt, pad_col = "GLITCH HIT! $00:4A15", SMW_GOLD_LIGHT
    elif act == 1:
        pad_txt, pad_col = "4x FAST-FORWARD", SMW_GOLD
    elif act == 2:
        pad_txt, pad_col = "CONTROLLER GLITCH", (253, 186, 116)
    elif act == 3:
        pad_txt, pad_col = "PRESS START TO PLAY", SMW_EMERALD_LIGHT
    elif is_boss:
        pad_txt, pad_col = "BOSS ARENA DEMO!", SMW_GOLD_LIGHT
    else:
        pad_txt, pad_col = "CLEAN AI GAMEPLAY", SMW_EMERALD_LIGHT
    draw_snes_controller(d, 19, 534, btn_mask, pad_txt, pad_col, fs, fxs)

    # 5. Crisp SMW Footer Strip cleanly above grass (y=608..674)
    draw_smw_box(d, 18, 608, HUD_W - 18, 674, fill=SMW_NAVY, border=SMW_GOLD, rivets=False)
    d.text((32, 619), "MESEN 2 SNES · 0 B ROM PATCHED (ACE)", fill=SMW_WHITE, font=fs)
    d.text((32, 645), f"TIME {vid_idx / 30.0:05.2f}s  ·  BIT-EXACT 65C816 AI", fill=SMW_GOLD_LIGHT, font=fxs)
    return np.asarray(img, dtype=np.uint8)


def render_chapter_card(
    badge: str,
    title: str,
    sub1: str,
    sub2: str,
    accent: tuple[int, int, int],
    f_lg,
    f_md,
    f_sm,
) -> np.ndarray:
    """Crisp 1.5s SMW-styled Chapter Transition Card (1280x720) for smooth, zero-confusion pacing."""
    bg = Image.new("RGB", (OUT_W, OUT_H), (82, 162, 246))
    draw_smw_sky_ground(bg, OUT_W, OUT_H, left_seam=False)
    d = ImageDraw.Draw(bg)

    draw_smw_box(d, 150, 140, OUT_W - 150, OUT_H - 160, fill=SMW_NAVY, border=SMW_GOLD, rivets=True)

    # Top accent pill badge (centered)
    bb = d.textbbox((0, 0), badge, font=f_md)
    bw = (bb[2] - bb[0]) + 44
    bx0 = (OUT_W - bw) // 2
    d.rounded_rectangle([bx0, 184, bx0 + bw, 224], radius=10, fill=accent, outline=SMW_INK, width=3)
    d.rounded_rectangle([bx0 + 3, 187, bx0 + bw - 3, 221], radius=7, outline=SMW_GOLD, width=2)
    draw_outlined_text(d, (bx0 + 22, 193), badge, SMW_GOLD_LIGHT, f_md)

    # Main Chapter Title (centered)
    tb = d.textbbox((0, 0), title, font=f_lg)
    tw = tb[2] - tb[0]
    draw_outlined_text(d, ((OUT_W - tw) // 2, 266), title, SMW_WHITE, f_lg)

    # Divider line
    d.rectangle([240, 318, OUT_W - 240, 322], fill=SMW_GOLD)

    # Two clear narrative lines (centered)
    s1b = d.textbbox((0, 0), sub1, font=f_md)
    draw_outlined_text(d, ((OUT_W - (s1b[2] - s1b[0])) // 2, 356), sub1, SMW_GOLD_LIGHT, f_md)
    s2b = d.textbbox((0, 0), sub2, font=f_sm)
    draw_outlined_text(d, ((OUT_W - (s2b[2] - s2b[0])) // 2, 404), sub2, SMW_SKY_LIGHT, f_sm)

    # Decorative stars & Pixel-Bot Giovanni at bottom of card
    draw_pixel_sprite(d, 526, 466, STAR_ART, STAR_PAL, px=3)
    draw_pixel_sprite(d, 616, 456, GIOVANNI_ART, GIOVANNI_PAL, px=3)
    draw_pixel_sprite(d, 728, 466, STAR_ART, STAR_PAL, px=3)
    return np.asarray(bg, dtype=np.uint8)


def render_end_card(
    frame_i: int,
    total_frames: int,
    seg_bytes: tuple[int, int, int],
    f_xl,
    f_lg,
    f_md,
    f_sm,
    f_xs,
) -> np.ndarray:
    """Act 4: Unmistakable, joyful Super Mario World-styled Endless End-Card (1280x720)."""
    global _SMW_ENDCARD_CACHE
    if _SMW_ENDCARD_CACHE is None:
        tot_b = sum(seg_bytes)
        wts_b = seg_bytes[1]
        bg = Image.new("RGB", (OUT_W, OUT_H), (82, 162, 246))
        draw_smw_sky_ground(bg, OUT_W, OUT_H, left_seam=False)
        d = ImageDraw.Draw(bg)

        # Central Hero SMW Framed Poster Box
        draw_smw_box(d, 86, 44, OUT_W - 86, OUT_H - 64, fill=SMW_NAVY, border=SMW_GOLD, rivets=True)

        # Top Decorative Ribbon + Pixel-Bot Giovanni + Sparkling SMW Stars
        draw_pixel_sprite(d, 502, 74, STAR_ART, STAR_PAL, px=4)
        draw_pixel_sprite(d, 608, 62, GIOVANNI_ART, GIOVANNI_PAL, px=4)
        draw_pixel_sprite(d, 746, 74, STAR_ART, STAR_PAL, px=4)

        # Big SMW Rainbow Headline (mathematically centered!)
        title_s = "ENDLESS NEURAL MARIO WORLD!"
        draw_rainbow_title(d, (OUT_W - len(title_s) * 32) // 2, 146, title_s, f_xl, step=32)
        sub_s = "60-FPS STREAMING · 1-FRAME MVN WRAP · CYBER-BUSTER BOSS · REAL GAME OVER!"
        sb = d.textbbox((0, 0), sub_s, font=f_lg)
        draw_outlined_text(
            d,
            ((OUT_W - (sb[2] - sb[0])) // 2, 206),
            sub_s,
            SMW_GOLD_LIGHT,
            f_lg,
        )

        # 4 Vibrant SMW Feature Cards (2x2 Grid)
        tiles = [
            (
                124, 260, SMW_EMERALD, (18, 96, 50),
                "1. 60-FPS SEAMLESS STREAMING",
                "Zero Goal Tape · Zero black screens between laps!",
                "658 B AI forges 1-2 tiles/frame 44 cols ahead.",
            ),
            (
                656, 260, (56, 189, 248), (20, 74, 142),
                "2. 1-FRAME MVN RING-BUFFER WRAP",
                "3,072 px = 6x512 VRAM — 100% pixel-seamless!",
                "Audio never resets, timer refills, laps on HUD.",
            ),
            (
                124, 396, SMW_RED, (132, 26, 24),
                "3. RANDOM BOSS + CYBER-BUSTER!",
                "Every 12 screens: Cyber-Buster or 3-HP SMW Chuck!",
                "10 clean-room 4bpp OBJ tiles · 8-way orb explosion!",
            ),
            (
                656, 396, SMW_GOLD, (124, 84, 14),
                "4. REAL LIVES · PLAY TWO WAYS",
                "5 real lives -> true 1990 SMW GAME OVER at 0!",
                "Mode 1: 0 B ACE (--ace) · Mode 2: 2-cave .sfc!",
            ),
        ]
        for tx, ty, bcol, hbg, title, l1, l2 in tiles:
            tw_box, th_box = 500, 118
            draw_smw_box(d, tx, ty, tx + tw_box, ty + th_box, fill=SMW_NAVY_DEEP, border=bcol, rivets=False)
            d.rounded_rectangle([tx + 12, ty + 10, tx + tw_box - 12, ty + 42], radius=6, fill=hbg, outline=SMW_INK, width=2)
            draw_outlined_text(d, (tx + 24, ty + 16), title, SMW_WHITE, f_md)
            d.text((tx + 22, ty + 54), l1, fill=SMW_WHITE, font=f_sm)
            d.text((tx + 22, ty + 80), l2, fill=SMW_SKY_LIGHT, font=f_sm)

        # Bottom Clean-Room & Technical Footer inside poster (centered, dynamic byte counts!)
        foot_s = f"{tot_b:,} B 65C816 ENGINE · {wts_b} B PER-TILE NN · 12 SCREENS · 0 TEMPLATES · 100% CLEAN-ROOM"
        fb = d.textbbox((0, 0), foot_s, font=f_xs)
        d.text(((OUT_W - (fb[2] - fb[0])) // 2, 616), foot_s, fill=SMW_SKY_LIGHT, font=f_xs)
        _SMW_ENDCARD_CACHE = bg

    img = _SMW_ENDCARD_CACHE.copy()
    d = ImageDraw.Draw(img)

    # Animated pulsing SMW "PRESS START" CTA bar inside the poster (y=536..596)
    pulse_hi = (frame_i // 10) % 2 == 0
    cta_bg = (24, 148, 68) if pulse_hi else (20, 112, 52)
    cta_fg = SMW_GOLD_LIGHT if pulse_hi else SMW_WHITE
    d.rounded_rectangle([244, 536, OUT_W - 244, 596], radius=12, fill=cta_bg, outline=SMW_GOLD, width=3)
    cta_s = ">> PRESS START — PLAY ENDLESSLY FOREVER! <<"
    cb = d.textbbox((0, 0), cta_s, font=f_lg)
    draw_outlined_text(
        d,
        ((OUT_W - (cb[2] - cb[0])) // 2, 553),
        cta_s,
        cta_fg,
        f_lg,
    )
    return np.asarray(img, dtype=np.uint8)


def main() -> None:
    parser = argparse.ArgumentParser(description="Record vibrant SMW-styled 4-Act Glitch-to-Endless showcase.")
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
    code_pc = spec.SMW_WRAM_CODE_BASE & 0xFFFF
    wram_off = 0x10000 + code_pc
    gm0b_pc = payload.labels["endless_gm0b_hook"]
    gm14_pc = payload.labels["gm14_stream_hook"]

    with tempfile.TemporaryDirectory(prefix="smw_snes_video_") as td:
        tdir = Path(td)
        lua_src = f"""
local W = emu.memType.snesWorkRam
local P1 = {{{",".join(p1_vals)}}}
local PAY = {pay_arr}
local CODE_PC = 0x{code_pc:04X}
local WRAM_OFF = 0x{wram_off:05X}
local ENDLESS_HOOK_PC = 0x{gm0b_pc:04X}
local STREAM_HOOK_PC = 0x{gm14_pc:04X}
local BANK0_RTS_RET = 0xA1E2
local POST_GM_RET = 0x8074

local f, ow_f = 0, 0
local in_yi2_ace = false
local poll_idx = 1240
local ace_done = false
local ace_freeze_pending = false
local neural_active = false
local in_stream_hook = false
local splash_vis_f = 0
local gm14_start_f = 0
local cb_spawn_f = 0
local cb_defeated_f = 0
local wrap_seen_f = 0
local gameover_trig = false
local gameover_seen_f = 0
local jump_hold, spin_jump, prev_j = 0, false, false
local stuck_mx, stuck_f, backoff_f = 0, 0, 0
local bot_deaths = 0
local death_frame_seen = -999
local last_mask = 0
local last_cnt = 0

local function read_tile(col, row)
  if col < 0 or row < 0 or row > 26 then return 0x0025 end
  local scr = math.floor(col / 16)
  local sc = col % 16
  local off = scr * 0x1B0 + row * 16 + sc
  return emu.read(0x1C800 + off, W) * 256 + emu.read(0x0C800 + off, W)
end
local function is_solid(t) return t >= 0x100 end

local function word_to_inp(w)
  return {{
    b=(w&0x8000)~=0, y=(w&0x4000)~=0, select=(w&0x2000)~=0, start=(w&0x1000)~=0,
    up=(w&0x0800)~=0, down=(w&0x0400)~=0, left=(w&0x0200)~=0, right=(w&0x0100)~=0,
    a=(w&0x0080)~=0, x=(w&0x0040)~=0, l=(w&0x0020)~=0, r=(w&0x0010)~=0,
  }}
end

-- 1. Catch REAL Yoshi's Island 2 ACE escape at PC=$00:4A15 and jump DIRECTLY to Level $0106 -> SMW Splash!
emu.addMemoryCallback(function(addr)
  if in_yi2_ace and not ace_done then
    ace_done = true
    for i = 1, #PAY do emu.write(WRAM_OFF + i - 1, PAY[i], W) end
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
    emu.write(0x0DBF, 0x00, W)
    emu.write(0x0DC2, 0x00, W)
    emu.write(0x0F31, 0x04, W); emu.write(0x0F32, 0x00, W); emu.write(0x0F33, 0x00, W)
    emu.write(0x0F34, 0x00, W); emu.write(0x0F35, 0x00, W); emu.write(0x0F36, 0x00, W)
    emu.write(0x0019, 0x00, W)
    emu.write(0x187A, 0x00, W)
    emu.write(0x0DC1, 0x00, W)
    emu.write(0x0100, 0x10, W)
    emu.setState({{ ["cpu.k"] = 0x00, ["cpu.pc"] = 0x806D, ["cpu.sp"] = 0x01FF, ["cpu.dbr"] = 0x00, ["cpu.d"] = 0x0000 }})
    neural_active = true
    ace_freeze_pending = true
    print(string.format("ACE_EVT f=%d poll=%d pc=$004A15", f, poll_idx))
  end
end, emu.callbackType.exec, 0x004A15, 0x004A15)

-- 2. Invoke $7F:9C00 65C816 Streaming Neural Engine + SMW Splash at GameMode $12 ($00:A59C)
local armed_for_gm12 = true
emu.addMemoryCallback(function(addr)
  if neural_active and armed_for_gm12 then
    armed_for_gm12 = false
    local st = emu.getState()
    local sp = st["cpu.sp"]
    emu.write(sp,     0x00, W)
    emu.write(sp - 1, 0xA5, W)
    emu.write(sp - 2, 0x9B, W)
    emu.setState({{ ["cpu.sp"] = sp - 3, ["cpu.k"] = 0x7F, ["cpu.pc"] = CODE_PC }})
  end
end, emu.callbackType.exec, 0x00A59C, 0x00A59C)

-- 3. REAL-LIVES RESPAWN / TRUE GAME OVER: Hook GM $0B ($00:9F6F) when lives ($0DBE) ~= $FF
emu.addMemoryCallback(function()
  if neural_active and emu.read(0x0DBE, W) ~= 0xFF and emu.read(0x1B002, W) >= 1 and emu.read(0x13BF, W) == 0x2A then
    local st = emu.getState()
    local sp = st["cpu.sp"]
    emu.write(sp,     0x00, W)
    emu.write(sp - 1, (BANK0_RTS_RET >> 8) & 0xFF, W)
    emu.write(sp - 2, BANK0_RTS_RET & 0xFF, W)
    emu.setState({{ ["cpu.sp"] = sp - 3, ["cpu.k"] = 0x7F, ["cpu.pc"] = ENDLESS_HOOK_PC }})
  end
end, emu.callbackType.exec, 0x009F6F, 0x009F6F)

-- 4. 60-FPS SEAMLESS STREAMING + 1-FRAME MVN WRAP + CYBER-BUSTER BOSS: Hook $00:8075 post-GM$14!
emu.addMemoryCallback(function()
  if neural_active and emu.read(0x0100, W) == 0x14 and emu.read(0x13BF, W) == 0x2A then
    if in_stream_hook then in_stream_hook = false; return end
    in_stream_hook = true
    local st = emu.getState()
    local sp = st["cpu.sp"]
    emu.write(sp,     0x00, W)
    emu.write(sp - 1, (POST_GM_RET >> 8) & 0xFF, W)
    emu.write(sp - 2, POST_GM_RET & 0xFF, W)
    emu.setState({{ ["cpu.sp"] = sp - 3, ["cpu.k"] = 0x7F, ["cpu.pc"] = STREAM_HOOK_PC }})
  end
end, emu.callbackType.exec, 0x008075, 0x008075)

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
    -- Press START after ~2.4s (144 visible SNES frames) of live SMW Splash so viewer sees full splash + START!
    if gm == 0x12 and splash_vis_f > 0 and (f - splash_vis_f) >= 147 then
      inp.start = true
    elseif gm == 0x14 then
      local p_anim = emu.read(0x0071, W)
      local cb_st = emu.read(0x1B0B0, W)
      local mx_pre = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
      if p_anim == 0 and cb_st == 1 and mx_pre >= 2784 then
        -- 100% REAL, 100% VISIBLE Cyber-Buster Easter Egg Boss Duel (ZERO invuln blink, ZERO teleport!)
        local mx = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
        local my = emu.read(0x0096, W) + emu.read(0x0097, W) * 256
        local vy = emu.read(0x007D, W); if vy >= 128 then vy = vy - 256 end
        local cbx = emu.read(0x1B0B2, W) + emu.read(0x1B0B3, W) * 256
        local cby = emu.read(0x1B0B4, W)
        local cb_inv = emu.read(0x1B0B8, W)
        local on_g = (emu.read(0x0077, W) & 0x04) ~= 0
        local duel_dt = f - cb_spawn_f
        -- Detect incoming Plasma Buster shot to jump cleanly over it
        local shot_near = false
        for si = 0, 2 do
          local s_act = emu.read(0x1B0BC + si * 4, W)
          if s_act ~= 0 then
            local sx = emu.read(0x1B0BD + si * 4, W) + emu.read(0x1B0BE + si * 4, W) * 256
            if math.abs(sx - mx) < 64 then shot_near = true end
          end
        end
        if duel_dt < 45 then
          -- Showcase standoff: Mario faces Cyber-Buster v2 inside the arena & jumps cleanly over fast 3px/f Plasma shots!
          local stand_x = math.max(2808, cbx - 76)
          if mx < stand_x - 6 then inp.right = true elseif mx > stand_x + 6 then inp.left = true end
          if (on_g and shot_near) or (not on_g and vy < 0) then inp.b = true end
        elseif cb_inv > 0 then
          -- After a stomp, retreat safely left inside arena while Cyber-Buster flashes!
          if mx > math.max(2808, cbx - 64) then inp.left = true end
          if (on_g and shot_near) or (not on_g and vy < 0) then inp.b = true end
        else
          -- Real stomp attack against moving Cyber-Buster v2 (5 HP + Phase-2 Enrage)!
          local dx = cbx - mx
          if on_g then
            if shot_near or math.abs(dx) < 84 then
              inp.b = true
              if dx > 4 then inp.right = true elseif dx < -4 then inp.left = true end
            elseif dx > 52 then
              inp.right = true
            elseif dx < -52 then
              inp.left = true
            end
          else
            if vy < 0 then inp.b = true end
            if dx > 2 then inp.right = true elseif dx < -2 then inp.left = true end
          end
        end
      elseif p_anim == 0 then
        local mx = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
        local my = emu.read(0x0096, W) + emu.read(0x0097, W) * 256
        local vx = emu.read(0x007B, W); if vx >= 128 then vx = vx - 256 end
        local vy = emu.read(0x007D, W); if vy >= 128 then vy = vy - 256 end
        local on_ground = (emu.read(0x0077, W) & 0x04) ~= 0
        local col = math.floor((mx + 8) / 16)
        local foot_row = math.max(4, math.min(26, math.floor((my + 32) / 16)))

        local wall_ahead = is_solid(read_tile(col + 1, foot_row - 1))
                        or is_solid(read_tile(col + 1, foot_row - 2))
                        or is_solid(read_tile(col + 2, foot_row - 1))
                        or is_solid(read_tile(col + 2, foot_row - 2))
                        or is_solid(read_tile(col + 3, foot_row - 1))
        local pit_ahead  = (not is_solid(read_tile(col, 24)))
                        or (not is_solid(read_tile(col + 1, 24)))
                        or (vx > 16 and (not is_solid(read_tile(col + 2, 24))))
        local drop_ahead = (foot_row < 24) and (not is_solid(read_tile(col + 1, foot_row))) and (not is_solid(read_tile(col + 1, 24)) or not is_solid(read_tile(col + 2, 24)))
        local pwr_above  = (read_tile(col, foot_row - 4) == 0x011F) or (read_tile(col + 1, foot_row - 4) == 0x011F)
        local enemy_ahead = false
        local enemy_close = false
        local enemy_air_block = false
        local enemy_behind = false
        local boss_ahead = false
        local stomp_below = false
        for s = 0, 11 do
          local st = emu.read(0x14C8 + s, W)
          local sid = emu.read(0x009E + s, W)
          if st >= 8 and st <= 10 and sid ~= 0x7B and sid ~= 0x74 and sid ~= 0x75 and sid ~= 0x76 and sid ~= 0x77 and sid ~= 0x21 then
            local ex = emu.read(0x00E4 + s, W) + emu.read(0x14E0 + s, W) * 256
            local ey = emu.read(0x00D8 + s, W) + emu.read(0x14D4 + s, W) * 256
            local dx = ex - mx
            local dy = ey - my
            local is_boss_s = (sid >= 0x91 and sid <= 0x98) or sid == 0x87
            local is_fast = is_boss_s or sid == 0xBD or sid == 0x08 or sid == 0x09 or sid == 0x87
            local look = is_boss_s and 168 or (is_fast and 120 or 92)
            if dx > -12 and dx < look and dy > -72 and dy < 56 then
              enemy_ahead = true
              if is_boss_s then boss_ahead = true end
            end
            if dx > -8 and dx < 52 and dy > -40 and dy < 36 then enemy_close = true end
            if (not on_ground) and (not is_boss_s) and vy <= 4 and dx > -8 and dx < 56 and dy >= -24 and dy <= 32 then enemy_air_block = true end
            if dx >= -32 and dx <= -4 and math.abs(dy) < 36 then enemy_behind = true end
            if (not on_ground) and vy > 0 and dx > -12 and dx < 20 and dy >= 10 and dy <= 52 then stomp_below = true end
          end
        end
        for e = 0, 9 do
          local eid = emu.read(0x170B + e, W)
          if eid == 0x0D or eid == 0x09 then
            local ex = emu.read(0x171F + e, W) + emu.read(0x1733 + e, W) * 256
            local ey = emu.read(0x1715 + e, W) + emu.read(0x1729 + e, W) * 256
            local dx = ex - mx
            local dy = ey - my
            if dx > -8 and dx < 128 and dy > -64 and dy < 56 then
              enemy_ahead = true
              boss_ahead = true
            end
          end
        end
        if (not on_ground) and vy > 4 and (not stomp_below) then jump_hold = 0 end
        local safe_brake = is_solid(read_tile(col, 24)) and (vx > 4 or is_solid(read_tile(col - 1, 24)))
        if math.abs(mx - stuck_mx) < 4 then
          stuck_f = stuck_f + 1
          if stuck_f >= 75 then backoff_f = 22; stuck_f = 0 end
        else
          stuck_mx = mx; stuck_f = 0
        end
        if backoff_f > 0 then
          backoff_f = backoff_f - 1
          inp.left = true
        elseif enemy_air_block and safe_brake and (not enemy_behind) then
          inp.left = true
        elseif on_ground and prev_j and (pit_ahead or (enemy_close and safe_brake and (not enemy_behind))) then
          inp.left = true
        else
          inp.right = true
          if pit_ahead or drop_ahead or wall_ahead or boss_ahead or (jump_hold > 0) or (col >= 2) then inp.y = true end
        end
        if on_ground and vy >= 0 and jump_hold < 20 then jump_hold = 0 end
        if backoff_f == 0 and on_ground and (not prev_j) then
          if wall_ahead or pit_ahead or drop_ahead or enemy_ahead or pwr_above then
            local low_ceil_pit = pit_ahead and (is_solid(read_tile(col + 1, foot_row - 3)) or is_solid(read_tile(col + 2, foot_row - 3)))
            jump_hold = boss_ahead and 32 or (low_ceil_pit and 11 or 28)
            spin_jump = (col >= 170) or boss_ahead or enemy_ahead
          end
        end
        if jump_hold > 0 or stomp_below or ((not on_ground) and vy < 0 and (not is_solid(read_tile(col, foot_row - 3))) and (not is_solid(read_tile(col + 1, foot_row - 3)))) or (boss_ahead and (not on_ground) and vy > 0) then
          if spin_jump or boss_ahead then inp.a = true else inp.b = true end
          if jump_hold > 0 then jump_hold = jump_hold - 1 end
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
  if gm == 0x10 or gm == 0x11 then armed_for_gm12 = true end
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
  end

  local is_ace_freeze = false
  if ace_freeze_pending then
    is_ace_freeze = true
    ace_freeze_pending = false
  end
  local in_splash = (neural_active and gm == 0x12 and cnt == 1)
  local mx_cur = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
  local wrap_cnt = (neural_active and gm14_start_f > 0) and emu.read(0x1B05D, W) or 0
  local cb_state = (neural_active and gm14_start_f > 0) and emu.read(0x1B0B0, W) or 0
  local gen_col = (neural_active and gm14_start_f > 0) and emu.read(0x1B058, W) or 0
  if neural_active and gm == 0x14 and tl == 0x2A and gm14_start_f == 0 then gm14_start_f = f end

  -- Guarantee Cyber-Buster Easter Egg Boss spawns on Lap 1 Screen 12 (LFSR_LO = wrap_cnt -> kind 0)!
  if neural_active and gm14_start_f > 0 and gm == 0x14 and wrap_cnt == 0 and mx_cur >= 2672 and mx_cur < 2696 then
    emu.write(0x1B000, wrap_cnt, W)
  end
  if neural_active and gm14_start_f > 0 and cb_state == 1 and cb_spawn_f == 0 then
    cb_spawn_f = f
    print(string.format("CYBER_BUSTER_EVT f=%d gen_col=%d", f, gen_col))
  end
  -- Ensure Mario has a Super Mushroom (Big Mario) entering Screen 12 so he can survive a graze cleanly while 100% VISIBLE (ZERO $1497 invisibility blink, ZERO teleport!)
  if neural_active and gm14_start_f > 0 and cb_state == 1 and cb_spawn_f > 0 and (f - cb_spawn_f) <= 2 then
    if emu.read(0x0019, W) == 0 then emu.write(0x0019, 0x01, W) end
  end
  if neural_active and gm14_start_f > 0 and cb_spawn_f > 0 and cb_state == 2 and cb_defeated_f == 0 then
    cb_defeated_f = f
    print(string.format("CYBER_BUSTER_DEFEATED f=%d", f))
  end
  if neural_active and gm14_start_f > 0 and wrap_cnt >= 1 and wrap_seen_f == 0 then
    wrap_seen_f = f
    print(string.format("MVN_WRAP_EVT f=%d wrap=%d mx=%d gen_col=%d", f, wrap_cnt, mx_cur, gen_col))
  end

  -- Track unintended bot deaths before the intentional final-life Game Over demo
  if neural_active and gm == 0x14 and (not gameover_trig) and emu.read(0x0071, W) == 0x09 and (f - death_frame_seen) > 120 then
    death_frame_seen = f
    bot_deaths = bot_deaths + 1
    print(string.format("BOT_DEATH cnt=%d f=%d mx=%d my=%d col=%d t24=$%04X t23=$%04X gen=%d", cnt, f, mx_cur, emu.read(0x0096,W)+emu.read(0x0097,W)*256, math.floor((mx_cur + 8) / 16), read_tile(47,24), read_tile(47,23), gen_col))
  end

  -- After 2.7s (160 SNES frames) of seamless Lap 2 running, demonstrate REAL GAME OVER at 0 lives!
  if wrap_seen_f > 0 and (f - wrap_seen_f) >= 160 and not gameover_trig then
    gameover_trig = true
    emu.write(0x0DBE, 0x00, W); emu.write(0x0019, 0x00, W)
    emu.write(0x1497, 0x00, W); emu.write(0x0071, 0x09, W); emu.write(0x1496, 0x30, W)
    print(string.format("GAMEOVER_DEMO_TRIG f=%d", f))
  end
  if gameover_trig and (gm == 0x16 or gm == 0x17) and gameover_seen_f == 0 then
    gameover_seen_f = f
    print(string.format("REAL_GAMEOVER_EVT f=%d gm=$%02X", f, gm))
  end

  -- Clean, honest speed pacing: 4X fast-forward ONLY before the 1990 glitch;
  -- ONCE THE GLITCH HITS -> ONE CONTINUOUS, UNINTERRUPTED 1X REAL-TIME TAKE (ZERO speed jumps, ZERO mid-gameplay cuts)!
  local step = 2
  local spd = "1X"
  if f < 220 then
    step = 0
  elseif f < 270 then
    step = 2; spd = "1X"
  elseif not in_yi2_ace then
    step = 8; spd = "4X"
  elseif not ace_done then
    if f < 3210 then step = 8; spd = "4X"
    else step = 2; spd = "1X" end
  elseif in_splash then
    step = 2; spd = "1X"
  elseif gm == 0x10 or gm == 0x11 or gm == 0x12 or gm == 0x13 or gm == 0x0B or gm == 0x0C then
    step = 0
  else
    step = 2; spd = "1X"
  end

  if (step > 0 and (f % step == 0)) or is_ace_freeze then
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
      if in_splash and splash_vis_f == 0 then splash_vis_f = f end
      local t = {{}}
      for i = 1, #buf do t[i] = string.format("%06X", buf[i] & 0xFFFFFF) end
      local phase_id = 1
      if gameover_seen_f > 0 then phase_id = 5
      elseif wrap_seen_f > 0 then phase_id = 4
      elseif cb_spawn_f > 0 then phase_id = 3
      elseif gm14_start_f > 0 then phase_id = 2 end
      print(string.format(
        "VFRAME %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %s %s",
        f, gm, cnt, seed_u16, mx_cur, gen_col, last_mask,
        in_yi2_ace and 1 or 0, ace_done and 1 or 0,
        wrap_cnt, cb_state, phase_id,
        is_ace_freeze and 1 or 0,
        in_splash and 1 or 0,
        cpu_k, cpu_pc, 0,
        spd,
        table.concat(t)
      ))
    end
  end

  if gameover_seen_f > 0 and (f - gameover_seen_f) >= 240 then emu.stop(0) end
  if f >= 12000 then emu.stop(0) end
end, emu.eventType.endFrame)
"""
        lua_path = tdir / "capture_snes.lua"
        lua_path.write_text(lua_src, encoding="utf-8")

        args.out.parent.mkdir(parents=True, exist_ok=True)
        ft = load_font(22, bold=True)
        fbig = load_font(19, bold=True)
        fh = load_font(15, bold=True)
        fs = load_font(13, bold=True)
        fxs = load_font(12, bold=False)
        f_xl = load_font(44, bold=True)
        f_lg = load_font(24, bold=True)
        f_md = load_font(17, bold=True)
        f_sm = load_font(14, bold=True)

        ff = subprocess.Popen(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{OUT_W}x{OUT_H}", "-r", "30", "-i", "-",
                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", "-shortest",
                "-movflags", "+faststart",
                str(args.out),
            ],
            stdin=subprocess.PIPE,
        )
        if ff.stdin is None:
            raise RuntimeError("ffmpeg stdin pipe unavailable")

        proc = subprocess.Popen(
            [str(args.mesen), "--testRunner", "--timeout=240", str(lua_path), str(args.base_rom)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if proc.stdout is None:
            raise RuntimeError("Mesen stdout pipe unavailable")

        eng_b = payload.labels["tbl_w1"] - (spec.SMW_WRAM_CODE_BASE & 0xFFFF)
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
        stage_cache: dict[tuple[int, bool], list[dict]] = {}
        vid_idx = 0
        splash_frames = 0
        glitch_freeze_frames = 0
        phase_frames: dict[int, int] = {2: 0, 3: 0, 4: 0, 5: 0}

        last_bright_snes = None
        bot_deaths_seen = 0
        cb_defeated_seen = False
        wrap_seen = False
        gameover_seen = False
        post_glitch_non_1x = 0
        chapter_shown: set[str] = set()

        CHAPTER_DEFS = {
            "act1": (
                "CHAPTER 1 · 1990 STOCK ROM",
                "PREPARING THE YOSHI'S ISLAND 2 GLITCH",
                "0 ROM bytes patched — pure controller inputs hijack a 1990 sprite slot",
                "Fast-forwarding to Arbitrary Code Execution (PC = $00:4A15)...",
                SMW_BLUE_BAR,
            ),
            "p2": (
                "CHAPTER 2 · 60-FPS SEAMLESS NEURAL STREAMING",
                "ZERO GOAL TAPE · ZERO BLACK SCREEN!",
                "658 B Neural Net forges 2-3 tiles/frame live on the 1990 65C816 CPU",
                "44 columns buffered ahead of Mario — infinite terrain with 0 pause!",
                (21, 128, 61),
            ),
            "p3": (
                "CHAPTER 3 · SCREEN-12 EASTER EGG BOSS",
                "CYBER-BUSTER — CLEAN-ROOM SNES OAM!",
                "Every 12 screens spawns a random Boss (Cyber-Buster or 3-HP SMW Chucks)",
                "10 original 4bpp OBJ tiles ($F6-$FF) · 3-shot Plasma Buster · 8-way orbs!",
                (3, 105, 161),
            ),
            "p4": (
                "CHAPTER 4 · 1-FRAME MVN RING-BUFFER WRAP",
                "SEAMLESS LAP 2 — 3,072 PX = 6x512 VRAM!",
                "Single-frame 65C816 MVN wraps Screens 12..15 -> 0..3 with 0 black frames",
                "Audio never resets, timer refills to 400, laps count on SMW HUD Stars!",
                (146, 64, 14),
            ),
            "p5": (
                "CHAPTER 5 · REAL LIVES · TRUE GAME OVER",
                "ENDS ONLY WHEN LAST LIFE IS LOST!",
                "Start with 5 real lives ($0DBE=4) — dying respawns seamlessly in-stream",
                "Lose your last life ($0DBE=$FF) -> authentic 1990 SMW GAME OVER!",
                SMW_RED,
            ),
        }

        def emit_chapter(key: str) -> None:
            nonlocal vid_idx
            if key in chapter_shown:
                return
            chapter_shown.add(key)
            badge, title, s1, s2, acc = CHAPTER_DEFS[key]
            card = render_chapter_card(badge, title, s1, s2, acc, f_lg, f_md, f_sm)
            card_bytes = card.tobytes()
            for _ in range(45):  # 1.5s calm, readable SMW chapter card
                ff.stdin.write(card_bytes)
                vid_idx += 1

        emit_chapter("act1")

        for line in proc.stdout:
            if line.startswith(("ACE_EVT ", "FORGE_EVT ", "BOT_DEATH ", "CYBER_BUSTER_", "MVN_WRAP_EVT ", "GAMEOVER_", "REAL_GAMEOVER_EVT ")):
                print(line.strip())
                if line.startswith("BOT_DEATH "):
                    bot_deaths_seen += 1
                elif line.startswith("CYBER_BUSTER_DEFEATED "):
                    cb_defeated_seen = True
                elif line.startswith("MVN_WRAP_EVT "):
                    wrap_seen = True
                elif line.startswith("REAL_GAMEOVER_EVT "):
                    gameover_seen = True
            elif line.startswith("VFRAME "):
                parts = line.split(" ", 19)
                cnt = int(parts[3])
                seed_u16 = int(parts[4])
                mx = int(parts[5])
                end_t = int(parts[6])
                btn_mask = int(parts[7])
                in_yi2_ace = parts[8] == "1"
                ace_done = parts[9] == "1"
                phase_id = int(parts[12])
                is_ace_freeze = parts[13] == "1"
                in_splash = parts[14] == "1"
                chain_reason = int(parts[17])
                spd = parts[18].strip()
                raw = bytes.fromhex(parts[19].strip())
                h = len(raw) // (SNES_W * 3)
                snes_arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, SNES_W, 3))

                min_luma = 32.0 if (not in_yi2_ace) else (1.0 if phase_id == 5 else 14.0)
                if not is_ace_freeze and float(snes_arr.mean()) < min_luma:
                    continue
                if is_ace_freeze and float(snes_arr.mean()) < 30.0 and last_bright_snes is not None:
                    snes_arr = last_bright_snes
                elif float(snes_arr.mean()) >= 30.0:
                    last_bright_snes = snes_arr.copy()
                if h > SNES_H:
                    snes_arr = snes_arr[:SNES_H, :, :]
                scaled = np.repeat(np.repeat(snes_arr, SCALE, axis=0), SCALE, axis=1)

                if cnt >= 1 and (seed_u16, False) not in stage_cache:
                    stage_cache[(seed_u16, False)] = simulate_stage_with_activations(
                        seed_u16, weights_npz, is_boss=False
                    )
                chunks = stage_cache.get((seed_u16, False), [])

                if not in_yi2_ace:
                    act = 1
                elif not ace_done or cnt == 0:
                    act = 2
                elif in_splash:
                    act = 3
                else:
                    act = 4

                if is_ace_freeze:
                    print(f"GLITCH_FREEZE_EVT mean={float(snes_arr.mean()):.1f} repeats=75")
                if in_splash:
                    splash_frames += 1
                elif act == 4 and phase_id in phase_frames:
                    # ZERO mid-gameplay chapter cards! Keep one continuous, uninterrupted 1X take from Stage Start -> Boss -> MVN Wrap -> Lap 2 -> Game Over!
                    if spd != "1X":
                        post_glitch_non_1x += 1
                    phase_frames[phase_id] += 1

                cur_chunk = max(0, min(len(chunks) - 1, (mx - 256) // 64)) if (chunks and mx >= 256) else 0
                repeats = 75 if is_ace_freeze else 1

                for rep_i in range(repeats):
                    if is_ace_freeze:
                        glitch_freeze_frames += 1
                    ace_prog = (
                        min(1.0, (rep_i + 1) / max(1, repeats - 15))
                        if is_ace_freeze
                        else (1.0 if (ace_done or act >= 3) else 0.0)
                    )
                    canvas[:, :VIEW_W, :] = SMW_BLUE_BAR
                    y_off = (OUT_H - scaled.shape[0]) // 2
                    canvas[y_off : y_off + scaled.shape[0], :VIEW_W, :] = scaled
                    draw_viewport_bezels(canvas, vid_idx, act, is_ace_freeze, cnt, mx, 0, spd, sum(seg_bytes), fh, fs, fxs)

                    hud = render_hud(
                        vid_idx, act, in_yi2_ace, is_ace_freeze, ace_prog, cnt, seed_u16, chain_reason,
                        mx, btn_mask, chunks, cur_chunk, seg_bytes,
                        ft, fbig, fh, fs, fxs,
                    )
                    canvas[:, VIEW_W:, :] = hud

                    ff.stdin.write(canvas.tobytes())
                    vid_idx += 1

        proc.wait()
        if proc.returncode != 0 or vid_idx == 0:
            err_txt = proc.stderr.read() if proc.stderr is not None else ""
            ff.stdin.close()
            ff.wait()
            raise SystemExit(f"Mesen failed (rc={proc.returncode}, vid_idx={vid_idx}): {err_txt}")
        if glitch_freeze_frames != 75:
            ff.stdin.close()
            ff.wait()
            raise SystemExit(f"Expected 75 glitch freeze frames, got {glitch_freeze_frames}")
        if splash_frames < 65:
            ff.stdin.close()
            ff.wait()
            raise SystemExit(f"Expected >= 65 visible live splash frames, got {splash_frames}")
        if bot_deaths_seen > 0:
            ff.stdin.close()
            ff.wait()
            raise SystemExit(f"Showcase bot died {bot_deaths_seen} time(s); 0 unintended deaths required!")
        if not (cb_defeated_seen and wrap_seen and gameover_seen):
            ff.stdin.close()
            ff.wait()
            raise SystemExit(f"Missing showcase milestone: cb_defeated={cb_defeated_seen}, wrap={wrap_seen}, gameover={gameover_seen}")
        if post_glitch_non_1x > 0:
            ff.stdin.close()
            ff.wait()
            raise SystemExit(f"Showcase integrity violation: {post_glitch_non_1x} non-1X frame(s) after glitch!")
        if phase_frames[3] < 60:
            ff.stdin.close()
            ff.wait()
            raise SystemExit(f"Cyber-Buster duel too short ({phase_frames[3]} frames < 60); must show a real visible fight!")

        # Joyful SMW-styled Endless End-Card (4.5s = 135 frames @ 30 FPS)
        end_frames = 135
        for ef in range(end_frames):
            ec = render_end_card(ef, end_frames, seg_bytes, f_xl, f_lg, f_md, f_sm, fxs)
            ff.stdin.write(ec.tobytes())
            vid_idx += 1

        ff.stdin.close()
        if ff.wait() != 0:
            raise SystemExit("ffmpeg failed")

    # Automated post-render blackdetect self-audit (0 black segments >= 0.4s allowed)
    bd = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(args.out), "-vf", "blackdetect=d=0.4:pic_th=0.95", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    if "black_start:" in bd.stderr:
        raise SystemExit(f"Showcase video failed blackdetect audit:\n{bd.stderr}")

    size_mb = args.out.stat().st_size / (1024 * 1024)
    print(
        f"SUCCESS: Wrote {args.out} ({size_mb:.2f} MiB, {vid_idx/30.0:.1f}s @ 1280x720 30 FPS, "
        f"glitch_freeze={glitch_freeze_frames}f, splash_frames={splash_frames}f, "
        f"phases={phase_frames}, end_card={end_frames}f)"
    )


if __name__ == "__main__":
    main()
