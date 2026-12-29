# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Mode 2: Clean-Room 2-Byte Surgical LoROM Patcher for Super Mario World (USA).

Places the ~1.95 KiB 65C816 2-layer Neural Level Generator into verified unused
$FF space in LoROM Bank $0F ($0F:EF90..$0F:F730), installs a 7-byte trampoline
in unused Bank $00 $FF space ($00:BA4D..$00:BA53: JSL $0FEF90; JMP $A59C), and
updates only the 2-byte GameMode $12 table entry at $00:934D plus the SNES
header checksum ($00:FFDC..$00:FFDF).

Output remains an exact 524,288-byte (512 KiB) stock 1990 LoROM SNES cartridge
playable directly in Mesen 2, bsnes, Snes9x, or real SNES flash carts.
Zero copyrighted Nintendo ROM bytes are stored in this repository.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import struct

try:
    from . import smw_spec as spec
    from .smw_inram_65816 import build_smw_65816_payload
except ImportError:
    import smw_spec as spec
    from smw_inram_65816 import build_smw_65816_payload

# Verified SMW (USA Rev 0) LoROM offsets
GM0B_PTR_FILE_OFF: int = 0x133F       # $00:933F (GameMode $0B Load Overworld -> $9F6F)
GM0B_ORIG_HANDLER: int = 0x9F6F
GM12_PTR_FILE_OFF: int = 0x134D       # $00:934D (GameMode $12 pointer -> $A59C)
GM12_ORIG_HANDLER: int = 0xA59C
BANK0_TRAMP_ADDR: int = 0xBA4D        # $00:BA4D..$00:BA5F (19 B unused $FF: 7 B GM12 + 10 B GM0B = 17 B)
BANK0_TRAMP_FILE_OFF: int = BANK0_TRAMP_ADDR - 0x8000
BANK0_GM0B_TRAMP_ADDR: int = BANK0_TRAMP_ADDR + 7
BANKF_CODE_ADDR24: int = 0x0FEF90     # $0F:EF90..$0F:FFFF (4,208 B unused $FF)
BANKF_CODE_FILE_OFF: int = 0x0F * 0x8000 + (0xEF90 - 0x8000)


def update_snes_lorom_checksum(rom: bytearray) -> tuple[int, int]:
    """Recompute standard SNES LoROM checksum & complement at $00:FFDC..$00:FFDF."""
    # Zero checksum/complement bytes before summing (complement + checksum = 0xFFFF -> sum += 0x1FE)
    rom[0x7FDC:0x7FE0] = b"\xFF\xFF\x00\x00"
    checksum = sum(rom) & 0xFFFF
    complement = checksum ^ 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, complement, checksum)
    return complement, checksum


def patch_smw_rom(base_rom: bytes, weights_path: Path | None = None) -> bytes:
    """Apply the 2-byte surgical GameMode $12 neural hook to SMW (USA)."""
    if len(base_rom) != spec.SMW_ROM_SIZE:
        raise ValueError(
            f"Expected {spec.SMW_ROM_SIZE:,} B headerless SMW (USA) LoROM, got {len(base_rom):,} B"
        )
    sha1 = hashlib.sha1(base_rom).hexdigest()
    if sha1 != spec.SMW_USA_SHA1:
        raise ValueError(f"Base ROM SHA-1 mismatch: got {sha1}, expected {spec.SMW_USA_SHA1}")

    orig_ptr = struct.unpack_from("<H", base_rom, GM12_PTR_FILE_OFF)[0]
    if orig_ptr != GM12_ORIG_HANDLER:
        raise ValueError(f"Unexpected GM $12 pointer at $00:934D: ${orig_ptr:04X} (exp $A59C)")

    payload = build_smw_65816_payload(origin_24=BANKF_CODE_ADDR24, weights_path=weights_path)
    code_len = len(payload.code_and_data)
    gm0b_hook_24 = (BANKF_CODE_ADDR24 & 0xFF0000) | payload.labels["endless_gm0b_hook"]
    # 7 B GM $12 tramp + 10 B GM $0B true-endless tramp = 17 B (fits in 19 B unused $FF at $00:BA4D)
    tramp = bytes([
        # $00:BA4D (GM $12): JSL $0FEF90; JMP $A59C
        0x22,
        BANKF_CODE_ADDR24 & 0xFF,
        (BANKF_CODE_ADDR24 >> 8) & 0xFF,
        (BANKF_CODE_ADDR24 >> 16) & 0xFF,
        0x4C,
        GM12_ORIG_HANDLER & 0xFF,
        (GM12_ORIG_HANDLER >> 8) & 0xFF,
        # $00:BA54 (GM $0B): JSL endless_gm0b_hook; BNE +3 (RTS); JMP $9F6F; RTS
        0x22,
        gm0b_hook_24 & 0xFF,
        (gm0b_hook_24 >> 8) & 0xFF,
        (gm0b_hook_24 >> 16) & 0xFF,
        0xD0, 0x03,
        0x4C,
        GM0B_ORIG_HANDLER & 0xFF,
        (GM0B_ORIG_HANDLER >> 8) & 0xFF,
        0x60,
    ])
    if base_rom[BANK0_TRAMP_FILE_OFF : BANK0_TRAMP_FILE_OFF + len(tramp)] != b"\xFF" * len(tramp):
        raise ValueError("Expected unused $FF space at $00:BA4D")
    if base_rom[BANKF_CODE_FILE_OFF : BANKF_CODE_FILE_OFF + code_len] != b"\xFF" * code_len:
        raise ValueError(f"Expected {code_len} B unused $FF space at $0F:EF90")

    out = bytearray(base_rom)
    # 1. Place 65C816 Neural Engine + Pixel-Art Splash + 4 Biomes in Bank $0F unused $FF space
    out[BANKF_CODE_FILE_OFF : BANKF_CODE_FILE_OFF + code_len] = payload.code_and_data
    # 2. Place 17-byte dual trampoline in Bank $00 unused $FF space ($00:BA4D)
    out[BANK0_TRAMP_FILE_OFF : BANK0_TRAMP_FILE_OFF + len(tramp)] = tramp
    # 3. Point GM $12 ($00:934D) -> $00:BA4D and GM $0B ($00:933F) -> $00:BA54 (4 bytes changed!)
    struct.pack_into("<H", out, GM12_PTR_FILE_OFF, BANK0_TRAMP_ADDR)
    struct.pack_into("<H", out, GM0B_PTR_FILE_OFF, BANK0_GM0B_TRAMP_ADDR)
    # 4. Recompute valid SNES LoROM header checksum
    comp, csum = update_snes_lorom_checksum(out)
    print(
        f"[OK] Patched SMW (USA) -> 524,288 B stock LoROM "
        f"(4 B GM hooks + 17 B Bank $00 tramps + {code_len:,} B Bank $0F neural engine, "
        f"checksum=0x{csum:04X}/0x{comp:04X})"
    )
    return bytes(out)


