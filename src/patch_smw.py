# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Mode 2: Clean-Room Multi-Region Dynamic Signature Patcher for Super Mario World.

Supports stock 512 KiB Slow LoROM cartridges across ALL regions:
  - USA (SHVC-MW, region 0x01)
  - Japan 1990 (SHVC-MW, region 0x00)
  - Europe / PAL (SNSP-MW Rev 0 & Rev 1, region 0x02)
in both headerless .sfc (524,288 B) and SMC-headered .smc (524,800 B) formats.

Instead of hardcoding a single SHA-1 or region-specific offsets, this patcher:
  1. Validates the SNES LoROM header title ("SUPER MARIOWORLD     ") and checksum.
  2. Scans Bank $00 for the unique GameMode dispatcher (`LDA $0100; JSL ExecutePtr`:
     `AD 00 01 22 ?? ?? 00`) to resolve the exact GM $0B, GM $0C, and GM $12 table entries.
  3. Dynamically locates unused $FF caves in Bank $00 (>= 26 B) and Banks $0F..$06
     (>= payload length) and relocates the 65C816 Per-Tile Neural Engine cleanly.
  4. Patches 6 bytes in the GameMode table, writes the 26-byte triple trampoline,
     and recomputes the standard SNES LoROM checksum.

Zero copyrighted Nintendo ROM bytes are stored in this repository.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import struct

try:
    from . import smw_spec as spec
    from .smw_inram_65816 import SMW65816Payload, build_smw_65816_payload
except ImportError:
    import smw_spec as spec
    from smw_inram_65816 import SMW65816Payload, build_smw_65816_payload

REGION_NAMES: dict[int, str] = {
    0x00: "Japan (NTSC-J)",
    0x01: "USA (NTSC-U)",
    0x02: "Europe (PAL)",
}
PREFERRED_BANK0_TRAMP_ADDR: int = 0xF9F5
BASE_BUNDLE_ORIGIN_24: int = 0x0F8000


@dataclass(frozen=True)
class SMWRomLayout:
    region_code: int
    region_name: str
    revision: int
    gm0b_ptr_off: int
    gm0b_orig_handler: int
    gm12_ptr_off: int
    gm12_orig_handler: int
    gm14_ptr_off: int
    gm14_orig_handler: int
    bank0_tramp_off: int
    bank0_tramp_addr: int
    code_bank: int
    code_addr16: int
    code_file_off: int
    data_bank: int
    data_addr16: int
    data_file_off: int
    kill_mario_24: int = 0x00F606
    init_spr_24: int = 0x07F7D2
    expanded_1mb: bool = False

    @property
    def code_addr24(self) -> int:
        return (self.code_bank << 16) | self.code_addr16

    @property
    def data_addr24(self) -> int:
        return (self.data_bank << 16) | self.data_addr16


def strip_smc_header(raw: bytes) -> tuple[bytes, bool]:
    """Strip an optional 512-byte SMC copier header if present."""
    if len(raw) == spec.SMW_ROM_SIZE + 512:
        return raw[512:], True
    return raw, False


def find_ff_cave(data: bytes, start: int, end: int, min_len: int, guard: int = 16) -> int | None:
    """Find a contiguous run of >= min_len + guard 0xFF bytes and tail-align to preserve leading 0xFF sentinels."""
    i = start
    need = min_len + guard
    while i < end:
        if data[i] == 0xFF:
            j = i
            while j < end and data[j] == 0xFF:
                j += 1
            if j - i >= need:
                return j - min_len
            i = j
        else:
            i += 1
    return None


