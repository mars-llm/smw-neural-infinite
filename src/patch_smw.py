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
BASE_BUNDLE_ORIGIN_24: int = 0x0FEF90


@dataclass(frozen=True)
class SMWRomLayout:
    region_code: int
    region_name: str
    revision: int
    gm0b_ptr_off: int
    gm0b_orig_handler: int
    gm0c_ptr_off: int
    gm0c_orig_handler: int
    gm12_ptr_off: int
    gm12_orig_handler: int
    bank0_tramp_off: int
    bank0_tramp_addr: int
    code_bank: int
    code_addr16: int
    code_file_off: int

    @property
    def code_addr24(self) -> int:
        return (self.code_bank << 16) | self.code_addr16


def strip_smc_header(raw: bytes) -> tuple[bytes, bool]:
    """Strip an optional 512-byte SMC copier header if present."""
    if len(raw) == spec.SMW_ROM_SIZE + 512:
        return raw[512:], True
    return raw, False


def find_ff_cave(data: bytes, start: int, end: int, min_len: int) -> int | None:
    """Find the first contiguous run of >= min_len 0xFF bytes in data[start:end]."""
    i = start
    while i < end:
        if data[i] == 0xFF:
            j = i
            while j < end and data[j] == 0xFF:
                j += 1
            if j - i >= min_len:
                return i
            i = j
        else:
            i += 1
    return None


def discover_smw_layout(rom: bytes, payload_len: int) -> SMWRomLayout:
    """Dynamically locate GameMode hooks and unused $FF caves in any USA/JP/PAL SMW ROM."""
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
    # Bytes: AD 00 01 22 ?? ?? 00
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
    gm0c_ptr_off = gm_table_off + 0x0C * 2
    gm12_ptr_off = gm_table_off + 0x12 * 2
    gm18_ptr_off = gm_table_off + 0x18 * 2
    if gm18_ptr_off + 2 > 0x7FB0:
        raise ValueError(f"GameMode table offset 0x{gm18_ptr_off:04X} overlaps SNES internal header!")
    gm0b_orig = struct.unpack_from("<H", rom, gm0b_ptr_off)[0]
    gm0c_orig = struct.unpack_from("<H", rom, gm0c_ptr_off)[0]
    gm12_orig = struct.unpack_from("<H", rom, gm12_ptr_off)[0]
    if gm0b_orig < 0x8000 or gm0c_orig < 0x8000 or gm12_orig < 0x8000:
        raise ValueError(
            f"Invalid GameMode pointers: GM$0B=${gm0b_orig:04X}, GM$0C=${gm0c_orig:04X}, GM$12=${gm12_orig:04X}"
        )
    # Reject already-patched ROMs (GM$12 pointing to our JSL $06..$0F:xxxx; JMP trampoline)
    gm12_target_off = gm12_orig - 0x8000
    if gm12_target_off + 7 <= 0x8000 and bank0[gm12_target_off] == 0x22 and bank0[gm12_target_off + 4] == 0x4C:
        if 0x06 <= bank0[gm12_target_off + 3] <= 0x0F:
            raise ValueError("Input ROM is already patched (GM$12 points to a Bank $06-$0F trampoline). Supply an unmodified stock ROM.")

    # Find >= 26 B $FF cave in Bank $00 for triple GM$12/GM$0B/GM$0C trampoline (prefer $00:F9F5 if free)
    pref_off = PREFERRED_BANK0_TRAMP_ADDR - 0x8000
    if bank0[pref_off : pref_off + 26] == b"\xFF" * 26:
        tramp_off = pref_off
    else:
        found = find_ff_cave(bank0, 0x0000, 0x7FB0, 26)
        if found is None:
            raise ValueError("No >= 26 B unused $FF cave found in Bank $00")
        tramp_off = found

    # Find >= payload_len $FF cave scanning from Bank $0F down to Bank $06
    code_bank = -1
    code_file_off = -1
    for bank in range(0x0F, 0x05, -1):
        b_start = bank * 0x8000
        found = find_ff_cave(rom, b_start, b_start + 0x8000, payload_len)
        if found is not None:
            code_bank = bank
            code_file_off = found
            break
    if code_bank < 0:
        raise ValueError(f"No >= {payload_len:,} B unused $FF cave found in Banks $0F..$06")

    return SMWRomLayout(
        region_code=region_code,
        region_name=region_name,
        revision=revision,
        gm0b_ptr_off=gm0b_ptr_off,
        gm0b_orig_handler=gm0b_orig,
        gm0c_ptr_off=gm0c_ptr_off,
        gm0c_orig_handler=gm0c_orig,
        gm12_ptr_off=gm12_ptr_off,
        gm12_orig_handler=gm12_orig,
        bank0_tramp_off=tramp_off,
        bank0_tramp_addr=0x8000 + tramp_off,
        code_bank=code_bank,
        code_addr16=0x8000 + (code_file_off - code_bank * 0x8000),
        code_file_off=code_file_off,
    )


