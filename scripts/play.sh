#!/usr/bin/env bash
# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
# One-command launcher for Endless Super Mario World (1990 SNES).
# Usage:
#   ./scripts/play.sh [path/to/Super Mario World (USA).sfc] [--ace] [--mesen /path/to/Mesen]
#   ./scripts/play.sh --web [--rebuild-web]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [[ -n "${PYTHON:-}" ]]; then
  PY="$PYTHON"
elif [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/python" ]]; then
  PY="$VIRTUAL_ENV/bin/python"
elif [[ -x "$REPO_ROOT/venv/bin/python" ]]; then
  PY="$REPO_ROOT/venv/bin/python"
elif [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  PY="$REPO_ROOT/.venv/bin/python"
else
  PY="$(command -v python3 || echo python)"
fi

MODE="patched"
MODE_SET=0
ROM_PATH=""
POS_ARGS=0
REBUILD_WEB=0
MESEN="${MESEN_BIN:-/Applications/Mesen.app/Contents/MacOS/Mesen}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      echo "Usage: ./scripts/play.sh [/path/to/Super Mario World.sfc] [--ace] [--mesen /path/to/Mesen]"
      echo "       ./scripts/play.sh --web [--rebuild-web]"
      exit 0
      ;;
    --web)
      if [[ "$MODE_SET" -eq 1 && "$MODE" != "web" ]]; then
        echo "Error: --web cannot be combined with --ace." >&2
        exit 1
      fi
      MODE="web"
      MODE_SET=1
      shift
      ;;
    --rebuild-web)
      REBUILD_WEB=1
      shift
      ;;
    --ace)
      if [[ "$MODE_SET" -eq 1 && "$MODE" != "ace" ]]; then
        echo "Error: --ace cannot be combined with --web." >&2
        exit 1
      fi
      MODE="ace"
      MODE_SET=1
      shift
      ;;
    --mesen)
      if [[ $# -lt 2 || -z "$2" || "$2" == -* ]]; then
        echo "Error: --mesen requires a path to the Mesen executable." >&2
        exit 1
      fi
      MESEN="$2"
      shift 2
      ;;
    --)
      shift
      while [[ $# -gt 0 ]]; do
        POS_ARGS=$((POS_ARGS + 1))
        ROM_PATH="$1"
        shift
      done
      ;;
    -*)
      echo "Error: Unknown option '$1'. Run ./scripts/play.sh --help for usage." >&2
      exit 1
      ;;
    *)
      POS_ARGS=$((POS_ARGS + 1))
      ROM_PATH="$1"
      shift
      ;;
  esac
done

if [[ "$REBUILD_WEB" -eq 1 && "$MODE" != "web" ]]; then
  echo "Error: --rebuild-web is only valid together with --web." >&2
  exit 1
fi

if [[ "$MODE" == "web" ]]; then
  if [[ "$POS_ARGS" -gt 0 ]]; then
    echo "Usage: ./scripts/play.sh --web [--rebuild-web] (select your ROM inside the browser UI)" >&2
    exit 1
  fi
  if [[ "$REBUILD_WEB" -eq 1 || ! -f "$REPO_ROOT/web/smw_patch_payload.bin" || ! -f "$REPO_ROOT/web/smw_auto_ace_mesen.lua" ]]; then
    if ! "$PY" -c "import numpy" >/dev/null 2>&1; then
      echo "Error: Python ($PY) is missing 'numpy'. Run: python3 -m venv venv && ./venv/bin/pip install -r requirements.txt" >&2
      exit 1
    fi
  fi
  if [[ "$REBUILD_WEB" -eq 1 || ! -f "$REPO_ROOT/web/smw_patch_payload.bin" ]]; then
    "$PY" "$REPO_ROOT/src/patch_smw.py" --emit-patch-bundle "$REPO_ROOT/web/smw_patch_payload.bin"
  fi
  if [[ "$REBUILD_WEB" -eq 1 || ! -f "$REPO_ROOT/web/smw_auto_ace_mesen.lua" ]]; then
    "$PY" "$REPO_ROOT/src/smw_auto_ace_play.py" --emit-lua "$REPO_ROOT/web/smw_auto_ace_mesen.lua"
  fi
  echo "[INFO] Serving interactive SMW Neural Web Demo at http://127.0.0.1:4176/ (open in your browser)"
  exec "$PY" -m http.server 4176 --bind 127.0.0.1 --directory "$REPO_ROOT/web"
fi

if [[ "$POS_ARGS" -gt 1 ]]; then
  echo "Usage: ./scripts/play.sh [/path/to/Super Mario World.sfc] [--ace] [--mesen /path/to/Mesen]" >&2
  exit 1
fi

if [[ -z "$ROM_PATH" ]]; then
  ROM_PATH="$REPO_ROOT/roms/Super Mario World (USA).sfc"
fi

if [[ ! -f "$ROM_PATH" ]]; then
  echo "Usage: ./scripts/play.sh [/path/to/Super Mario World.sfc] [--ace] [--mesen /path/to/Mesen]" >&2
  echo "       ./scripts/play.sh --web [--rebuild-web]" >&2
  echo "Accepts 524,288 B (.sfc) or 524,800 B (.smc) stock SMW ROMs (USA verified; JP/PAL synthetic-tested for Mode 2; USA for --ace)." >&2
  exit 1
fi

if [[ "$MODE" == "ace" ]]; then
  if ! "$PY" -c "import numpy" >/dev/null 2>&1; then
    echo "Error: Python ($PY) is missing 'numpy'. Run: python3 -m venv venv && ./venv/bin/pip install -r requirements.txt" >&2
    exit 1
  fi
  exec "$PY" "$REPO_ROOT/src/smw_auto_ace_play.py" --rom "$ROM_PATH" --mesen "$MESEN"
fi

if ! "$PY" -c "import numpy" >/dev/null 2>&1; then
  echo "Error: Python ($PY) is missing 'numpy'. Run: python3 -m venv venv && ./venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi

OUT_ROM="$REPO_ROOT/roms/smw_neural_infinite.sfc"
"$PY" "$REPO_ROOT/src/patch_smw.py" --base-rom "$ROM_PATH" --out "$OUT_ROM"

if [[ -x "$MESEN" ]]; then
  echo "[INFO] Launching $OUT_ROM in Mesen 2 ($MESEN)..."
  echo "[INFO] Enter Yoshi's Island 2 -> NEURAL ENDLESS Splash -> press START for 60-FPS streaming, 32x32 Battle Mech & 1-frame MVN wraps!"
  exec "$MESEN" "$OUT_ROM"
else
  echo "[OK] Built $OUT_ROM (524,288 B). Open it in Mesen 2 (or set MESEN_BIN / --mesen), bsnes, Snes9x, or a SNES flash cart."
fi
