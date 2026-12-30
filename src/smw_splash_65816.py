# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""100% Original 65C816 SNES PPU SMW-Style Splash Screen + Pixel-Bot Giovanni Easter Egg.

Assembles a compact, self-contained 65C816 routine that takes over the 1990 SNES
PPU in Mode 0 (2bpp, 4 colors per palette) with vibrant Super Mario World colors
(Sky Blue backdrop, Sunny Gold, Yoshi Emerald, SMW Red, and crisp 1px arcade
drop-shadow typography), uploads a charming 16x16 16-bit Pixel-Bot Giovanni
Easter Egg sprite + SMW riveted block rail & sparkle star into VRAM ($3000),
writes a full 32x28 tilemap to VRAM ($2000 — 100% overwritten by SMW PrepareLevel),
programs 4 custom SMW-themed CGRAM palettes, and animates a pulsing
"PRESS START TO PLAY" prompt before handing off cleanly to SMW's GameMode $12
PrepareLevel ($00:A59C).

Zero copyrighted Nintendo tiles, fonts, or palettes are used.
"""

from __future__ import annotations

# Clean 8x7 1bpp pixel-art bitmap font (8th scanline auto-zeroed in 65C816;
# expanded to 2bpp outlined arcade typography via ORA $01,S!)
FONT_8X7: dict[str, tuple[int, ...]] = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "A": (0x3C, 0x66, 0x66, 0x7E, 0x66, 0x66, 0x66),
    "B": (0x7C, 0x66, 0x66, 0x7C, 0x66, 0x66, 0x7C),
    "C": (0x3C, 0x66, 0x60, 0x60, 0x60, 0x66, 0x3C),
    "D": (0x78, 0x6C, 0x66, 0x66, 0x66, 0x6C, 0x78),
    "E": (0x7E, 0x60, 0x60, 0x78, 0x60, 0x60, 0x7E),
    "G": (0x3C, 0x66, 0x60, 0x6E, 0x66, 0x66, 0x3E),
    "I": (0x3C, 0x18, 0x18, 0x18, 0x18, 0x18, 0x3C),
    "L": (0x60, 0x60, 0x60, 0x60, 0x60, 0x60, 0x7E),
    "M": (0x63, 0x77, 0x7F, 0x6B, 0x63, 0x63, 0x63),
    "N": (0x66, 0x76, 0x7E, 0x7E, 0x6E, 0x66, 0x66),
    "O": (0x3C, 0x66, 0x66, 0x66, 0x66, 0x66, 0x3C),
    "P": (0x7C, 0x66, 0x66, 0x7C, 0x60, 0x60, 0x60),
    "R": (0x7C, 0x66, 0x66, 0x7C, 0x6C, 0x66, 0x66),
    "S": (0x3C, 0x66, 0x60, 0x3C, 0x06, 0x66, 0x3C),
    "T": (0x7E, 0x18, 0x18, 0x18, 0x18, 0x18, 0x18),
    "U": (0x66, 0x66, 0x66, 0x66, 0x66, 0x66, 0x3C),
    "V": (0x66, 0x66, 0x66, 0x66, 0x66, 0x3C, 0x18),
    "W": (0x63, 0x63, 0x63, 0x6B, 0x7F, 0x77, 0x63),
    "Y": (0x66, 0x66, 0x66, 0x3C, 0x18, 0x18, 0x18),
    "1": (0x18, 0x38, 0x18, 0x18, 0x18, 0x18, 0x7E),
    "4": (0x0C, 0x1C, 0x3C, 0x6C, 0x7E, 0x0C, 0x0C),
    "5": (0x7E, 0x60, 0x7C, 0x06, 0x06, 0x66, 0x3C),
    "6": (0x3C, 0x60, 0x7C, 0x66, 0x66, 0x66, 0x3C),
    "8": (0x3C, 0x66, 0x66, 0x3C, 0x66, 0x66, 0x3C),
    "!": (0x18, 0x18, 0x18, 0x18, 0x18, 0x00, 0x18),
}


def rgb888_to_bgr555(r: int, g: int, b: int) -> int:
    return ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)


def _encode_2bpp_tile(rows: list[str]) -> bytearray:
    out = bytearray()
    for row_s in rows:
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
    return out


def build_emblem_2bpp_tiles() -> bytes:
    """Build 100% original 16x16 Pixel-Bot Giovanni Easter Egg + SMW rail & star (6 tiles = 96 B)."""
    art = [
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
    out = bytearray()
    for ty in range(2):
        for tx in range(2):
            out.extend(_encode_2bpp_tile([art[ty * 8 + y][tx * 8 : tx * 8 + 8] for y in range(8)]))

    # Tile +4: SMW riveted block divider rail
    out.extend(_encode_2bpp_tile([
        "11111111", "33333333", "22322232", "22222222",
        "22222222", "11111111", "........", "........",
    ]))

    # Tile +5: Crisp 8x8 SMW-style sparkle Star
    out.extend(_encode_2bpp_tile([
        "...11...", "..1331..", "11333311", "13322331",
        ".133331.", ".131131.", "131..131", "11....11",
    ]))
    return bytes(out)


def build_splash_data() -> dict[str, bytes | int]:
    """Build compact SMW-themed SNES splash screen tables (100% original, zero Nintendo bytes)."""
    sky = rgb888_to_bgr555(88, 168, 248)  # Authentic vibrant Super Mario World Sky Blue!
    pal_colors = [
        # Pal 0: SMW Title White + Sunny Gold + Deep Outline
        sky, rgb888_to_bgr555(24, 32, 64), rgb888_to_bgr555(248, 208, 32), rgb888_to_bgr555(255, 252, 240),
        # Pal 1: SMW Pulsing Sunny Gold + Red Accent + Deep Outline (PRESS START / Stars!)
        sky, rgb888_to_bgr555(24, 32, 64), rgb888_to_bgr555(232, 56, 32), rgb888_to_bgr555(255, 232, 48),
        # Pal 2: SMW Yoshi Emerald Green + Forest Outline + Bright Lime-White
        sky, rgb888_to_bgr555(16, 64, 24), rgb888_to_bgr555(40, 176, 56), rgb888_to_bgr555(224, 255, 176),
        # Pal 3: 16-bit Pixel-Bot Giovanni Easter Egg (Deep Navy, SMW Red Cap, Warm Cream)
        sky, rgb888_to_bgr555(20, 28, 52), rgb888_to_bgr555(232, 48, 40), rgb888_to_bgr555(255, 248, 224),
    ]
    cgram = bytearray()
    for c in pal_colors:
        cgram.append(c & 0xFF)
        cgram.append((c >> 8) & 0xFF)

    lines: list[tuple[int, int, str, int]] = [
        (7, 7, "SUPER MARIO WORLD", 0),
        (9, 9, "NEURAL ENDLESS", 1),
        (13, 9, "65816 AI LIVE!", 2),
        (15, 6, "4 BIOMES AND BOSSES", 0),
        (17, 8, "GIOVANNI INSIDE!", 2),
        (22, 10, "PRESS START!", 1),
    ]
    used_chars = " " + "".join(sorted({ch for _, _, s, _ in lines for ch in s if ch != " "}))
    char_to_tile = {ch: idx for idx, ch in enumerate(used_chars)}
    emblem_base = len(used_chars)
    border_tile = emblem_base + 4
    star_tile = emblem_base + 5

    font_1bpp = bytearray()
    for ch in used_chars:
        font_1bpp.extend(FONT_8X7[ch])

    emblem_2bpp = build_emblem_2bpp_tiles()

    cmds = bytearray()
    TMAP_BASE = 0x2000

    def add_text(row: int, col: int, text: str, pal: int) -> None:
        vaddr = TMAP_BASE + row * 32 + col
        attr_hi = (pal & 7) << 2
        tiles = [char_to_tile[ch] for ch in text]
        cmds.extend((vaddr & 0xFF, (vaddr >> 8) & 0xFF, attr_hi, len(tiles)))
        cmds.extend(tiles)

    def add_emblem(row: int, col: int) -> None:
        attr_hi = 3 << 2
        for ty in range(2):
            vaddr = TMAP_BASE + (row + ty) * 32 + col
            cmds.extend((vaddr & 0xFF, (vaddr >> 8) & 0xFF, attr_hi, 2))
            cmds.extend([emblem_base + ty * 2 + tx for tx in range(2)])

    def add_star(row: int, col: int, pal: int) -> None:
        vaddr = TMAP_BASE + row * 32 + col
        cmds.extend((vaddr & 0xFF, (vaddr >> 8) & 0xFF, (pal & 7) << 2, 1, star_tile))

    add_star(4, 12, 1)
    add_emblem(4, 15)
    add_star(4, 19, 1)
    for r, c, txt, pal in lines:
        add_text(r, c, txt, pal)
    cmds.extend((0x00, 0x00, 0x00, 0x00))

    # 3 SMW riveted horizontal rails (vaddr_lo, vaddr_hi, attr_hi) drawn by compact 18 B loop!
    bars = bytearray()
    for row, pal in ((2, 2), (11, 0), (19, 2)):
        va = TMAP_BASE + row * 32 + 2
        bars.extend((va & 0xFF, (va >> 8) & 0xFF, (pal & 7) << 2))

    return {
        "cgram": bytes(cgram),
        "font_1bpp": bytes(font_1bpp),
        "emblem_2bpp": emblem_2bpp,
        "cmds": bytes(cmds),
        "bars": bytes(bars),
        "border_tile": border_tile,
    }


def emit_splash_65816(a, splash_data: dict[str, bytes | int]) -> None:
    """Emit ultra-compact zero-WRAM-scratch 65C816 subroutine `show_neural_splash`."""
    border_tile = int(splash_data["border_tile"])
    a.label("show_neural_splash")
    a.op(0x8B)                                    # PHB (save DBR=$7F)
    a.imm8(0xA9, 0x00); a.op(0x48); a.op(0xAB)    # DBR = $00 (all PPU/MMIO regs are 3-byte abs16!)

    # 1. Force blank & configure Mode 0 (BG1 tilemap @ VRAM $2000, CHR @ VRAM $3000)
    a.imm8(0xA9, 0x80); a.abs16(0x8D, 0x2100)
    for reg in (0x2105, 0x2106, 0x2123, 0x420C, 0x210D, 0x210D, 0x210E, 0x210E):
        a.abs16(0x9C, reg)
    a.imm8(0xA2, 4)
    a.label("sp_zreg_lp"); a.abs16(0x9E, 0x212D); a.op(0xCA); a.rel8(0x10, "sp_zreg_lp")
    a.imm8(0xA9, 0x20); a.abs16(0x8D, 0x2107)     # BG1SC = VRAM $2000 (32x32)
    a.imm8(0xA9, 0x03); a.abs16(0x8D, 0x210B)     # BG12NBA = BG1 CHR @ VRAM $3000
    a.imm8(0xA9, 0x01); a.abs16(0x8D, 0x212C)     # TM = BG1 only
    a.imm8(0xA9, 0x80); a.abs16(0x8D, 0x2115)     # VMAIN = inc +1 after $2119

    # 2. Upload 32-byte SMW CGRAM palette ($2121 = 0)
    a.abs16(0x9C, 0x2121); a.imm8(0xA2, 0x00)
    a.label("sp_pal_lp")
    a.long24(0xBF, "tbl_sp_cgram"); a.abs16(0x8D, 0x2122)
    a.op(0xE8); a.imm8(0xE0, len(splash_data["cgram"])); a.rel8(0xD0, "sp_pal_lp")  # type: ignore[arg-type]

    # 3. Clear BG1 tilemap VRAM $2000..$23FF (1,024 words)
    a.abs16(0x9C, 0x2116); a.imm8(0xA9, 0x20); a.abs16(0x8D, 0x2117)
    a.imm8(0xA0, 0x04)
    a.label("sp_clr_pg")
    a.imm8(0xA2, 0x00)
    a.label("sp_clr_lp")
    a.abs16(0x9C, 0x2118); a.abs16(0x9C, 0x2119); a.op(0xE8); a.rel8(0xD0, "sp_clr_lp")
    a.op(0x88); a.rel8(0xD0, "sp_clr_pg")

    # 4. Upload 8x7 1bpp font -> 8x8 2bpp outlined arcade typography at VRAM $3000!
    a.abs16(0x9C, 0x2116); a.imm8(0xA9, 0x30); a.abs16(0x8D, 0x2117)
    a.imm8(0xC2, 0x10)                            # REP #$10 (16-bit X/Y)
    a.imm16(0xA2, 0x0000)
    a.label("sp_fnt_g")
    a.imm16(0xA0, 7)
    a.label("sp_fnt_lp")
    a.long24(0xBF, "tbl_sp_font")
    a.op(0x48); a.op(0x4A); a.imm8(0x03, 0x01)    # PHA; LSR A; ORA $01,S (1px shadow!)
    a.abs16(0x8D, 0x2118)
    a.op(0x68); a.abs16(0x8D, 0x2119)
    a.op(0xE8); a.op(0x88); a.rel8(0xD0, "sp_fnt_lp")
    a.abs16(0x9C, 0x2118); a.abs16(0x9C, 0x2119)
    a.imm16(0xE0, len(splash_data["font_1bpp"])); a.rel8(0xD0, "sp_fnt_g")  # type: ignore[arg-type]

    # 5. Upload 6 2bpp tiles (16x16 Pixel-Bot Giovanni + SMW rail + Star = 96 B)
    a.imm16(0xA2, 0x0000)
    a.label("sp_emb_lp")
    a.long24(0xBF, "tbl_sp_emblem"); a.abs16(0x8D, 0x2118); a.op(0xE8)
    a.long24(0xBF, "tbl_sp_emblem"); a.abs16(0x8D, 0x2119); a.op(0xE8)
    a.imm16(0xE0, len(splash_data["emblem_2bpp"])); a.rel8(0xD0, "sp_emb_lp")  # type: ignore[arg-type]

    # 6a. Draw 3 SMW riveted horizontal rails (28 tiles each) from compact 9-byte table!
    a.imm16(0xA2, 0x0000)
    a.label("sp_bar_lp")
    a.long24(0xBF, "tbl_sp_bars"); a.abs16(0x8D, 0x2116); a.op(0xE8)
    a.long24(0xBF, "tbl_sp_bars"); a.abs16(0x8D, 0x2117); a.op(0xE8)
    a.long24(0xBF, "tbl_sp_bars"); a.op(0x48); a.op(0xE8)  # Push attr ($01,S)
    a.imm16(0xA0, 28)
    a.label("sp_b28_lp")
    a.imm8(0xA9, border_tile); a.abs16(0x8D, 0x2118)
    a.imm8(0xA3, 0x01); a.abs16(0x8D, 0x2119)
    a.op(0x88); a.rel8(0xD0, "sp_b28_lp")
    a.op(0x68); a.imm16(0xE0, len(splash_data["bars"])); a.rel8(0xD0, "sp_bar_lp")  # type: ignore[arg-type]

    # 6b. Execute compact tilemap command stream -> VRAM $2000..$23FF (stack-relative attr + Y len!)
    a.imm16(0xA2, 0x0000)
    a.label("sp_cmd_lp")
    a.long24(0xBF, "tbl_sp_cmds"); a.abs16(0x8D, 0x2116); a.op(0xE8)
    a.long24(0xBF, "tbl_sp_cmds"); a.abs16(0x8D, 0x2117); a.op(0xE8)
    a.long24(0xBF, "tbl_sp_cmds"); a.op(0x48); a.op(0xE8)  # Push attr ($01,S)
    a.long24(0xBF, "tbl_sp_cmds"); a.op(0xE8)
    a.imm8(0xC9, 0x00); a.rel8(0xF0, "sp_cmd_done")
    a.imm8(0xC2, 0x20); a.imm16(0x29, 0x00FF); a.op(0xA8); a.imm8(0xE2, 0x20)
    a.label("sp_tile_lp")
    a.long24(0xBF, "tbl_sp_cmds"); a.abs16(0x8D, 0x2118); a.op(0xE8)
    a.imm8(0xA3, 0x01); a.abs16(0x8D, 0x2119)
    a.op(0x88); a.rel8(0xD0, "sp_tile_lp")
    a.op(0x68); a.rel8(0x80, "sp_cmd_lp")

    a.label("sp_cmd_done")
    a.op(0x68)
    a.imm8(0xE2, 0x10)                            # SEP #$10 (8-bit X/Y)

    # 7. Turn screen ON ($0F) + enable AutoJoy ($4200 = $01, NMI stays off!)
    a.imm8(0xA9, 0x01); a.abs16(0x8D, 0x4200)
    a.imm8(0xA9, 0x0F); a.abs16(0x8D, 0x2100)

    # 8. VBlank-synced display loop using 8-bit X as frame counter (zero WRAM scratch!)
    a.imm8(0xA2, 0x00)
    a.label("sp_wait_vbl_off")
    a.abs16(0x2C, 0x4212); a.rel8(0x30, "sp_wait_vbl_off")  # BIT $4212; BMI
    a.label("sp_wait_vbl_on")
    a.abs16(0x2C, 0x4212); a.rel8(0x10, "sp_wait_vbl_on")   # BIT $4212; BPL

    a.imm8(0xA9, 0x07); a.abs16(0x8D, 0x2121)
    a.op(0x8A); a.imm8(0x29, 0x10); a.rel8(0xF0, "sp_pulse_hi")
    gold_c = rgb888_to_bgr555(248, 192, 16)
    a.imm8(0xA9, gold_c & 0xFF); a.abs16(0x8D, 0x2122)
    a.imm8(0xA9, (gold_c >> 8) & 0xFF); a.abs16(0x8D, 0x2122)
    a.rel8(0x80, "sp_pulse_done")
    a.label("sp_pulse_hi")
    hi_c = rgb888_to_bgr555(255, 252, 224)
    a.imm8(0xA9, hi_c & 0xFF); a.abs16(0x8D, 0x2122)
    a.imm8(0xA9, (hi_c >> 8) & 0xFF); a.abs16(0x8D, 0x2122)
    a.label("sp_pulse_done")

    a.op(0xE8)
    a.imm8(0xE0, 0x2D); a.rel8(0x90, "sp_wait_vbl_off")
    a.label("sp_wait_joy")
    a.abs16(0xAD, 0x4212); a.op(0x4A); a.rel8(0xB0, "sp_wait_joy")
    a.abs16(0xAD, 0x4219); a.imm8(0x29, 0x10); a.rel8(0xD0, "sp_exit")
    a.imm8(0xE0, 0x96); a.rel8(0x90, "sp_wait_vbl_off")

    a.label("sp_exit")
    a.imm8(0xA9, 0x80); a.abs16(0x8D, 0x2100)
    a.abs16(0x9C, 0x4200)
    a.op(0xAB)                                    # PLB (restore DBR=$7F)
    a.op(0x60)
