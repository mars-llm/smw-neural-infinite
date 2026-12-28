#!/usr/bin/env bash
# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
# One-command launcher for Endless Super Mario World (1990 SNES).
# Usage:
#   ./scripts/play.sh [path/to/Super Mario World (USA).sfc] [--web]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-/Users/mars/code/mars-llm/super-giovanni-llm/venv/bin/python}"
if [[ ! -x "$PY" ]]; then
  PY="python3"
fi

WEB_ONLY=0
ROM_PATH=""
for arg in "$@"; do
  if [[ "$arg" == "--web" ]]; then
    WEB_ONLY=1
  else
    ROM_PATH="$arg"
  fi
done

if [[ "$WEB_ONLY" -eq 1 ]]; then
  "$PY" "$REPO_ROOT/src/patch_smw.py" --emit-patch-bundle "$REPO_ROOT/web/smw_patch_payload.bin"
  echo "[INFO] Serving clean-room SMW browser patcher at http://127.0.0.1:4176/"
  exec "$PY" -m http.server 4176 --bind 127.0.0.1 --directory "$REPO_ROOT/web"
fi

if [[ -z "$ROM_PATH" ]]; then
  ROM_PATH="$REPO_ROOT/roms/Super Mario World (USA).sfc"
fi

if [[ ! -f "$ROM_PATH" ]]; then
  echo "Usage: ./scripts/play.sh [/path/to/Super Mario World (USA).sfc | --web]" >&2
  echo "Expected user-supplied Super Mario World (USA) ROM (524,288 B, SHA-1 6b47bb75d16514b6a476aa0c73a683a2a4c18765)." >&2
  exit 1
fi

OUT_ROM="$REPO_ROOT/roms/smw_neural_infinite.sfc"
"$PY" "$REPO_ROOT/src/patch_smw.py" --base-rom "$ROM_PATH" --out "$OUT_ROM"

MESEN="/Applications/Mesen.app/Contents/MacOS/Mesen"
if [[ -x "$MESEN" ]]; then
  echo "[INFO] Launching Endless Super Mario World in Mesen 2..."
  echo "[INFO] Enter Yoshi's Island 2 -> look for ★ x 1 + 1-UP ready chime -> YOU TAKE CONTROL!"
  exec "$MESEN" "$OUT_ROM"
else
  echo "[OK] Built $OUT_ROM (524,288 B). Open it in Mesen 2, bsnes, Snes9x, or a real SNES flash cart."
fi
