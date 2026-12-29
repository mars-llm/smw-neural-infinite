# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""100% Original 65C816 SNES PPU Pixel-Art Splash Screen ("NEURAL SMW").

Assembles a compact, self-contained 65C816 routine that takes over the 1990 SNES
PPU in Mode 0 (2bpp, 4 colors per palette), uploads a custom 24x24 Pixel-Art
Neural-Chip emblem + clean 8x8 bitmap font into VRAM ($1000), writes a full
32x28 tilemap to VRAM ($0000), programs custom CGRAM palettes ($2121/$2122),
and animates a glowing "PRESS START TO PLAY" screen before handing off cleanly
to SMW's GameMode $12 PrepareLevel ($00:A59C).

Zero copyrighted Nintendo tiles, fonts, or palettes are used.
"""

from __future__ import annotations

# Clean 8x8 1bpp pixel-art bitmap font (uppercase + digits + punctuation)
FONT_8X8: dict[str, tuple[int, ...]] = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "A": (0x3C, 0x66, 0x66, 0x7E, 0x66, 0x66, 0x66, 0x00),
    "B": (0x7C, 0x66, 0x66, 0x7C, 0x66, 0x66, 0x7C, 0x00),
    "C": (0x3C, 0x66, 0x60, 0x60, 0x60, 0x66, 0x3C, 0x00),
    "D": (0x78, 0x6C, 0x66, 0x66, 0x66, 0x6C, 0x78, 0x00),
    "E": (0x7E, 0x60, 0x60, 0x78, 0x60, 0x60, 0x7E, 0x00),
    "F": (0x7E, 0x60, 0x60, 0x78, 0x60, 0x60, 0x60, 0x00),
    "G": (0x3C, 0x66, 0x60, 0x6E, 0x66, 0x66, 0x3E, 0x00),
    "H": (0x66, 0x66, 0x66, 0x7E, 0x66, 0x66, 0x66, 0x00),
    "I": (0x3C, 0x18, 0x18, 0x18, 0x18, 0x18, 0x3C, 0x00),
    "J": (0x1E, 0x0C, 0x0C, 0x0C, 0x6C, 0x6C, 0x38, 0x00),
    "K": (0x66, 0x6C, 0x78, 0x70, 0x78, 0x6C, 0x66, 0x00),
    "L": (0x60, 0x60, 0x60, 0x60, 0x60, 0x60, 0x7E, 0x00),
    "M": (0x63, 0x77, 0x7F, 0x6B, 0x63, 0x63, 0x63, 0x00),
    "N": (0x66, 0x76, 0x7E, 0x7E, 0x6E, 0x66, 0x66, 0x00),
    "O": (0x3C, 0x66, 0x66, 0x66, 0x66, 0x66, 0x3C, 0x00),
    "P": (0x7C, 0x66, 0x66, 0x7C, 0x60, 0x60, 0x60, 0x00),
    "R": (0x7C, 0x66, 0x66, 0x7C, 0x6C, 0x66, 0x66, 0x00),
    "S": (0x3C, 0x66, 0x60, 0x3C, 0x06, 0x66, 0x3C, 0x00),
    "T": (0x7E, 0x18, 0x18, 0x18, 0x18, 0x18, 0x18, 0x00),
    "U": (0x66, 0x66, 0x66, 0x66, 0x66, 0x66, 0x3C, 0x00),
    "V": (0x66, 0x66, 0x66, 0x66, 0x66, 0x3C, 0x18, 0x00),
    "W": (0x63, 0x63, 0x63, 0x6B, 0x7F, 0x77, 0x63, 0x00),
    "X": (0x66, 0x66, 0x3C, 0x18, 0x3C, 0x66, 0x66, 0x00),
    "Y": (0x66, 0x66, 0x66, 0x3C, 0x18, 0x18, 0x18, 0x00),
    "0": (0x3C, 0x66, 0x6E, 0x76, 0x66, 0x66, 0x3C, 0x00),
    "1": (0x18, 0x38, 0x18, 0x18, 0x18, 0x18, 0x7E, 0x00),
    "2": (0x3C, 0x66, 0x06, 0x1C, 0x30, 0x60, 0x7E, 0x00),
    "4": (0x0C, 0x1C, 0x3C, 0x6C, 0x7E, 0x0C, 0x0C, 0x00),
    "5": (0x7E, 0x60, 0x7C, 0x06, 0x06, 0x66, 0x3C, 0x00),
    "6": (0x3C, 0x60, 0x7C, 0x66, 0x66, 0x66, 0x3C, 0x00),
    "8": (0x3C, 0x66, 0x66, 0x3C, 0x66, 0x66, 0x3C, 0x00),
    "9": (0x3C, 0x66, 0x66, 0x3E, 0x06, 0x66, 0x3C, 0x00),
    "-": (0x00, 0x00, 0x00, 0x7E, 0x00, 0x00, 0x00, 0x00),
    ":": (0x00, 0x18, 0x18, 0x00, 0x18, 0x18, 0x00, 0x00),
    "!": (0x18, 0x18, 0x18, 0x18, 0x18, 0x00, 0x18, 0x00),
    ">": (0x60, 0x30, 0x18, 0x0C, 0x18, 0x30, 0x60, 0x00),
    "<": (0x0C, 0x18, 0x30, 0x60, 0x30, 0x18, 0x0C, 0x00),
    ".": (0x00, 0x00, 0x00, 0x00, 0x00, 0x18, 0x18, 0x00),
    "=": (0x00, 0x00, 0x7E, 0x00, 0x7E, 0x00, 0x00, 0x00),
}

# Ordered character set -> tile indices 0..39
CHAR_LIST: str = "".join(FONT_8X8.keys())
CHAR_TO_TILE: dict[str, int] = {ch: idx for idx, ch in enumerate(CHAR_LIST)}
EMBLEM_BASE_TILE: int = len(CHAR_LIST)  # 40..48 (3x3 = 9 tiles, 24x24 px multi-color Neural-Chip emblem!)
BORDER_TILE: int = EMBLEM_BASE_TILE + 9  # 49: horizontal circuit bar


def rgb888_to_bgr555(r: int, g: int, b: int) -> int:
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


def build_emblem_2bpp_tiles() -> bytes:
    """Build a 24x24 (3x3 tiles) 2bpp SNES pixel-art Neural-Chip emblem (values 0..3)."""
    # 24x24 pixel art: SNES chip package with IC pins (color 1=emerald), glowing frame (color 2=cyan),
    # and bright neural network nodes + synapses inside (color 3=white)!
    art = [
        "....1..1..1..1..1..1....",
        "....1..1..1..1..1..1....",
        "...222222222222222222...",
        "..22111111111111111122..",
        "112100000000000000001211",
        "..21003300000000330012..",
        "..21003320000002330012..",
        "112100000203302000001211",
        "..21000000333300000012..",
        "..21003322333322330012..",
        "112100330033330033001211",
        "..21000002033020000012..",
        "..21000020000002000012..",
        "112100330003300033001211",
        "..21003322033022330012..",
        "..21000000222200000012..",
        "112100000000000000001211",
        "..21001122222222110012..",
        "..21000000000000000012..",
        "112100000000000000001211",
        "..22111111111111111122..",
        "...222222222222222222...",
        "....1..1..1..1..1..1....",
        "....1..1..1..1..1..1....",
    ]
    out = bytearray()
    for ty in range(3):
        for tx in range(3):
            for y in range(8):
                row_s = art[ty * 8 + y][tx * 8 : tx * 8 + 8]
                bp0, bp1 = 0, 0
                for x, ch in enumerate(row_s):
                    val = int(ch) if ch.isdigit() else 0
                    bit = 7 - x
                    if val & 1:
                        bp0 |= 1 << bit
                    if val & 2:
                        bp1 |= 1 << bit
                out.append(bp0)
                out.append(bp1)
    # Append tile 49: sleek 2bpp horizontal circuit divider bar
    bar = [
        (0x00, 0x00), (0x00, 0x00), (0xFF, 0x00), (0x00, 0xFF),
        (0xFF, 0x00), (0x00, 0x00), (0x00, 0x00), (0x00, 0x00),
    ]
    for bp0, bp1 in bar:
        out.append(bp0)
        out.append(bp1)
    return bytes(out)


def build_splash_data() -> dict[str, bytes]:
    """Build compact SNES splash screen data tables (100% original, zero Nintendo bytes)."""
    # 1. CGRAM palette (3 Mode-0 BG1 palettes x 4 colors = 12 colors = 24 bytes)
    pal_colors = [
        # Pal 0 (Cyan/White headline + Neural Chip emblem)
        rgb888_to_bgr555(10, 16, 28),
        rgb888_to_bgr555(16, 185, 129),
        rgb888_to_bgr555(56, 189, 248),
        rgb888_to_bgr555(248, 250, 252),
        # Pal 1 (Gold / Amber highlight)
        rgb888_to_bgr555(10, 16, 28),
        rgb888_to_bgr555(217, 119, 6),
        rgb888_to_bgr555(250, 204, 21),
        rgb888_to_bgr555(255, 255, 255),
        # Pal 2 (Emerald Green status)
        rgb888_to_bgr555(10, 16, 28),
        rgb888_to_bgr555(5, 150, 105),
        rgb888_to_bgr555(74, 222, 128),
        rgb888_to_bgr555(220, 252, 231),
    ]
    cgram = bytearray()
    for c in pal_colors:
        cgram.append(c & 0xFF)
        cgram.append((c >> 8) & 0xFF)

    # 2. Compact 1bpp font (only chars used on splash!) + RLE bars -> saves ~160 B!
    lines: list[tuple[int, int, str, int]] = [
        (8, 11, "NEURAL SMW", 0),
        (10, 6, "65C816 NEURAL LIVE!", 1),
        (14, 5, "1990 SNES PER-TILE NN", 2),
        (16, 6, "16-24-10 ON 5A22 CPU", 0),
        (18, 8, "4 BIOMES ENDLESS", 0),
        (22, 5, "> PRESS START TO PLAY <", 1),
    ]
    used_chars = " " + "".join(sorted({ch for _, _, s, _ in lines for ch in s if ch != " "}))
    char_to_tile = {ch: idx for idx, ch in enumerate(used_chars)}
    emblem_base = len(used_chars)
    border_tile = emblem_base + 9

    font_1bpp = bytearray()
    for ch in used_chars:
        font_1bpp.extend(FONT_8X8[ch])

    # 3. 2bpp emblem + divider bar (10 tiles x 16 B = 160 B)
    emblem_2bpp = build_emblem_2bpp_tiles()

    # 4. Compact row-command tilemap stream (bit 7 of len = RLE repeat single tile!)
    cmds = bytearray()

    def add_text(row: int, col: int, text: str, pal: int) -> None:
        vaddr = row * 32 + col
        attr_hi = (pal & 7) << 2
        tiles = [char_to_tile[ch] for ch in text]
        cmds.extend((vaddr & 0xFF, (vaddr >> 8) & 0xFF, attr_hi, len(tiles)))
        cmds.extend(tiles)

    def add_bar(row: int, pal: int) -> None:
        vaddr = row * 32 + 2
        attr_hi = (pal & 7) << 2
        cmds.extend((vaddr & 0xFF, (vaddr >> 8) & 0xFF, attr_hi, 0x80 | 28, border_tile))

    def add_emblem(row: int, col: int) -> None:
        for ty in range(3):
            vaddr = (row + ty) * 32 + col
            cmds.extend((vaddr & 0xFF, (vaddr >> 8) & 0xFF, 0x00, 3))
            cmds.extend([emblem_base + ty * 3 + tx for tx in range(3)])

    add_bar(2, 0)
    add_emblem(4, 14)
    for r, c, txt, pal in lines[:2]:
        add_text(r, c, txt, pal)
    add_bar(12, 2)
    for r, c, txt, pal in lines[2:5]:
        add_text(r, c, txt, pal)
    add_bar(20, 0)
    for r, c, txt, pal in lines[5:]:
        add_text(r, c, txt, pal)
    cmds.extend((0x00, 0x00, 0x00, 0x00))  # terminator (len == 0)

    return {
        "cgram": bytes(cgram),
        "font_1bpp": bytes(font_1bpp),
        "emblem_2bpp": emblem_2bpp,
        "cmds": bytes(cmds),
    }


def emit_splash_65816(a, splash_data: dict[str, bytes]) -> None:
    """Emit the 65C816 subroutine `show_neural_splash` (called with DBR=$7F, 8-bit A/X/Y)."""
    # Entered in 8-bit A/X/Y with NMI disabled ($4200=$00), DBR=$7F, PBR=$7F or $0F.
    # Uses $7F:B058..$7F:B05D as scratch (disjoint from ST_* at $B000..$B057).
    S_PTR_LO = 0xB058
    S_PTR_HI = 0xB059
    S_ATTR = 0xB05A
    S_LEN = 0xB05B
    S_FRM = 0xB05C
    S_WAIT = 0xB05D

    a.label("show_neural_splash")
    # 1. Force blank & configure Mode 0 (BG1 2bpp, tilemap $0000, chr $1000)
    a.imm8(0xA9, 0x80); a.long24(0x8F, 0x002100)  # INIDISP = Force Blank
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x002105)  # BGMODE = Mode 0 (2bpp)
    a.long24(0x8F, 0x002106)                      # MOSAIC = 0 (clear SMW iris/pixelation fade!)
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x002107)  # BG1SC = VRAM $0000 (32x32)
    a.imm8(0xA9, 0x01); a.long24(0x8F, 0x00210B)  # BG12NBA = BG1 CHR @ VRAM $1000
    a.imm8(0xA9, 0x01); a.long24(0x8F, 0x00212C)  # TM = BG1 only
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x00212D)  # TS = 0
    a.long24(0x8F, 0x002123)                      # W12SEL = disable SMW iris window mask!
    a.long24(0x8F, 0x00212E)                      # TMW = 0 (no main-screen window clipping)
    a.long24(0x8F, 0x00212F)                      # TSW = 0
    a.long24(0x8F, 0x002130)                      # CGWSEL = normal color output
    a.long24(0x8F, 0x002131)                      # CGADSUB = disable color math
    a.long24(0x8F, 0x00420C)                      # HDMAEN = disable SMW HDMA iris/gradient!
    a.long24(0x8F, 0x00210D); a.long24(0x8F, 0x00210D)  # BG1HOFS = 0
    a.long24(0x8F, 0x00210E); a.long24(0x8F, 0x00210E)  # BG1VOFS = 0
    a.imm8(0xA9, 0x80); a.long24(0x8F, 0x002115)  # VMAIN = inc +1 after high byte ($2119)

    # 2. Upload 24-byte CGRAM palette ($2121 = 0)
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x002121)
    a.imm8(0xA2, 0x00)
    a.label("sp_pal_lp")
    a.long24(0xBF, "tbl_sp_cgram")  # LDA.l tbl_sp_cgram,X
    a.long24(0x8F, 0x002122)
    a.op(0xE8)
    a.imm8(0xE0, len(splash_data["cgram"]))
    a.rel8(0xD0, "sp_pal_lp")

    # 3. Clear BG1 tilemap VRAM $0000..$03FF (1,024 words = 4 pages of 256 words)
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x002116); a.long24(0x8F, 0x002117)
    a.imm8(0xA0, 0x04)
    a.label("sp_clr_pg")
    a.imm8(0xA2, 0x00)
    a.label("sp_clr_lp")
    a.imm8(0xA9, 0x00)
    a.long24(0x8F, 0x002118)
    a.long24(0x8F, 0x002119)
    a.op(0xE8)
    a.rel8(0xD0, "sp_clr_lp")
    a.op(0x88)
    a.rel8(0xD0, "sp_clr_pg")

    # 4. Upload 40 1bpp font chars -> 2bpp VRAM $1000 (color 3 = both bitplanes equal!)
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x002116)
    a.imm8(0xA9, 0x10); a.long24(0x8F, 0x002117)  # VRAM word $1000
    a.imm8(0xC2, 0x10)                            # REP #$10 (16-bit X/Y)
    a.imm16(0xA2, 0x0000)
    a.label("sp_fnt_lp")
    a.long24(0xBF, "tbl_sp_font")                 # LDA.l tbl_sp_font,X
    a.long24(0x8F, 0x002118)                      # bp0
    a.long24(0x8F, 0x002119)                      # bp1 = bp0 -> color 3!
    a.op(0xE8)
    a.imm16(0xE0, len(splash_data["font_1bpp"]))
    a.rel8(0xD0, "sp_fnt_lp")

    # 5. Upload 10 2bpp pixel-art emblem + divider bar tiles (160 B -> 80 words)
    a.imm16(0xA2, 0x0000)
    a.label("sp_emb_lp")
    a.long24(0xBF, "tbl_sp_emblem")
    a.long24(0x8F, 0x002118)
    a.op(0xE8)
    a.long24(0xBF, "tbl_sp_emblem")
    a.long24(0x8F, 0x002119)
    a.op(0xE8)
    a.imm16(0xE0, len(splash_data["emblem_2bpp"]))
    a.rel8(0xD0, "sp_emb_lp")

    # 6. Execute compact tilemap command stream (bit 7 = RLE repeat!) -> VRAM $0000..$03FF
    a.imm16(0xA2, 0x0000)
    a.label("sp_cmd_lp")
    a.long24(0xBF, "tbl_sp_cmds"); a.long24(0x8F, 0x002116); a.op(0xE8)
    a.long24(0xBF, "tbl_sp_cmds"); a.long24(0x8F, 0x002117); a.op(0xE8)
    a.long24(0xBF, "tbl_sp_cmds"); a.abs16(0x8D, S_ATTR); a.op(0xE8)
    a.long24(0xBF, "tbl_sp_cmds"); a.op(0xE8)
    a.imm8(0xC9, 0x00)            # Restore Z & N flags for A after INX!
    a.rel8(0xF0, "sp_cmd_done")
    a.rel8(0x30, "sp_rle_cmd")
    a.abs16(0x8D, S_LEN)
    a.label("sp_tile_lp")
    a.long24(0xBF, "tbl_sp_cmds"); a.long24(0x8F, 0x002118); a.op(0xE8)
    a.abs16(0xAD, S_ATTR); a.long24(0x8F, 0x002119)
    a.abs16(0xCE, S_LEN); a.rel8(0xD0, "sp_tile_lp")
    a.rel8(0x80, "sp_cmd_lp")
    a.label("sp_rle_cmd")
    a.imm8(0x29, 0x7F); a.abs16(0x8D, S_LEN)
    a.long24(0xBF, "tbl_sp_cmds"); a.abs16(0x8D, S_WAIT); a.op(0xE8)
    a.label("sp_rle_lp")
    a.abs16(0xAD, S_WAIT); a.long24(0x8F, 0x002118)
    a.abs16(0xAD, S_ATTR); a.long24(0x8F, 0x002119)
    a.abs16(0xCE, S_LEN); a.rel8(0xD0, "sp_rle_lp")
    a.rel8(0x80, "sp_cmd_lp")

    a.label("sp_cmd_done")
    a.imm8(0xE2, 0x10)  # SEP #$10 (back to 8-bit X/Y)

    # 7. Turn screen ON (full brightness $0F) + enable AutoJoy ($4200 = $01, NMI stays off!)
    a.imm8(0xA9, 0x01); a.long24(0x8F, 0x004200)
    a.imm8(0xA9, 0x0F); a.long24(0x8F, 0x002100)

    # 8. VBlank-synced display loop (~160 frames = 2.6s, or exits on START after 45 frames)
    #    Animates palette 1 color 3 (PRESS START gold pulse!) during VBlank!
    a.imm8(0xA9, 0x00); a.abs16(0x8D, S_FRM)
    a.label("sp_wait_vbl_off")
    a.long24(0xAF, 0x004212)  # HVBJOY bit 7 = VBlank
    a.imm8(0x29, 0x80)
    a.rel8(0xD0, "sp_wait_vbl_off")
    a.label("sp_wait_vbl_on")
    a.long24(0xAF, 0x004212)
    a.imm8(0x29, 0x80)
    a.rel8(0xF0, "sp_wait_vbl_on")

    # Pulse "PRESS START" color (CGRAM index 7) every 16 frames
    a.imm8(0xA9, 0x07); a.long24(0x8F, 0x002121)
    a.abs16(0xAD, S_FRM)
    a.imm8(0x29, 0x10)
    a.rel8(0xF0, "sp_pulse_hi")
    # Dim gold (#D97706)
    dim_c = rgb888_to_bgr555(217, 119, 6)
    a.imm8(0xA9, dim_c & 0xFF); a.long24(0x8F, 0x002122)
    a.imm8(0xA9, (dim_c >> 8) & 0xFF); a.long24(0x8F, 0x002122)
    a.rel8(0x80, "sp_pulse_done")
    a.label("sp_pulse_hi")
    # Bright white-gold (#FEF08A)
    hi_c = rgb888_to_bgr555(254, 240, 138)
    a.imm8(0xA9, hi_c & 0xFF); a.long24(0x8F, 0x002122)
    a.imm8(0xA9, (hi_c >> 8) & 0xFF); a.long24(0x8F, 0x002122)
    a.label("sp_pulse_done")

    a.abs16(0xEE, S_FRM)
    a.abs16(0xAD, S_FRM)
    a.imm8(0xC9, 0x2D)        # Min 45 frames (~0.75s) before accepting START
    a.rel8(0x90, "sp_wait_vbl_off")
    # Wait for SNES Auto-Joypad Read ($4212 bit 0 == 0) before reading $4219!
    a.label("sp_wait_joy")
    a.long24(0xAF, 0x004212)
    a.imm8(0x29, 0x01)
    a.rel8(0xD0, "sp_wait_joy")
    # Check if START ($4219 bit 4 = $10) pressed by player -> exit immediately!
    a.long24(0xAF, 0x004219)
    a.imm8(0x29, 0x10)
    a.rel8(0xD0, "sp_exit")
    # Auto-exit after 150 frames (~2.5s) for smooth showcase flow
    a.abs16(0xAD, S_FRM)
    a.imm8(0xC9, 0x96)        # 150 frames = 2.5s
    a.rel8(0x90, "sp_wait_vbl_off")

    a.label("sp_exit")
    a.imm8(0xA9, 0x80); a.long24(0x8F, 0x002100)  # Force Blank before returning to SMW PrepareLevel!
    a.imm8(0xA9, 0x00); a.long24(0x8F, 0x004200)  # NMI off again (restored by caller)
    a.op(0x60)                                    # RTS
