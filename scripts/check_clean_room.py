#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
"""Clean-room repository auditor for smw-neural-infinite.

Inspects BOTH staged Git index blobs (`git show :<path>`) and working-tree files
for forbidden ROM/archive extensions, known whole-ROM hashes, missing MIT headers,
and hardcoded local home paths across all tracked text/documentation files.
Note: Automated hash/extension checks cannot formally prove absence of arbitrary
embedded byte fragments; manual clean-room review remains required.
"""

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
FORBIDDEN_EXTS = {
    ".sfc", ".smc", ".swc", ".fig", ".ips", ".bps", ".ups", ".xdelta",
    ".srm", ".sav", ".zip", ".7z", ".rar", ".tar", ".gz", ".bz2", ".xz",
}
HEADER_CHECK_EXTS = {".py", ".c", ".h", ".lua", ".sh", ".html", ".js"}
TEXT_PATH_SCAN_EXTS = HEADER_CHECK_EXTS | {".md", ".txt", ".json", ".yml", ".yaml", ".toml"}


def list_git_paths(repo_root: Path, staged_only: bool = False) -> list[str]:
    cmd = ["git", "ls-files", "-z", "--cached"]
    if not staged_only:
        cmd.extend(["--others", "--exclude-standard"])
    proc = subprocess.run(cmd, cwd=repo_root, capture_output=True, check=True)
    return sorted({p for p in proc.stdout.decode("utf-8", errors="replace").split("\0") if p})


def check_blob(rel: str, data: bytes, source_label: str, errors: list[str]) -> bool:
    ext = Path(rel).suffix.lower()
    if ext in FORBIDDEN_EXTS:
        errors.append(f"[{source_label}] forbidden binary/ROM/archive file in repo: {rel}")
    sha1 = hashlib.sha1(data).hexdigest()
    if sha1 in FORBIDDEN_SHA1:
        errors.append(f"[{source_label}] {rel}: matches forbidden SHA-1 ({FORBIDDEN_SHA1[sha1]})")
    crc = zlib.crc32(data) & 0xFFFFFFFF
    if (len(data), crc) in FORBIDDEN_CRC32_EXACT_SIZE:
        errors.append(
            f"[{source_label}] {rel}: matches forbidden CRC32 ({FORBIDDEN_CRC32_EXACT_SIZE[(len(data), crc)]})"
        )
    if ext in TEXT_PATH_SCAN_EXTS:
        text = data.decode("utf-8", errors="replace")
        if rel != "scripts/check_clean_room.py":
            for forbidden_pfx in ("/Users/", "/home/", "C:\\Users\\"):
                if forbidden_pfx in text:
                    errors.append(f"[{source_label}] {rel}: contains hardcoded local home path ({forbidden_pfx})")
    if ext in HEADER_CHECK_EXTS:
        text = data.decode("utf-8", errors="replace")
        head = "\n".join(text.splitlines()[:12])
        if "SPDX-License-Identifier: MIT" not in head or "Marsmensch" not in head or "2026" not in head:
            errors.append(f"[{source_label}] {rel}: missing MIT SPDX/copyright header")
        return True
    return False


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

    # 1. Audit working tree (tracked + untracked non-ignored)
    wt_rels = list_git_paths(repo_root, staged_only=False)
    src_checked = 0
    for rel in wt_rels:
        p = repo_root / rel
        if p.is_file():
            if check_blob(rel, p.read_bytes(), "worktree", errors):
                src_checked += 1

    # 2. Audit staged Git index blobs directly (catches staged ROMs/paths even if working tree was cleaned!)
    idx_rels = list_git_paths(repo_root, staged_only=True)
    for rel in idx_rels:
        proc = subprocess.run(["git", "show", f":{rel}"], cwd=repo_root, capture_output=True, check=True)
        check_blob(rel, proc.stdout, "git-index", errors)

    if errors:
        print(f"FAIL: clean-room audit failed ({len(errors)} issue(s))")
        for e in errors:
            print(f"  - {e}")
        return 1

    print(
        f"PASS: clean-room audit succeeded (worktree_files={len(wt_rels)}, "
        f"index_blobs={len(idx_rels)}, mit_headers={src_checked}, roms_tracked=0)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
