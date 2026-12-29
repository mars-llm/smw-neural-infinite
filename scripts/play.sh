#!/usr/bin/env bash
# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
# One-command launcher for Endless Super Mario World (1990 SNES).
# Usage:
#   ./scripts/play.sh [path/to/Super Mario World (USA).sfc] [--ace | --web]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [[ -n "${PYTHON:-}" ]]; then
  PY="$PYTHON"
elif [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/python" ]]; then
  PY="$VIRTUAL_ENV/bin/python"
elif [[ -x "$REPO_ROOT/venv/bin/python" ]]; then
  PY="$REPO_ROOT/venv/bin/python"
else
  PY="$(command -v python3 || echo python)"
fi

MODE="patched"
ROM_PATH=""
for arg in "$@"; do
  if [[ "$arg" == "--web" ]]; then
    MODE="web"
  elif [[ "$arg" == "--ace" ]]; then
    MODE="ace"
  else
    ROM_PATH="$arg"
  fi
done

if [[ "$MODE" == "web" ]]; then
  if [[ -n "$ROM_PATH" ]]; then
    echo "Usage: ./scripts/play.sh --web (do not pass a ROM path; select your ROM inside the browser UI)" >&2
    exit 1
  fi
  "$PY" "$REPO_ROOT/src/patch_smw.py" --emit-patch-bundle "$REPO_ROOT/web/smw_patch_payload.bin"
  "$PY" "$REPO_ROOT/src/smw_auto_ace_play.py" --emit-lua "$REPO_ROOT/web/smw_auto_ace_mesen.lua"
  echo "[INFO] Serving interactive SMW Neural Web Demo at http://127.0.0.1:4176/"
  exec "$PY" -m http.server 4176 --bind 127.0.0.1 --directory "$REPO_ROOT/web"
fi

if [[ -z "$ROM_PATH" ]]; then
  ROM_PATH="$REPO_ROOT/roms/Super Mario World (USA).sfc"
fi

if [[ ! -f "$ROM_PATH" ]]; then
  echo "Usage: ./scripts/play.sh [/path/to/Super Mario World.sfc | --ace | --web]" >&2
  echo "Accepts 524,288 B (.sfc) or 524,800 B (.smc) stock SMW ROMs (USA/Japan/PAL for Mode 2; USA for --ace)." >&2
  exit 1
fi

if [[ "$MODE" == "ace" ]]; then
  exec "$PY" "$REPO_ROOT/src/smw_auto_ace_play.py" --rom "$ROM_PATH"
fi

OUT_ROM="$REPO_ROOT/roms/smw_neural_infinite.sfc"
"$PY" "$REPO_ROOT/src/patch_smw.py" --base-rom "$ROM_PATH" --out "$OUT_ROM"

MESEN="/Applications/Mesen.app/Contents/MacOS/Mesen"
if [[ -x "$MESEN" ]]; then
  echo "[INFO] Launching Endless Super Mario World in Mesen 2..."
  echo "[INFO] Enter Yoshi's Island 2 -> NEURAL SMW Pixel-Art Splash Logo -> press START to play 4-biome endless stages!"
  exec "$MESEN" "$OUT_ROM"
else
  echo "[OK] Built $OUT_ROM (524,288 B). Open it in Mesen 2, bsnes, Snes9x, or a real SNES flash cart."
fi