def discover_smw_layout(rom: bytes, code_len: int, data_len: int) -> SMWRomLayout:
    """Dynamically locate GameMode hooks and 2 unused $FF caves (code + data) in any USA/JP/PAL SMW ROM."""
    if len(rom) != spec.SMW_ROM_SIZE:
        raise ValueError(
            f"Expected {spec.SMW_ROM_SIZE:,} B (.sfc) or {spec.SMW_ROM_SIZE + 512:,} B (.smc) SMW LoROM, got {len(rom):,} B"
        )
    title = rom[0x7FC0:0x7FD5]
    if title != spec.SMW_HEADER_TITLE:
        raise ValueError(f"Not a stock Super Mario World LoROM header (got title {title!r})")

    comp, csum = struct.unpack_from("<HH", rom, 0x7FDC)
    if (comp ^ csum) != 0xFFFF:
        raise ValueError(f"Invalid SNES LoROM checksum header: comp=0x{comp:04X}, sum=0x{csum:04X}")
    calc_sum = (sum(rom) - rom[0x7FDC] - rom[0x7FDD] - rom[0x7FDE] - rom[0x7FDF] + 0x1FE) & 0xFFFF
    if calc_sum != csum:
        raise ValueError(
            f"Corrupt or already-modified input ROM: header checksum 0x{csum:04X} != computed 0x{calc_sum:04X}"
        )

    region_code = rom[0x7FD9]
    revision = rom[0x7FDB]
    region_name = REGION_NAMES.get(region_code, f"Region 0x{region_code:02X}")

    # Locate unique GameMode dispatcher in Bank $00: LDA $0100; JSL ExecutePtr ($00:xxxx)
    bank0 = rom[:0x8000]
    matches: list[int] = []
    pos = 0
    while True:
        idx = bank0.find(b"\xAD\x00\x01\x22", pos)
        if idx == -1 or idx + 7 > 0x7FB0:
            break
        if bank0[idx + 6] == 0x00:
            matches.append(idx)
        pos = idx + 1
    if len(matches) != 1:
        raise ValueError(f"Expected 1 GameMode dispatcher signature in Bank $00, found {len(matches)}")

    gm_table_off = matches[0] + 7
    gm0b_ptr_off = gm_table_off + 0x0B * 2
    gm12_ptr_off = gm_table_off + 0x12 * 2
    gm14_ptr_off = gm_table_off + 0x14 * 2
    if gm14_ptr_off + 2 > 0x7FB0:
        raise ValueError(f"GameMode table offset 0x{gm14_ptr_off:04X} overlaps SNES internal header!")
    gm0b_orig = struct.unpack_from("<H", rom, gm0b_ptr_off)[0]
    gm12_orig = struct.unpack_from("<H", rom, gm12_ptr_off)[0]
    gm14_orig = struct.unpack_from("<H", rom, gm14_ptr_off)[0]
    if gm0b_orig < 0x8000 or gm12_orig < 0x8000 or gm14_orig < 0x8000:
        raise ValueError(
            f"Invalid GameMode pointers: GM$0B=${gm0b_orig:04X}, GM$12=${gm12_orig:04X}, GM$14=${gm14_orig:04X}"
        )
    # Reject already-patched ROMs (GM$12 or GM$14 pointing to a Bank $06-$1F trampoline)
    gm12_target_off = gm12_orig - 0x8000
    if gm12_target_off + 4 <= 0x8000 and bank0[gm12_target_off] in (0x22, 0x5C):
        if 0x06 <= (bank0[gm12_target_off + 3] & 0x7F) <= 0x1F:
            raise ValueError("Input ROM is already patched (GM$12 points to a Bank $06-$1F trampoline). Supply an unmodified stock ROM.")
    gm14_target_off = gm14_orig - 0x8000
    if gm14_target_off + 8 <= 0x8000 and bank0[gm14_target_off] == 0x20 and bank0[gm14_target_off + 3] == 0x22:
        if 0x06 <= (bank0[gm14_target_off + 6] & 0x7F) <= 0x1F:
            raise ValueError("Input ROM is already patched (GM$14 points to a Bank $06-$1F trampoline). Supply an unmodified stock ROM.")

    # Scan from the tail of each bank (or first contiguous $FF cave) in Banks $0F..$06
    if ((BASE_BUNDLE_ORIGIN_24 & 0xFFFF) + code_len) > 0x10000:
        raise ValueError("Code payload crosses 64 KiB bank boundary")
    code_bank = -1
    code_file_off = -1
    for bank in range(0x0F, 0x05, -1):
        b_start = bank * 0x8000
        found = find_ff_cave(rom, b_start, b_start + 0x8000, code_len)
        if found is not None:
            code_bank = bank
            code_file_off = found
            break
    data_bank = -1
    data_file_off = -1
    if code_bank >= 0:
        for bank in range(0x0F, 0x05, -1):
            if bank == code_bank:
                continue
            b_start = bank * 0x8000
            found = find_ff_cave(rom, b_start, b_start + 0x8000, data_len)
            if found is not None:
                data_bank = bank
                data_file_off = found
                break

    # If no contiguous $FF caves exist in 512 KiB (e.g., Europe PAL Rev 0/1), expand cleanly to 1 MiB LoROM (Bank $10)
    expanded_1mb = False
    if code_bank < 0 or data_bank < 0:
        expanded_1mb = True
        code_bank = 0x10
        code_file_off = 0x10 * 0x8000          # $10:8000
        data_bank = 0x10
        data_file_off = 0x10 * 0x8000 + 0x1000 # $10:9000

    # Find Bank $00 trampoline cave: 24 B for 512 KiB USA/JP, or compact 16 B for 1 MiB expanded PAL (fits PAL Rev 1's 22 B cave!)
    tramp_need = 16 if expanded_1mb else 24
    pref_off = PREFERRED_BANK0_TRAMP_ADDR - 0x8000
    if not expanded_1mb and pref_off >= 4 and bank0[pref_off - 4 : pref_off + 24] == b"\xFF" * 28:
        tramp_off = pref_off
    else:
        found = find_ff_cave(bank0, 0x0000, 0x7FB0, tramp_need, guard=4)
        if found is None:
            raise ValueError(f"No >= {tramp_need} B unused $FF cave found in Bank $00")
        tramp_off = found

    # Dynamically discover stock KillMario in Bank $00 (LDA #$90; STA $7D; LDA #$09; STA $1DFB)
    km_sig = b"\xA9\x90\x85\x7D\xA9\x09\x8D\xFB\x1D"
    km_off = bank0.find(km_sig)
    if km_off == -1:
        raise ValueError("Could not locate stock KillMario routine signature in Bank $00; refusing to guess.")
    kill_mario_24 = 0x008000 + km_off

    # Dynamically discover stock InitSpriteTables in Bank $07 (JSL $07:xxxx; JSL $07:yyyy; RTL)
    bank7 = rom[0x38000:0x40000]
    init_spr_24 = -1
    for i in range(len(bank7) - 9):
        if bank7[i] == 0x22 and bank7[i + 3] == 0x07 and bank7[i + 4] == 0x22 and bank7[i + 7] == 0x07 and bank7[i + 8] == 0x6B:
            init_spr_24 = 0x078000 + i
            break
    if init_spr_24 < 0:
        raise ValueError("Could not locate stock InitSpriteTables routine signature in Bank $07; refusing to guess.")

    return SMWRomLayout(
        region_code=region_code,
        region_name=region_name,
        revision=revision,
        gm0b_ptr_off=gm0b_ptr_off,
        gm0b_orig_handler=gm0b_orig,
        gm12_ptr_off=gm12_ptr_off,
        gm12_orig_handler=gm12_orig,
        gm14_ptr_off=gm14_ptr_off,
        gm14_orig_handler=gm14_orig,
        bank0_tramp_off=tramp_off,
        bank0_tramp_addr=0x8000 + tramp_off,
        code_bank=code_bank,
        code_addr16=0x8000 + (code_file_off - code_bank * 0x8000),
        code_file_off=code_file_off,
        data_bank=data_bank,
        data_addr16=0x8000 + (data_file_off - data_bank * 0x8000),
        data_file_off=data_file_off,
        kill_mario_24=kill_mario_24,
        init_spr_24=init_spr_24,
        expanded_1mb=expanded_1mb,
    )


