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
import os
import re
import subprocess
import sys
import zlib
from pathlib import Path

FORBIDDEN_SHA1 = {
    "6b47bb75d16514b6a476aa0c73a683a2a4c18765": "Super Mario World (USA) Rev 0 SNES ROM",
    "f977afabf24ed269d86366209a460450bbc37e76": "Super Mario World (Japan) Rev 0 SNES ROM",
    "56265120a74b55260ff7cacc00da1f21cbcb64f4": "Super Mario World (Europe) PAL Rev 0 SNES ROM",
    "46bf36be1c3a2ce9de7581323370bd2d891ad5a1": "Super Mario World (Europe) PAL Rev 1 SNES ROM",
    "c05817c5b7df2fbfe631563e0b37237156a8f6b6": "Super Mario World (Japan) alt dump",
    "34452b738282064d68582623b9d7267f1519363d": "Super Mario World (Europe) alt dump",
    "b1d6574c078772e96f9d29c82665868621c37218": "Super Mario World (Europe) Rev 1 alt dump",
}
FORBIDDEN_CRC32_EXACT_SIZE = {
    (524288, 0xB19ED489): "Super Mario World (USA) 512 KiB LoROM",
}
FORBIDDEN_EXTS = {
    ".sfc", ".smc", ".swc", ".fig", ".ips", ".bps", ".ups", ".xdelta",
    ".srm", ".sav", ".zip", ".7z", ".rar", ".tar", ".gz", ".bz2", ".xz",
    ".png", ".jpg", ".jpeg", ".gif", ".mp4", ".mov", ".webm", ".spc", ".mss", ".mst",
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
    candidates = [("", data)]
    if len(data) >= 512 and (len(data) % 1024) == 512:
        candidates.append((" (after 512 B SMC header)", data[512:]))
    for suffix, blob in candidates:
        sha1 = hashlib.sha1(blob).hexdigest()
        if sha1 in FORBIDDEN_SHA1:
            errors.append(f"[{source_label}] {rel}: matches forbidden SHA-1 ({FORBIDDEN_SHA1[sha1]}){suffix}")
        crc = zlib.crc32(blob) & 0xFFFFFFFF
        if (len(blob), crc) in FORBIDDEN_CRC32_EXACT_SIZE:
            errors.append(
                f"[{source_label}] {rel}: matches forbidden CRC32 ({FORBIDDEN_CRC32_EXACT_SIZE[(len(blob), crc)]}){suffix}"
            )
    if Path(rel).name == ".gitignore":
        for ln in data.decode("utf-8", errors="replace").splitlines():
            s = ln.strip()
            if s.startswith("!"):
                errors.append(f"[{source_label}] {rel}: contains forbidden negation rule: {s}")
    if ext in TEXT_PATH_SCAN_EXTS:
        text = data.decode("utf-8", errors="replace")
        if rel != "scripts/check_clean_room.py":
            for forbidden_pfx in ("/Users/", "/home/", "C:\\Users\\", "C:/Users/"):
                if forbidden_pfx in text:
                    errors.append(f"[{source_label}] {rel}: contains hardcoded local home path ({forbidden_pfx})")
    if ext in HEADER_CHECK_EXTS:
        text = data.decode("utf-8", errors="replace")
        head = "\n".join(text.splitlines()[:12])
        if "SPDX-License-Identifier: MIT" not in head or "Marsmensch" not in head or "2026" not in head:
            errors.append(f"[{source_label}] {rel}: missing MIT SPDX/copyright header")
        return True
    return False


CANONICAL_MIT_BODY = (
    "MIT License Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com> "
    "Permission is hereby granted, free of charge, to any person obtaining a copy "
    "of this software and associated documentation files (the \"Software\"), to deal "
    "in the Software without restriction, including without limitation the rights "
    "to use, copy, modify, merge, publish, distribute, sublicense, and/or sell "
    "copies of the Software, and to permit persons to whom the Software is "
    "furnished to do so, subject to the following conditions: "
    "The above copyright notice and this permission notice shall be included in all "
    "copies or substantial portions of the Software. "
    "THE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR "
    "IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, "
    "FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE "
    "AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER "
    "LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, "
    "OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE "
    "SOFTWARE."
)


def check_policy_files(lic_text: str, gi_text: str, source_label: str, errors: list[str]) -> None:
    if " ".join(lic_text.split()) != CANONICAL_MIT_BODY:
        errors.append(f"[{source_label}] LICENSE does not match canonical MIT License text for Marsmensch (2026)")
    gi_lines = [ln.strip() for ln in gi_text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    gi_set = set(gi_lines)
    req_rules = ("*.sfc", "*.smc", "roms/", "*.ips", "*.bps", "*.zip")
    for req in req_rules:
        if req not in gi_set:
            errors.append(f"[{source_label}] .gitignore missing clean-room rule: {req}")
    for ln in gi_lines:
        if ln.startswith("!"):
            errors.append(f"[{source_label}] .gitignore contains forbidden negation rule: {ln}")


def check_showcase_text(txt: str, source_label: str, errors: list[str]) -> None:
    """Enforce structural no-cheat / no-mid-gameplay-cut invariants on showcase script text."""
    forbidden_regexes = (
        (r"emu\.write\(\s*0x0*9[4-7]\b", "Mario X/Y teleport cheat forbidden in showcase script"),
        (r"emu\.write\(\s*0x1b00[01]\b", "Live neural LFSR RNG rigging forbidden in showcase script"),
        (r"emit_chapter\s*\(", "Mid-gameplay fullscreen chapter-card cut forbidden in showcase script"),
        (r"GOAL TAPE CLEARED!", "Stale Goal-Tape banner forbidden (engine uses 1-frame MVN ring-buffer wrap)"),
    )
    for pat, reason in forbidden_regexes:
        if re.search(pat, txt, flags=re.IGNORECASE):
            errors.append(f"[showcase-integrity:{source_label}] scripts/record_smw_showcase.py matches `{pat}`: {reason}")
    for m in re.finditer(r"emu\.write\(\s*0x0*19\s*,\s*(0x[0-9a-fA-F]+|\d+)", txt, flags=re.IGNORECASE):
        val = int(m.group(1), 0)
        if val != 0:
            errors.append(
                f"[showcase-integrity:{source_label}] scripts/record_smw_showcase.py writes non-zero ${val:02X} to $0019 "
                "(silent power-up grant forbidden)"
            )
    for m in re.finditer(r"emu\.write\(\s*0x1497\s*,\s*(0x[0-9a-fA-F]+|\d+)", txt, flags=re.IGNORECASE):
        val = int(m.group(1), 0)
        if val != 0:
            errors.append(
                f"[showcase-integrity:{source_label}] scripts/record_smw_showcase.py writes non-zero ${val:02X} to $1497 "
                "(causes Mario invisibility blink during live gameplay)"
            )


def check_showcase_integrity(repo_root: Path, idx_map: dict[str, bytes], errors: list[str]) -> None:
    """Audit both worktree and staged Git index versions of scripts/record_smw_showcase.py."""
    sc_rel = "scripts/record_smw_showcase.py"
    sc_path = repo_root / sc_rel
    if sc_path.is_file():
        check_showcase_text(sc_path.read_text(encoding="utf-8", errors="replace"), "worktree", errors)
    if sc_rel in idx_map:
        idx_txt = idx_map[sc_rel].decode("utf-8", errors="replace")
        check_showcase_text(idx_txt, "git-index", errors)


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    errors: list[str] = []

    lic = repo_root / "LICENSE"
    gi = repo_root / ".gitignore"
    check_policy_files(
        lic.read_text(encoding="utf-8") if lic.is_file() else "",
        gi.read_text(encoding="utf-8") if gi.is_file() else "",
        "worktree",
        errors,
    )

    # 1. Audit working tree (tracked + untracked non-ignored)
    wt_rels = list_git_paths(repo_root, staged_only=False)
    wt_set = set(wt_rels)
    src_checked = 0
    for rel in wt_rels:
        p = repo_root / rel
        if p.is_file():
            if check_blob(rel, p.read_bytes(), "worktree", errors):
                src_checked += 1

    # 1b. Also audit ANY nested .gitignore on disk (even inside ignored directories)
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        if ".gitignore" in filenames:
            gi_path = Path(dirpath) / ".gitignore"
            rel_gi = gi_path.relative_to(repo_root).as_posix()
            if rel_gi not in wt_set:
                check_blob(rel_gi, gi_path.read_bytes(), "worktree-ignored", errors)

    # 2. Audit staged Git index blobs directly (including LICENSE & .gitignore!)
    idx_rels = list_git_paths(repo_root, staged_only=True)
    idx_map: dict[str, bytes] = {}
    for rel in idx_rels:
        proc = subprocess.run(["git", "show", f":{rel}"], cwd=repo_root, capture_output=True, check=True)
        idx_map[rel] = proc.stdout
        check_blob(rel, proc.stdout, "git-index", errors)
    check_policy_files(
        idx_map.get("LICENSE", b"").decode("utf-8", errors="replace"),
        idx_map.get(".gitignore", b"").decode("utf-8", errors="replace"),
        "git-index",
        errors,
    )
    check_showcase_integrity(repo_root, idx_map, errors)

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