def build_clean_room_patch_bundle(weights_path: Path | None = None) -> bytes:
    """Emit a deterministic clean-room SMW1 binary bundle (zero Nintendo bytes) for web/index.html."""
    payload = build_smw_65816_payload(origin_24=BANKF_CODE_ADDR24, weights_path=weights_path)
    gm0b_hook_24 = (BANKF_CODE_ADDR24 & 0xFF0000) | payload.labels["endless_gm0b_hook"]
    tramp = bytes([
        0x22,
        BANKF_CODE_ADDR24 & 0xFF,
        (BANKF_CODE_ADDR24 >> 8) & 0xFF,
        (BANKF_CODE_ADDR24 >> 16) & 0xFF,
        0x4C,
        GM12_ORIG_HANDLER & 0xFF,
        (GM12_ORIG_HANDLER >> 8) & 0xFF,
        0x22,
        gm0b_hook_24 & 0xFF,
        (gm0b_hook_24 >> 8) & 0xFF,
        (gm0b_hook_24 >> 16) & 0xFF,
        0xD0, 0x03,
        0x4C,
        GM0B_ORIG_HANDLER & 0xFF,
        (GM0B_ORIG_HANDLER >> 8) & 0xFF,
        0x60,
    ])
    header = struct.pack(
        "<4sI20sIHHIIII",
        b"SMW1",
        spec.SMW_ROM_SIZE,
        bytes.fromhex(spec.SMW_USA_SHA1),
        GM12_PTR_FILE_OFF,
        GM12_ORIG_HANDLER,
        BANK0_TRAMP_ADDR,
        BANK0_TRAMP_FILE_OFF,
        BANKF_CODE_FILE_OFF,
        len(tramp),
        len(payload.code_and_data),
    )
    return header + tramp + payload.code_and_data


def main() -> None:
    parser = argparse.ArgumentParser(description="Patch Super Mario World (USA).sfc into Endless Neural SMW.")
    parser.add_argument("--base-rom", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--emit-patch-bundle", type=Path, default=None)
    parser.add_argument("--weights", type=Path, default=None)
    args = parser.parse_args()

    if args.emit_patch_bundle is not None:
        bundle = build_clean_room_patch_bundle(weights_path=args.weights)
        args.emit_patch_bundle.parent.mkdir(parents=True, exist_ok=True)
        args.emit_patch_bundle.write_bytes(bundle)
        print(f"[OK] Wrote clean-room SMW1 patch bundle: {args.emit_patch_bundle} ({len(bundle):,} B)")
        if args.base_rom is None:
            return

    if args.base_rom is None or args.out is None:
        parser.error("--base-rom and --out are required unless --emit-patch-bundle is used alone.")

    if args.base_rom.resolve() == args.out.resolve():
        parser.error("--out must not overwrite --base-rom in place.")

    patched = patch_smw_rom(args.base_rom.read_bytes(), weights_path=args.weights)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(patched)


if __name__ == "__main__":
    main()