def relocate_payload_split(
    code_and_data: bytes,
    src_origin24: int,
    data_split_off: int,
    code_dst24: int,
    data_dst24: int,
    relocs_16: list[int],
    relocs_24: list[int],
) -> tuple[bytes, bytes]:
    """Relocate 65C816 code & read-only data into two separate ROM banks (code_dst24, data_dst24)."""
    out = bytearray(code_and_data)
    src_code_lo = src_origin24 & 0xFFFF
    src_data_lo = (src_code_lo + data_split_off) & 0xFFFF
    code_delta16 = (code_dst24 & 0xFFFF) - src_code_lo
    data_delta16 = (data_dst24 & 0xFFFF) - src_data_lo
    code_bank = (code_dst24 >> 16) & 0xFF
    data_bank = (data_dst24 >> 16) & 0xFF

    for off in relocs_16:
        old = struct.unpack_from("<H", out, off)[0]
        struct.pack_into("<H", out, off, (old + code_delta16) & 0xFFFF)
    for off in relocs_24:
        old_lo = struct.unpack_from("<H", out, off)[0]
        if old_lo >= src_data_lo:
            new_lo = (old_lo + data_delta16) & 0xFFFF
            struct.pack_into("<HB", out, off, new_lo, data_bank)
        else:
            new_lo = (old_lo + code_delta16) & 0xFFFF
            struct.pack_into("<HB", out, off, new_lo, code_bank)
    return bytes(out[:data_split_off]), bytes(out[data_split_off:])