def relocate_payload_bytes(
    code: bytes,
    src_origin24: int,
    dst_origin24: int,
    relocs_16: list[int],
    relocs_24: list[int],
) -> bytes:
    """Relocate a pre-assembled 65C816 payload from src_origin24 to dst_origin24."""
    if src_origin24 == dst_origin24:
        return code
    out = bytearray(code)
    src_addr16 = src_origin24 & 0xFFFF
    dst_addr16 = dst_origin24 & 0xFFFF
    dst_bank = (dst_origin24 >> 16) & 0xFF
    delta16 = dst_addr16 - src_addr16

    for off in relocs_16:
        old = struct.unpack_from("<H", out, off)[0]
        struct.pack_into("<H", out, off, (old + delta16) & 0xFFFF)
    for off in relocs_24:
        old_lo = struct.unpack_from("<H", out, off)[0]
        new_lo = (old_lo + delta16) & 0xFFFF
        struct.pack_into("<HB", out, off, new_lo, dst_bank)
    return bytes(out)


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
    code_len = len(base_payload.code_and_data)
    layout = discover_smw_layout(base_rom, code_len)

    relocated_code = relocate_payload_bytes(
        base_payload.code_and_data,
        BASE_BUNDLE_ORIGIN_24,
        layout.code_addr24,
        base_payload.relocs_16,
        base_payload.relocs_24,
    )
    gm0b_rel_off = base_payload.labels["endless_gm0b_hook"] - (BASE_BUNDLE_ORIGIN_24 & 0xFFFF)
    gm0b_hook_24 = (layout.code_bank << 16) | ((layout.code_addr16 + gm0b_rel_off) & 0xFFFF)

    tramp = bytes([
        # +0: GM $12 trampoline (7 B): JSL code_addr24; JMP gm12_orig_handler
        0x22,
        layout.code_addr24 & 0xFF,
        (layout.code_addr24 >> 8) & 0xFF,
        (layout.code_addr24 >> 16) & 0xFF,
        0x4C,
        layout.gm12_orig_handler & 0xFF,
        (layout.gm12_orig_handler >> 8) & 0xFF,
        # +7: GM $0B (Death/Exit) true-endless trampoline (9 B): JSL hook; BNE +12 (to +25 RTS); JMP gm0b_orig
        0x22,
        gm0b_hook_24 & 0xFF,
        (gm0b_hook_24 >> 8) & 0xFF,
        (gm0b_hook_24 >> 16) & 0xFF,
        0xD0, 0x0C,
        0x4C,
        layout.gm0b_orig_handler & 0xFF,
        (layout.gm0b_orig_handler >> 8) & 0xFF,
        # +16: GM $0C (Goal Tape Clear) true-endless trampoline (10 B): JSL hook; BNE +3 (to +25 RTS); JMP gm0c_orig; RTS
        0x22,
        gm0b_hook_24 & 0xFF,
        (gm0b_hook_24 >> 8) & 0xFF,
        (gm0b_hook_24 >> 16) & 0xFF,
        0xD0, 0x03,
        0x4C,
        layout.gm0c_orig_handler & 0xFF,
        (layout.gm0c_orig_handler >> 8) & 0xFF,
        0x60,
    ])

    out = bytearray(base_rom)
    out[layout.code_file_off : layout.code_file_off + code_len] = relocated_code
    out[layout.bank0_tramp_off : layout.bank0_tramp_off + len(tramp)] = tramp
    # 3. Point GM $12, GM $0B, and GM $0C to Bank $00 triple trampoline (26 B)
    struct.pack_into("<H", out, layout.gm12_ptr_off, layout.bank0_tramp_addr)
    struct.pack_into("<H", out, layout.gm0b_ptr_off, layout.bank0_tramp_addr + 7)
    struct.pack_into("<H", out, layout.gm0c_ptr_off, layout.bank0_tramp_addr + 16)
    struct.pack_into("<H", out, layout.gm12_ptr_off + (0x18 - 0x12) * 2, layout.bank0_tramp_addr + 7)
    comp, csum = update_snes_lorom_checksum(out)
    hdr_note = " (stripped 512 B SMC header)" if stripped else ""
    print(
        f"[OK] Patched SMW {layout.region_name} Rev {layout.revision}{hdr_note} -> 524,288 B LoROM "
        f"(GM$12@${layout.gm12_ptr_off+0x8000:04X}, GM$0B@${layout.gm0b_ptr_off+0x8000:04X}, "
        f"GM$0C@${layout.gm0c_ptr_off+0x8000:04X}, "
        f"tramp@${layout.bank0_tramp_addr:04X} [{len(tramp)} B], "
        f"engine@${layout.code_addr24:06X} [{code_len:,} B], "
        f"checksum=0x{csum:04X}/0x{comp:04X})"
    )
    return bytes(out)


