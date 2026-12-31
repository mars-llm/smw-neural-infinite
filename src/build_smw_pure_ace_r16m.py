# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Compile a pure-controller-input SNES .r16m ACE movie for Unmodified Super Mario World (USA).

Concatenates:
  1. data/smw_ace_prefix.r16m (MIT-licensed tewtal/snes-pcm-streaming 3,721-poll
     Yoshi's Island 2 ACE prefix landing 65C816 PC at controller registers $4218-$421F)
  2. Stage-1 $4218-$421F controller-register stream (2 bytes written per 2 polls)
     assembling a compact 65C816 long-WRAM block loader at $00:1E00
  3. Stage-2 single-port ($4016 bit 0) serial stream transferring our assembled
     65C816 Neural Level Engine (size determined at build time, currently 3,852 B)
     directly into untouched WRAM ($7F:A000)

NOTE: data/smw_ace_prefix.r16m is poll-aligned for lsnes / real SNES TASBot replay
hardware. Due to SPC700 boot-timing differences between lsnes and Mesen 2, Mode 1
(src/smw_mesen_runner.py) and Mode 2 (src/patch_smw.py) provide direct Mesen 2
SNES verification of the identical 65C816 neural engine.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import struct

try:
    from . import smw_spec as spec
    from .smw_inram_65816 import Asm65816, build_smw_65816_payload
except ImportError:
    import smw_spec as spec
    from smw_inram_65816 import Asm65816, build_smw_65816_payload

REPO_ROOT = Path(__file__).resolve().parent.parent
PREFIX_PATH = REPO_ROOT / "data" / "smw_ace_prefix.r16m"
STAGE1_ADDR = 0x001E00


def build_snes_stage1_loader(target_24: int, payload_len: int) -> bytes:
    """Assemble a 65C816 Stage-1 serial loader at $00:1E00 that streams payload_len bytes into target_24."""
    padded_len = (payload_len + 1) & ~1
    a = Asm65816(STAGE1_ADDR)
    # Entered via JML $001E00: establish clean 65C816 state (D=$0000, DBR=$00, SP=$01FF, 8-bit A for MMIO!)
    a.imm16(0xF4, 0x0000); a.op(0x2B)  # PEA $0000; PLD -> D = $0000 (required for DP ops in payload!)
    a.imm8(0xE2, 0x20)           # SEP #$20 (8-bit A)
    a.imm8(0xC2, 0x10)           # REP #$10 (16-bit X, Y)
    a.imm8(0xA9, 0x00)
    a.op(0x48); a.op(0xAB)       # PHA; PLB -> DBR = $00 (required for $1EF0 & SMW main loop!)
    a.long24(0x8F, 0x004200)     # Disable NMI/IRQ/AutoJoy (8-bit write -> no $4201 clobber!)
    a.long24(0x8F, 0x00420C)     # Disable HDMA (8-bit write -> no $420D clobber!)
    a.imm16(0xA2, 0x01FF)        # LDX #$01FF (standard SMW stack top)
    a.op(0x9A)                   # TXS

    # Stream padded_len/2 16-bit words from Port 1 ($4016) into target_24..target_24+padded_len
    a.imm16(0xA2, 0x0000)        # LDX #0 (byte offset)
    a.label("word_lp")
    # Latch $4016
    a.imm8(0xE2, 0x20)           # SEP #$20 (8-bit A)
    a.imm8(0xA9, 0x01)
    a.long24(0x8F, 0x004016)
    a.imm8(0xA9, 0x00)
    a.long24(0x8F, 0x004016)

    # Read 16 serial bits from $4016 bit 0 into 16-bit scratch $00:1EF0
    a.imm16(0xA0, 0x0010)        # LDY #16
    a.label("bit_lp")
    a.long24(0xAF, 0x004016)     # LDA.l $004016
    a.op(0x4A)                   # LSR A -> bit 0 into Carry
    a.imm8(0xC2, 0x20)           # REP #$20
    a.abs16(0x2E, 0x1EF0)        # ROL $1EF0 (16-bit, DBR=$00)
    a.imm8(0xE2, 0x20)           # SEP #$20
    a.op(0x88)                   # DEY
    a.rel8(0xD0, "bit_lp")

    # Store 16-bit word at target_24 + X
    a.imm8(0xC2, 0x20)           # REP #$20
    a.abs16(0xAD, 0x1EF0)
    a.long24(0x9F, target_24)    # STA.l target_24,X
    a.op(0xE8); a.op(0xE8)       # INX; INX
    a.imm16(0xE0, padded_len)    # CPX #padded_len
    a.rel8(0xD0, "word_lp")

    # Set GameMode = $12 (PrepareLevel), invoke streamed 65C816 neural engine (initial 3-screen forge + splash;
    # note: continuous 60-FPS GM $14 streaming & GM $0B respawn require Mode 1 ROM hooks or Mode 2 Lua hooks),
    # re-enable NMI/AutoJoy, and re-enter SMW's main game loop cleanly via $00:806D!
    a.imm8(0xE2, 0x30)           # SEP #$30
    a.imm8(0xA9, 0x12)
    a.long24(0x8F, 0x7E0100)     # $7E:0100 = $12 (PrepareLevel)
    a.long24(0x22, target_24)    # JSL target_24 (forges stage + shows splash!)
    a.imm8(0xE2, 0x30)
    a.imm8(0xA9, 0x81)
    a.long24(0x8F, 0x004200)     # Re-enable NMI + AutoJoy
    a.long24(0x5C, 0x00806D)     # JML $00:806D (SMW Main Loop -> dispatches GM $12 with valid stack!)

    code, _, _, _ = a.assemble()
    if len(code) % 2 == 1:
        code += b"\xEA"
    return code


def encode_stage1_r16m(stage1_code: bytes, entry_24: int) -> bytes:
    """Encode Stage-1 65C816 code into $4218-$421F .r16m controller frames (tewtal protocol)."""
    out = bytearray()
    # Init frame: NOP; REP #$30; STZ $10; WAI; BRA $4218
    out.extend([0xC2, 0xEA, 0xCB, 0x10, 0x00, 0x00, 0x00, 0x00, 0x64, 0x30, 0xF8, 0x80, 0x00, 0x00, 0x00, 0x00])
    target = entry_24 & 0xFFFF
    for i in range(0, len(stage1_code), 2):
        lo, hi = stage1_code[i], stage1_code[i + 1]
        # LDA #imm16; STZ $10; WAI; BRA $4218
        out.extend([lo, 0xA9, 0xCB, 0x10, 0x00, 0x00, 0x00, 0x00, 0x64, hi, 0xF8, 0x80, 0x00, 0x00, 0x00, 0x00])
        # STA abs16; STZ $10; WAI; BRA $4218
        out.extend([target & 0xFF, 0x8D, 0xCB, 0x10, 0x00, 0x00, 0x00, 0x00, 0x64, (target >> 8) & 0xFF, 0xF8, 0x80, 0x00, 0x00, 0x00, 0x00])
        target += 2
    # Final jump frame: JML entry_24
    out.extend([
        entry_24 & 0xFF, 0x5C, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        (entry_24 >> 16) & 0xFF, (entry_24 >> 8) & 0xFF, 0xF8, 0x80, 0x00, 0x00, 0x00, 0x00,
    ])
    return bytes(out)


def encode_stage2_r16m(payload_bytes: bytes) -> bytes:
    """Encode payload_bytes as 16-bit words on Port 1 (.r16m 16 B/poll)."""
    padded = payload_bytes + (b"\x00" if (len(payload_bytes) % 2) else b"")
    out = bytearray()
    for i in range(0, len(padded), 2):
        word = struct.unpack_from("<H", padded, i)[0]
        # Big-endian in .r16m Port 1 (bytes 0..1) so 16 MSB-first serial reads reconstruct word
        out.extend([(word >> 8) & 0xFF, word & 0xFF] + [0x00] * 14)
    return bytes(out)


def build_pure_ace_r16m(out_path: Path) -> dict[str, int]:
    prefix = PREFIX_PATH.read_bytes()
    payload = build_smw_65816_payload(origin_24=spec.SMW_WRAM_CODE_BASE)
    stage1_code = build_snes_stage1_loader(spec.SMW_WRAM_CODE_BASE, len(payload.code_and_data))
    s1_r16m = encode_stage1_r16m(stage1_code, STAGE1_ADDR)
    s2_r16m = encode_stage2_r16m(payload.code_and_data)

    movie = prefix + s1_r16m + s2_r16m
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(movie)

    stats = {
        "prefix_polls": len(prefix) // 16,
        "stage1_code_bytes": len(stage1_code),
        "stage1_polls": len(s1_r16m) // 16,
        "stage2_payload_bytes": len(payload.code_and_data),
        "stage2_polls": len(s2_r16m) // 16,
        "total_polls": len(movie) // 16,
        "total_bytes": len(movie),
    }
    print(f"Built pure-controller SMW ACE movie: {out_path}")
    for k, v in stats.items():
        print(f"  {k:<22}: {v:,}")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Build pure-controller .r16m SMW ACE + 65C816 Neural Engine movie.")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "roms" / "smw_pure_ace_neural.r16m")
    args = parser.parse_args()
    build_pure_ace_r16m(args.out)


if __name__ == "__main__":
    main()