def update_snes_lorom_checksum(rom: bytearray) -> tuple[int, int]:
    """Recompute standard SNES LoROM checksum & complement at $00:FFDC..$00:FFDF."""
    rom[0x7FDC:0x7FE0] = b"\xFF\xFF\x00\x00"
    checksum = sum(rom) & 0xFFFF
    complement = checksum ^ 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, complement, checksum)
    return complement, checksum


def patch_smw_rom(base_rom_raw: bytes, weights_path: Path | None = None) -> bytes:
    """Dynamically patch any stock USA/JP/PAL Super Mario World (.sfc or .smc) LoROM."""
    base_rom, stripped = strip_smc_header(base_rom_raw)
    base_payload: SMW65816Payload = build_smw_65816_payload(
        origin_24=BASE_BUNDLE_ORIGIN_24, weights_path=weights_path
    )
    data_split_off = base_payload.labels["tbl_w1"] - (BASE_BUNDLE_ORIGIN_24 & 0xFFFF)
    data_len = len(base_payload.code_and_data) - data_split_off
    layout = discover_smw_layout(base_rom, data_split_off, data_len)

    reloc_code, reloc_data = relocate_payload_split(
        base_payload.code_and_data,
        BASE_BUNDLE_ORIGIN_24,
        data_split_off,
        layout.code_addr24,
        layout.data_addr24,
        base_payload.relocs_16,
        base_payload.relocs_24,
    )
    # Dynamically retarget stock ROM JSL calls (KillMario & InitSpriteTables) for USA/JP/PAL parity
    reloc_code_ba = bytearray(reloc_code)
    for src_jsl, dst_24 in (
        (b"\x22\x06\xF6\x00", layout.kill_mario_24),
        (b"\x22\xD2\xF7\x07", layout.init_spr_24),
    ):
        if dst_24 != (src_jsl[1] | (src_jsl[2] << 8) | (src_jsl[3] << 16)):
            dst_jsl = bytes([0x22, dst_24 & 0xFF, (dst_24 >> 8) & 0xFF, (dst_24 >> 16) & 0xFF])
            idx = reloc_code_ba.find(src_jsl)
            while idx != -1:
                reloc_code_ba[idx : idx + 4] = dst_jsl
                idx = reloc_code_ba.find(src_jsl, idx + 4)
    reloc_code = bytes(reloc_code_ba)
    gm0b_rel_off = base_payload.labels["endless_gm0b_hook"] - (BASE_BUNDLE_ORIGIN_24 & 0xFFFF)
    gm14_rel_off = base_payload.labels["gm14_stream_hook"] - (BASE_BUNDLE_ORIGIN_24 & 0xFFFF)
    gm0b_hook_24 = (layout.code_bank << 16) | ((layout.code_addr16 + gm0b_rel_off) & 0xFFFF)
    gm14_hook_24 = (layout.code_bank << 16) | ((layout.code_addr16 + gm14_rel_off) & 0xFFFF)

    if layout.expanded_1mb:
        # Compact 16-B Bank $00 trampoline (fits PAL Rev 1's 22-B $FF cave!) + 22-B helper in Bank $10:9F00
        rts_addr16 = layout.bank0_tramp_addr + 15
        tramp = bytes([
            # +0: GM $12 (4 B): JML $10:9F00
            0x5C, 0x00, 0x9F, 0x10,
            # +4: GM $0B (4 B): JML $10:9F08
            0x5C, 0x08, 0x9F, 0x10,
            # +8: GM $14 (8 B): JSR gm14_orig; JSL gm14_hook; RTS (+15 is shared RTS!)
            0x20, layout.gm14_orig_handler & 0xFF, (layout.gm14_orig_handler >> 8) & 0xFF,
            0x22, gm14_hook_24 & 0xFF, (gm14_hook_24 >> 8) & 0xFF, (gm14_hook_24 >> 16) & 0xFF,
            0x60,
        ])
        b10_helper = bytes([
            # $10:9F00 (8 B): JSL smw_neural_forge; JML $00:gm12_orig
            0x22, layout.code_addr24 & 0xFF, (layout.code_addr24 >> 8) & 0xFF, (layout.code_addr24 >> 16) & 0xFF,
            0x5C, layout.gm12_orig_handler & 0xFF, (layout.gm12_orig_handler >> 8) & 0xFF, 0x00,
            # $10:9F08 (14 B): JSL gm0b_hook; BNE +4; JML $00:gm0b_orig; JML $00:rts_addr16
            0x22, gm0b_hook_24 & 0xFF, (gm0b_hook_24 >> 8) & 0xFF, (gm0b_hook_24 >> 16) & 0xFF,
            0xD0, 0x04,
            0x5C, layout.gm0b_orig_handler & 0xFF, (layout.gm0b_orig_handler >> 8) & 0xFF, 0x00,
            0x5C, rts_addr16 & 0xFF, (rts_addr16 >> 8) & 0xFF, 0x00,
        ])
        out = bytearray(base_rom) + bytearray(b"\xFF" * 524288)
        out[0x7FD7] = 0x0A  # SNES LoROM header: 1 MiB (1024 KiB)
        out[layout.code_file_off : layout.code_file_off + len(reloc_code)] = reloc_code
        out[layout.data_file_off : layout.data_file_off + len(reloc_data)] = reloc_data
        out[0x10 * 0x8000 + 0x1F00 : 0x10 * 0x8000 + 0x1F00 + len(b10_helper)] = b10_helper
        out[layout.bank0_tramp_off : layout.bank0_tramp_off + len(tramp)] = tramp
        struct.pack_into("<H", out, layout.gm12_ptr_off, layout.bank0_tramp_addr)
        struct.pack_into("<H", out, layout.gm0b_ptr_off, layout.bank0_tramp_addr + 4)
        struct.pack_into("<H", out, layout.gm14_ptr_off, layout.bank0_tramp_addr + 8)
    else:
        tramp = bytes([
            # +0: GM $12 trampoline (7 B): JSL smw_neural_forge; JMP gm12_orig_handler
            0x22,
            layout.code_addr24 & 0xFF,
            (layout.code_addr24 >> 8) & 0xFF,
            (layout.code_addr24 >> 16) & 0xFF,
            0x4C,
            layout.gm12_orig_handler & 0xFF,
            (layout.gm12_orig_handler >> 8) & 0xFF,
            # +7: GM $0B (Death -> Respawn or Real Game Over) trampoline (9 B): JSL hook; BNE +10 (to +23 RTS); JMP gm0b_orig
            0x22,
            gm0b_hook_24 & 0xFF,
            (gm0b_hook_24 >> 8) & 0xFF,
            (gm0b_hook_24 >> 16) & 0xFF,
            0xD0, 0x0A,
            0x4C,
            layout.gm0b_orig_handler & 0xFF,
            (layout.gm0b_orig_handler >> 8) & 0xFF,
            # +16: GM $14 (60-FPS Streaming + Boss + Battle Mech OAM) trampoline (8 B): JSR gm14_orig; JSL gm14_hook; RTS
            0x20,
            layout.gm14_orig_handler & 0xFF,
            (layout.gm14_orig_handler >> 8) & 0xFF,
            0x22,
            gm14_hook_24 & 0xFF,
            (gm14_hook_24 >> 8) & 0xFF,
            (gm14_hook_24 >> 16) & 0xFF,
            0x60,
        ])
        out = bytearray(base_rom)
        out[layout.code_file_off : layout.code_file_off + len(reloc_code)] = reloc_code
        out[layout.data_file_off : layout.data_file_off + len(reloc_data)] = reloc_data
        out[layout.bank0_tramp_off : layout.bank0_tramp_off + len(tramp)] = tramp
        # Point GM $12, GM $0B, and GM $14 to Bank $00 triple trampoline (24 B)
        struct.pack_into("<H", out, layout.gm12_ptr_off, layout.bank0_tramp_addr)
        struct.pack_into("<H", out, layout.gm0b_ptr_off, layout.bank0_tramp_addr + 7)
        struct.pack_into("<H", out, layout.gm14_ptr_off, layout.bank0_tramp_addr + 16)
    comp, csum = update_snes_lorom_checksum(out)
    hdr_note = " (stripped 512 B SMC header)" if stripped else ""
    print(
        f"[OK] Patched SMW {layout.region_name} Rev {layout.revision}{hdr_note} -> {len(out):,} B LoROM "
        f"(GM$12@${layout.gm12_ptr_off+0x8000:04X}, GM$0B@${layout.gm0b_ptr_off+0x8000:04X}, "
        f"GM$14@${layout.gm14_ptr_off+0x8000:04X}, "
        f"tramp@${layout.bank0_tramp_addr:04X} [{len(tramp)} B], "
        f"code@${layout.code_addr24:06X} [{len(reloc_code):,} B], "
        f"data@${layout.data_addr24:06X} [{len(reloc_data):,} B], "
        f"checksum=0x{csum:04X}/0x{comp:04X})"
    )
    return bytes(out)


