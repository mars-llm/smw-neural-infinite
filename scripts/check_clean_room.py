#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
"""Clean-room repository auditor for smw-neural-infinite."""

from __future__ import annotations

import hashlib
import subprocess
import sys
import zlib
from pathlib import Path

FORBIDDEN_SHA1 = {
    "6b47bb75d16514b6a476aa0c73a683a2a4c18765": "Super Mario World (USA) SNES ROM",
}
FORBIDDEN_CRC32_EXACT_SIZE = {
    (524288, 0xB19ED489): "Super Mario World (USA) 512 KiB LoROM",
}
FORBIDDEN_EXTS = {".sfc", ".smc", ".swc", ".fig", ".ips", ".bps", ".ups", ".xdelta", ".srm", ".sav", ".zip", ".7z"}
HEADER_CHECK_EXTS = {".py", ".c", ".h", ".lua", ".sh", ".html", ".js"}


def list_repo_files(repo_root: Path) -> list[Path]:
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=repo_root,
        capture_output=True,
        check=True,
    )
    rels = sorted({p for p in proc.stdout.decode("utf-8", errors="replace").split("\0") if p})
    return [repo_root / r for r in rels if (repo_root / r).is_file()]


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    errors: list[str] = []

    lic = repo_root / "LICENSE"
    if not lic.is_file() or "MIT License" not in lic.read_text(encoding="utf-8") or "Marsmensch" not in lic.read_text(encoding="utf-8"):
        errors.append("LICENSE must contain MIT License for Marsmensch (2026)")

    gi = repo_root / ".gitignore"
    gi_lines = {ln.strip() for ln in gi.read_text(encoding="utf-8").splitlines()} if gi.is_file() else set()
    for req in ("*.sfc", "*.smc", "roms/", "*.ips", "*.bps", "*.zip"):
        if req not in gi_lines:
            errors.append(f".gitignore missing clean-room rule: {req}")

    files = list_repo_files(repo_root)
    src_checked = 0
    for path in files:
        rel = path.relative_to(repo_root).as_posix()
        ext = path.suffix.lower()
        if ext in FORBIDDEN_EXTS:
            errors.append(f"forbidden binary/ROM file in repo: {rel}")
        data = path.read_bytes()
        sha1 = hashlib.sha1(data).hexdigest()
        if sha1 in FORBIDDEN_SHA1:
            errors.append(f"{rel}: matches forbidden SHA-1 ({FORBIDDEN_SHA1[sha1]})")
        crc = zlib.crc32(data) & 0xFFFFFFFF
        if (len(data), crc) in FORBIDDEN_CRC32_EXACT_SIZE:
            errors.append(f"{rel}: matches forbidden CRC32 ({FORBIDDEN_CRC32_EXACT_SIZE[(len(data), crc)]})")
        if ext in HEADER_CHECK_EXTS:
            src_checked += 1
            text = path.read_text(encoding="utf-8")
            head = "\n".join(text.splitlines()[:12])
            if "SPDX-License-Identifier: MIT" not in head or "Marsmensch" not in head or "2026" not in head:
                errors.append(f"{rel}: missing MIT SPDX/copyright header")
            if rel != "scripts/check_clean_room.py":
                for forbidden_pfx in ("/Users/", "/home/"):
                    if forbidden_pfx in text:
                        errors.append(f"{rel}: contains hardcoded local home path ({forbidden_pfx})")

    if errors:
        print(f"FAIL: clean-room audit failed ({len(errors)} issue(s))")
        for e in errors:
            print(f"  - {e}")
        return 1

    print(f"PASS: clean-room audit succeeded (files={len(files)}, mit_headers={src_checked}, roms_tracked=0)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