def build_clean_room_patch_bundle(weights_path: Path | None = None) -> bytes:
    """Emit a deterministic clean-room SMW2 relocatable bundle (zero Nintendo bytes) for web/index.html.

    Binary format (little-endian):
      magic          : 4s ("SMW2")
      rom_size       : uint32 (524288)
      base_origin24  : uint32 (0x0FEF90)
      gm0b_rel_off   : uint16 (offset of endless_gm0b_hook from code start)
      n_relocs_16    : uint16
      n_relocs_24    : uint16
      code_len       : uint32
      relocs_16      : uint16[n_relocs_16]
      relocs_24      : uint16[n_relocs_24]
      code_and_data  : uint8[code_len]
    """
    payload = build_smw_65816_payload(origin_24=BASE_BUNDLE_ORIGIN_24, weights_path=weights_path)
    gm0b_rel_off = payload.labels["endless_gm0b_hook"] - (BASE_BUNDLE_ORIGIN_24 & 0xFFFF)
    w1_rel_off = payload.labels["tbl_w1"] - (BASE_BUNDLE_ORIGIN_24 & 0xFFFF)
    header = struct.pack(
        "<4sIIHHHHI",
        b"SMW2",
        spec.SMW_ROM_SIZE,
        BASE_BUNDLE_ORIGIN_24,
        gm0b_rel_off,
        w1_rel_off,
        len(payload.relocs_16),
        len(payload.relocs_24),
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

    # 2. Synthetic Japan (region=0x00) with Bank $0F filled -> MUST relocate into REAL Bank $0E $FF cave (3,856 B)!
    jp_rom = bytearray(usa_rom)
    jp_rom[0x7FD9] = 0x00  # Japan
    jp_rom[0x7EF90:0x80000] = b"\x00" * (0x80000 - 0x7EF90)  # Block Bank $0F cave -> uses REAL untouched Bank $0E!
    jp_rom[0x79F5 : 0x79F5 + 27] = b"\x00" * 27              # Block $00:F9F5 -> must find another Bank $00 cave!
    jp_rom[0x7900:0x791C] = b"\xFF" * 28                     # Synthetic Bank $00 cave at $00:F900
    update_snes_lorom_checksum(jp_rom)
    patched_jp = patch_smw_rom(bytes(jp_rom))
    layout_jp = discover_smw_layout(bytes(jp_rom), len(build_smw_65816_payload().code_and_data))
    if layout_jp.code_bank != 0x0E:
        raise RuntimeError(f"Expected Bank $0E relocation, got ${layout_jp.code_bank:02X}")
    # Verify relocated payload matches fresh assembly at layout_jp.code_addr24 BIT-FOR-BIT!
    fresh_jp = build_smw_65816_payload(origin_24=layout_jp.code_addr24).code_and_data
    reloc_jp = patched_jp[layout_jp.code_file_off : layout_jp.code_file_off + len(fresh_jp)]
    if reloc_jp != fresh_jp:
        raise RuntimeError("Relocated JP Bank $0E payload differs from fresh assembly!")

    # 3. Synthetic Europe/PAL Rev 1 (region=0x02, rev=1) with 512 B SMC copier header!
    pal_rom = bytearray(usa_rom)
    pal_rom[0x7FD9] = 0x02  # Europe/PAL
    pal_rom[0x7FDB] = 0x01  # Rev 1
    update_snes_lorom_checksum(pal_rom)
    patched_pal = patch_smw_rom((b"\x00" * 512) + bytes(pal_rom))
    if len(patched_pal) != spec.SMW_ROM_SIZE:
        raise RuntimeError(f"Expected PAL patched length {spec.SMW_ROM_SIZE}, got {len(patched_pal)}")
    layout_pal = discover_smw_layout(bytes(pal_rom), len(build_smw_65816_payload().code_and_data))
    fresh_pal = build_smw_65816_payload(origin_24=layout_pal.code_addr24).code_and_data
    if patched_pal[layout_pal.code_file_off : layout_pal.code_file_off + len(fresh_pal)] != fresh_pal:
        raise RuntimeError("Relocated PAL payload differs from fresh assembly!")
    # 4. Double-patch guard: already-patched ROM MUST be rejected!
    try:
        patch_smw_rom(patched_usa)
        raise RuntimeError("Double-patch guard failed: accepted already-patched ROM!")
    except ValueError:
        pass
    print(
        "PASS: Dynamic discovery, double-patch rejection & 65C816 relocation verified "
        "(real USA ROM + synthetic USA-derived Bank-$0E & headered PAL-SMC layouts — real JP/PAL dumps not yet tested)!"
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
        print(f"[OK] Wrote clean-room SMW2 relocatable bundle: {args.emit_patch_bundle} ({len(bundle):,} B)")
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