def build_clean_room_patch_bundle(weights_path: Path | None = None) -> bytes:
    """Emit a deterministic clean-room SMW3 2-cave relocatable bundle (zero Nintendo bytes) for web/index.html.

    Binary format (little-endian, 28 B header):
      magic          : 4s ("SMW3")
      rom_size       : uint32 (524288)
      base_origin24  : uint32 (0x0FEF90)
      gm0b_rel_off   : uint16 (offset of endless_gm0b_hook from code start)
      gm14_rel_off   : uint16 (offset of gm14_stream_hook from code start)
      data_split_off : uint16 (offset of tbl_w1 == code_len)
      n_relocs_16    : uint16
      n_relocs_24    : uint16
      reserved       : uint16 (0)
      total_len      : uint32 (code_len + data_len)
      relocs_16      : uint16[n_relocs_16]
      relocs_24      : uint16[n_relocs_24]
      code_and_data  : uint8[total_len]
    """
    payload = build_smw_65816_payload(origin_24=BASE_BUNDLE_ORIGIN_24, weights_path=weights_path)
    gm0b_rel_off = payload.labels["endless_gm0b_hook"] - (BASE_BUNDLE_ORIGIN_24 & 0xFFFF)
    gm14_rel_off = payload.labels["gm14_stream_hook"] - (BASE_BUNDLE_ORIGIN_24 & 0xFFFF)
    data_split_off = payload.labels["tbl_w1"] - (BASE_BUNDLE_ORIGIN_24 & 0xFFFF)
    header = struct.pack(
        "<4sIIHHHHHHI",
        b"SMW3",
        spec.SMW_ROM_SIZE,
        BASE_BUNDLE_ORIGIN_24,
        gm0b_rel_off,
        gm14_rel_off,
        data_split_off,
        len(payload.relocs_16),
        len(payload.relocs_24),
        0,
        len(payload.code_and_data),
    )
    r16 = struct.pack(f"<{len(payload.relocs_16)}H", *payload.relocs_16)
    r24 = struct.pack(f"<{len(payload.relocs_24)}H", *payload.relocs_24)
    return header + r16 + r24 + payload.code_and_data


def _same_target(a: Path, b: Path) -> bool:
    if a.resolve() == b.resolve():
        return True
    try:
        return a.exists() and b.exists() and a.samefile(b)
    except OSError:
        return False


def self_test_multi_region_relocation(usa_rom: bytes) -> None:
    """Verify dynamic discovery & relocation on real USA + synthetic shifted JP & PAL ROM layouts."""
    # 1. Real USA ROM
    patched_usa = patch_smw_rom(usa_rom)
    if len(patched_usa) != spec.SMW_ROM_SIZE:
        raise RuntimeError(f"Expected USA patched length {spec.SMW_ROM_SIZE}, got {len(patched_usa)}")

    # 2. Synthetic Japan (region=0x00) with Bank $0F filled -> MUST relocate code into Bank $0E & data into Bank $07/$06!
    base_p = build_smw_65816_payload(origin_24=BASE_BUNDLE_ORIGIN_24)
    split_off = base_p.labels["tbl_w1"] - (BASE_BUNDLE_ORIGIN_24 & 0xFFFF)
    d_len = len(base_p.code_and_data) - split_off
    jp_rom = bytearray(usa_rom)
    jp_rom[0x7FD9] = 0x00  # Japan
    jp_rom[0x7EF90:0x80000] = b"\x00" * (0x80000 - 0x7EF90)  # Block Bank $0F cave -> uses REAL untouched Bank $0E + Bank $07/$06!
    jp_rom[0x79F5 : 0x79F5 + 27] = b"\x00" * 27              # Block $00:F9F5 -> must find another Bank $00 cave!
    jp_rom[0x7900:0x791C] = b"\xFF" * 28                     # Synthetic Bank $00 cave at $00:F900
    update_snes_lorom_checksum(jp_rom)
    patched_jp = patch_smw_rom(bytes(jp_rom))
    layout_jp = discover_smw_layout(bytes(jp_rom), split_off, d_len)
    if layout_jp.code_bank != 0x0E or layout_jp.data_bank == layout_jp.code_bank:
        raise RuntimeError(f"Expected Bank $0E code + separate data bank, got ${layout_jp.code_bank:02X}/${layout_jp.data_bank:02X}")

    # 3. Synthetic Europe/PAL Rev 1 (region=0x02, rev=1) with 512 B SMC copier header!
    pal_rom = bytearray(usa_rom)
    pal_rom[0x7FD9] = 0x02  # Europe/PAL
    pal_rom[0x7FDB] = 0x01  # Rev 1
    update_snes_lorom_checksum(pal_rom)
    patched_pal = patch_smw_rom((b"\x00" * 512) + bytes(pal_rom))
    if len(patched_pal) != spec.SMW_ROM_SIZE:
        raise RuntimeError(f"Expected PAL patched length {spec.SMW_ROM_SIZE}, got {len(patched_pal)}")
    layout_pal = discover_smw_layout(bytes(pal_rom), split_off, d_len)
    if layout_pal.code_bank != 0x0F or layout_pal.data_bank != 0x0E:
        raise RuntimeError(f"Expected PAL $0F/$0E banks, got ${layout_pal.code_bank:02X}/${layout_pal.data_bank:02X}")
    # 4. Synthetic Europe/PAL Rev 1 1-MiB Auto-Expansion (full Banks $06-$0F + tight 22 B Bank $00 cave + 512 B SMC header)
    pal1m_rom = bytearray(pal_rom)
    # Fill all Banks $06..$0F with non-$FF sentinel data so no 3,824 B cave exists in 512 KiB,
    # while keeping Bank $07's stock InitSpriteTables signature intact at $07:F7D2 ($3F7D2)
    b7_init_sig = bytes(pal_rom[0x3F7D2 : 0x3F7D2 + 9])
    for b in range(0x06, 0x10):
        pal1m_rom[b * 0x8000 : (b + 1) * 0x8000] = b"\xAA" * 0x8000
    pal1m_rom[0x3F7D2 : 0x3F7D2 + 9] = b7_init_sig
    # Fill Bank $00 trailing caves with $00 except a single 22 B $FF cave at $00:FA0A (matching real PAL Rev 1!)
    pal1m_rom[0x7800:0x7FB0] = b"\x00" * (0x7FB0 - 0x7800)
    pal1m_rom[0x7A0A : 0x7A0A + 22] = b"\xFF" * 22
    update_snes_lorom_checksum(pal1m_rom)
    patched_pal1m = patch_smw_rom((b"\x00" * 512) + bytes(pal1m_rom))
    if len(patched_pal1m) != 1048576:
        raise RuntimeError(f"Expected 1 MiB (1,048,576 B) PAL expanded ROM, got {len(patched_pal1m)}")
    if patched_pal1m[0x7FD7] != 0x0A:
        raise RuntimeError(f"Expected LoROM size byte $7FD7=0x0A, got 0x{patched_pal1m[0x7FD7]:02X}")
    comp_1m, csum_1m = struct.unpack_from("<HH", patched_pal1m, 0x7FDC)
    if (comp_1m ^ csum_1m) != 0xFFFF or csum_1m != (sum(patched_pal1m) & 0xFFFF):
        raise RuntimeError(f"Invalid 1 MiB LoROM checksum: 0x{csum_1m:04X}/0x{comp_1m:04X}")
    layout_pal1m = discover_smw_layout(bytes(pal1m_rom), split_off, d_len)
    if not layout_pal1m.expanded_1mb or layout_pal1m.code_addr24 != 0x108000 or layout_pal1m.data_addr24 != 0x109000:
        raise RuntimeError(f"Bad 1 MiB PAL layout: {layout_pal1m}")
    # Strict Byte-Diff Audit on original 512 KiB (0x00000..0x7FFFF): ONLY allowed offsets may change!
    allowed_512k = set()
    for p_off in (layout_pal1m.gm12_ptr_off, layout_pal1m.gm0b_ptr_off, layout_pal1m.gm14_ptr_off):
        allowed_512k.update((p_off, p_off + 1))
    allowed_512k.update(range(layout_pal1m.bank0_tramp_off, layout_pal1m.bank0_tramp_off + 16))
    allowed_512k.add(0x7FD7)
    allowed_512k.update((0x7FDC, 0x7FDD, 0x7FDE, 0x7FDF))
    unexpected_diffs = [
        i for i in range(spec.SMW_ROM_SIZE)
        if patched_pal1m[i] != pal1m_rom[i] and i not in allowed_512k
    ]
    if unexpected_diffs:
        raise RuntimeError(f"1 MiB PAL expansion modified {len(unexpected_diffs)} unexpected byte(s) in 0x00000..0x7FFFF (first: 0x{unexpected_diffs[0]:05X})")

    # 5. Negative tests: missing KillMario or missing InitSpriteTables MUST abort (never guess!)
    no_km = bytearray(usa_rom)
    km_pos = no_km[:0x8000].find(b"\xA9\x90\x85\x7D\xA9\x09\x8D\xFB\x1D")
    no_km[km_pos] = 0xEA
    update_snes_lorom_checksum(no_km)
    try:
        patch_smw_rom(bytes(no_km))
        raise RuntimeError("Patcher failed to abort when KillMario signature is missing!")
    except ValueError:
        pass
    no_is = bytearray(pal1m_rom)
    no_is[0x3F7D2] = 0xEA
    update_snes_lorom_checksum(no_is)
    try:
        patch_smw_rom(bytes(no_is))
        raise RuntimeError("Patcher failed to abort when InitSpriteTables signature is missing!")
    except ValueError:
        pass

    # 6. Double-patch guard: already-patched 512 KiB AND 1 MiB ROMs MUST be rejected!
    for label, cand in (("512 KiB USA", patched_usa), ("1 MiB PAL", patched_pal1m)):
        try:
            patch_smw_rom(cand)
            raise RuntimeError(f"Double-patch guard failed: accepted already-patched {label} ROM!")
        except ValueError:
            pass
    print(
        "PASS: Dynamic discovery, strict signature abort, 1 MiB PAL auto-expansion exact-byte-diff guard, "
        "double-patch rejection & 65C816 relocation verified (512 KiB USA/JP + 1 MiB PAL Rev 1 SMC layouts)!"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Multi-Region Dynamic Signature Patcher for Super Mario World (USA/JP/PAL .sfc/.smc)."
    )
    parser.add_argument("--base-rom", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--emit-patch-bundle", type=Path, default=None)
    parser.add_argument("--weights", type=Path, default=None)
    parser.add_argument("--self-test-regions", action="store_true")
    args = parser.parse_args()

    # Enforce all in-place / clobber guards BEFORE writing any output file!
    weights_src = args.weights if args.weights is not None else (
        Path(__file__).resolve().parent.parent / "weights" / "smw_neural_658b.npz"
    )
    if args.emit_patch_bundle is not None and _same_target(weights_src, args.emit_patch_bundle):
        parser.error("--emit-patch-bundle must not overwrite weights input.")
    if args.out is not None and _same_target(weights_src, args.out):
        parser.error("--out must not overwrite weights input.")
    if args.base_rom is not None and args.emit_patch_bundle is not None:
        if _same_target(args.base_rom, args.emit_patch_bundle):
            parser.error("--emit-patch-bundle must not overwrite --base-rom in place.")
    if args.base_rom is not None and args.out is not None:
        if _same_target(args.base_rom, args.out):
            parser.error("--out must not overwrite --base-rom in place.")
    if args.emit_patch_bundle is not None and args.out is not None:
        if _same_target(args.emit_patch_bundle, args.out):
            parser.error("--emit-patch-bundle and --out must not point to the same file.")

    if args.emit_patch_bundle is not None:
        bundle = build_clean_room_patch_bundle(weights_path=args.weights)
        args.emit_patch_bundle.parent.mkdir(parents=True, exist_ok=True)
        args.emit_patch_bundle.write_bytes(bundle)
        print(f"[OK] Wrote clean-room SMW3 relocatable bundle: {args.emit_patch_bundle} ({len(bundle):,} B)")
        if args.base_rom is None:
            return

    if args.self_test_regions:
        if args.base_rom is None:
            parser.error("--base-rom is required for --self-test-regions.")
        self_test_multi_region_relocation(args.base_rom.read_bytes())
        return

    if args.base_rom is None or args.out is None:
        parser.error("--base-rom and --out are required unless --emit-patch-bundle is used alone.")

    patched = patch_smw_rom(args.base_rom.read_bytes(), weights_path=args.weights)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(patched)


if __name__ == "__main__":
    main()
