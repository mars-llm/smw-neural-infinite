#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -z "${PYTHON:-}" ]]; then
  if [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/python" ]]; then
    PYTHON="$VIRTUAL_ENV/bin/python"
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON="python3"
  else
    PYTHON="python"
  fi
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/smw_neural_verify.XXXXXXXX")"
trap 'rm -rf "$WORK"' EXIT INT TERM

PASSED=0
SKIPPED=0

echo "=== [1/6] Clean-Room Repository & License Audit ==="
"$PYTHON" scripts/check_clean_room.py
PASSED=$((PASSED + 1))

echo "=== [2/6] From-Scratch 658-Byte Phase-Free Per-Tile 65C816 Neural Retrain ==="
"$PYTHON" src/train_smw_neural.py --out "$WORK/retrained.npz" --epochs 200
PASSED=$((PASSED + 1))

echo "=== [3/6] Deterministic 65C816 Assembler & Reference Simulation Check ==="
"$PYTHON" src/smw_inram_65816.py
PASSED=$((PASSED + 1))

MESEN_BIN="${MESEN_BIN:-/Applications/Mesen.app/Contents/MacOS/Mesen}"
ROM_PATH="roms/Super Mario World (USA).sfc"

echo "=== [4/6] Mode 1: Unmodified-ROM In-WRAM 65C816 Mesen 2 Exact-Seed Parity ==="
if [[ -f "$ROM_PATH" && -x "$MESEN_BIN" ]]; then
  "$PYTHON" src/smw_mesen_runner.py --rom "$ROM_PATH" --mesen "$MESEN_BIN"
  PASSED=$((PASSED + 1))
else
  echo "SKIP: Local gitignored $ROM_PATH or Mesen 2 not found."
  SKIPPED=$((SKIPPED + 1))
fi

echo "=== [5/6] Mode 2: Clean-Room Bundle, Browser JS Parity & Native Goal-to-Goal Mesen 2 Test ==="
"$PYTHON" src/patch_smw.py --emit-patch-bundle "$WORK/smw_patch_payload.bin"
cmp -s "$WORK/smw_patch_payload.bin" "web/smw_patch_payload.bin"
echo "PASS: Clean-room web/smw_patch_payload.bin matches builder bit-for-bit!"
STAGE5_OK=1
if [[ -f "$ROM_PATH" ]]; then
  "$PYTHON" src/patch_smw.py --base-rom "$ROM_PATH" --self-test-regions
  "$PYTHON" src/patch_smw.py --base-rom "$ROM_PATH" --out "$WORK/smw_patched.sfc"
  if command -v node >/dev/null 2>&1; then
    "$PYTHON" -c '
import json, numpy as np
from src.train_smw_neural import rollout_stage_exact
d = np.load("weights/smw_neural_658b.npz")
_, rep, _, _ = rollout_stage_exact(0x1939, d["w1"].astype(np.int32), d["b1"].astype(np.int32), d["w2"].astype(np.int32), d["b2"].astype(np.int32))
print(json.dumps(rep[:, :16].tolist()))
' > "$WORK/py_preview_1939.json"
    node - "$ROM_PATH" "$WORK/smw_patched.sfc" "web/smw_patch_payload.bin" "web/index.html" "$WORK/py_preview_1939.json" <<'JS'
const fs = require("fs");
const [romPath, pyOutPath, bundlePath, htmlPath, previewJsonPath] = process.argv.slice(2);
const html = fs.readFileSync(htmlPath, "utf8");
const mPatch = html.match(/function parseBundle[\s\S]*?function patchSmwBytes[\s\S]*?\n      \}/);
const mPrev = html.match(/function runExactPerTileNeuralScreen[\s\S]*?\n      \}/);
if (!mPatch || !mPrev) throw new Error("SMW2 JS functions not found in web/index.html");
const run = new Function("buf", "raw", mPatch[0] + "\n" + mPrev[0] + `
  const bundle = parseBundle(buf);
  const patched = patchSmwBytes(bundle, raw).out;
  let doubleRejected = false;
  try { patchSmwBytes(bundle, patched); } catch (e) { doubleRejected = true; }
  const preview = runExactPerTileNeuralScreen(0x1939, bundle.weights).map((r) => Array.from(r));
  return { patched, doubleRejected, preview };
`);
const b = fs.readFileSync(bundlePath);
const res = run(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength), new Uint8Array(fs.readFileSync(romPath)));
const pyOut = new Uint8Array(fs.readFileSync(pyOutPath));
if (!res.doubleRejected) throw new Error("JS double-patch guard failed!");
if (res.patched.length !== pyOut.length) throw new Error("Length mismatch");
for (let i = 0; i < pyOut.length; i++) if (res.patched[i] !== pyOut[i]) throw new Error("Byte diff at " + i);
const pyPrev = JSON.parse(fs.readFileSync(previewJsonPath, "utf8"));
if (JSON.stringify(res.preview) !== JSON.stringify(pyPrev)) throw new Error("JS live preview != Python reference!");
console.log("PASS: Browser JS (patchSmwBytes + double-patch guard + 112-col neural preview) <-> Python 0-diff parity!");
JS
  else
    echo "SKIP: node not found — skipped browser JS <-> Python SMW2 parity check."
    SKIPPED=$((SKIPPED + 1))
    STAGE5_OK=0
  fi
  if [[ -x "$MESEN_BIN" ]]; then
    "$PYTHON" - "$WORK/smw_patched.sfc" "$MESEN_BIN" <<'PY'
import subprocess, sys, tempfile
from pathlib import Path
from src.smw_inram_65816 import (
    ST_LAST_SEED_HI, ST_LAST_SEED_LO, ST_LFSR_HI, ST_LFSR_LO, ST_STAGE_CNT,
    build_smw_65816_payload, simulate_smw_stage_python,
)
from src import smw_spec as spec

rom_path, mesen_bin = sys.argv[1], sys.argv[2]
payload = build_smw_65816_payload(origin_24=0x0FEF90)
# Pure controller playtest: ZERO Lua writes to $0100, $1493, or HUD!
# Verifies Stage 1 parity -> real Goal Tape -> native 65C816 GM$0B->$10 endless chain -> Stage 2 parity!
lua = f"""
local W = emu.memType.snesWorkRam
local f = 0
local ow_f = 0
local last_cnt = 0
local goal_touched = false
local jump_hold, spin_jump, prev_j = 0, false, false

local function read_tile(col, row)
  if col < 0 or row < 0 or row > 26 then return 0x0025 end
  local scr = math.floor(col / 16)
  local sc = col % 16
  local off = scr * 0x1B0 + row * 16 + sc
  return emu.read(0x1C800 + off, W) * 256 + emu.read(0x0C800 + off, W)
end
local function is_solid(t) return (t >= 0x100) or (t == 0x03F) end

emu.addEventCallback(function()
  local gm = emu.read(0x0100, W)
  local inp = {{}}
  if gm == 0x07 or gm == 0x08 or gm == 0x0A or gm == 0x0B then
    if (f % 16) < 4 then inp.start = true; inp.a = true end
  elseif gm == 0x14 and ow_f == 0 then
    inp.right = true
    if (f % 8) < 4 then inp.start = true; inp.a = true; inp.b = true end
  elseif gm == 0x0E and ow_f > 0 then
    local dt = f - ow_f
    if dt >= 20 and dt < 65 then inp.right = true
    elseif dt >= 90 and (dt % 16) < 4 then inp.a = true; inp.b = true end
  elseif gm == 0x14 and last_cnt >= 1 then
    local end_t = emu.read(0x1493, W)
    if end_t == 0 then
      local mx = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
      local my = emu.read(0x0096, W) + emu.read(0x0097, W) * 256
      local vy = emu.read(0x007D, W); if vy >= 128 then vy = vy - 256 end
      local on_ground = (emu.read(0x0077, W) & 0x04) ~= 0
      local col = math.floor((mx + 8) / 16)
      local foot_row = math.max(4, math.min(26, math.floor((my + 32) / 16)))
      if (not on_ground) and vy > 0 then jump_hold = 0 end
      local wall_ahead = is_solid(read_tile(col + 1, foot_row - 1))
                      or is_solid(read_tile(col + 1, foot_row - 2))
                      or is_solid(read_tile(col + 2, foot_row - 1))
      local pit_ahead  = (not is_solid(read_tile(col + 1, 24)))
                      or (not is_solid(read_tile(col + 2, 24)))
      local drop_ahead = (foot_row < 24) and ((not is_solid(read_tile(col + 1, foot_row))) or (not is_solid(read_tile(col + 2, foot_row))))
      local enemy_ahead = false
      for s = 0, 11 do
        local st = emu.read(0x14C8 + s, W)
        local sid = emu.read(0x009E + s, W)
        if st >= 8 and sid ~= 0x7B then
          local ex = emu.read(0x00E4 + s, W) + emu.read(0x14E0 + s, W) * 256
          local ey = emu.read(0x00D8 + s, W) + emu.read(0x14D4 + s, W) * 256
          if (ex - mx) > 2 and (ex - mx) < 46 and math.abs(ey - my) < 72 then enemy_ahead = true end
        end
      end
      inp.right = true
      if jump_hold > 0 or not on_ground then inp.y = true end
      if on_ground and (not prev_j) then
        if wall_ahead or pit_ahead or drop_ahead or enemy_ahead then
          jump_hold = 26
          spin_jump = enemy_ahead and (not wall_ahead) and (not pit_ahead)
        end
      end
      if jump_hold > 0 then
        if spin_jump then inp.a = true else inp.b = true end
        jump_hold = jump_hold - 1
      end
    end
  end
  prev_j = (inp.b == true) or (inp.a == true)
  emu.setInput(inp, 0)
end, emu.eventType.inputPolled)

emu.addEventCallback(function()
  f = f + 1
  local gm = emu.read(0x0100, W)
  if gm == 0x0E and ow_f == 0 then ow_f = f end
  local cnt = emu.read(0x10000 + 0x{ST_STAGE_CNT:04X}, W)
  if ow_f > 0 and gm == 0x14 and cnt > last_cnt then
    last_cnt = cnt
    local seed_lo = emu.read(0x10000 + 0x{ST_LAST_SEED_LO:04X}, W)
    local seed_hi = emu.read(0x10000 + 0x{ST_LAST_SEED_HI:04X}, W)
    local lfsr_lo = emu.read(0x10000 + 0x{ST_LFSR_LO:04X}, W)
    local lfsr_hi = emu.read(0x10000 + 0x{ST_LFSR_HI:04X}, W)
    local lo_t, hi_t = {{}}, {{}}
    for scr = {spec.SMW_FORGE_FIRST_SCREEN}, {spec.SMW_FORGE_FIRST_SCREEN + spec.SMW_FORGE_NUM_SCREENS - 1} do
      for r = {spec.SMW_FORGE_ROW_MIN}, {spec.SMW_FORGE_ROW_MAX + 2} do
        for c = 0, {spec.SMW_SCREEN_COLS - 1} do
          local off = scr * 0x1B0 + r * 16 + c
          lo_t[#lo_t+1] = string.format("%02X", emu.read(0xC800 + off, W))
          hi_t[#hi_t+1] = string.format("%02X", emu.read(0x1C800 + off, W))
        end
      end
    end
    print(string.format("PATCHED_FORGE cnt=%d seed=$%02X%02X lfsr_end=$%02X%02X lo=%s hi=%s",
      cnt, seed_hi, seed_lo, lfsr_hi, lfsr_lo, table.concat(lo_t), table.concat(hi_t)))
  end
  if last_cnt == 1 and gm == 0x14 and emu.read(0x1493, W) > 0 and not goal_touched then
    goal_touched = true
    print("PATCHED_GOAL_CLEARED cnt=1 f=" .. tostring(f))
  end
  if last_cnt >= 2 and goal_touched then
    print("PATCHED_SUMMARY status=PASS stages=" .. tostring(last_cnt) .. " frames=" .. tostring(f))
    emu.stop(0)
  end
  if f >= 5200 then
    print("PATCHED_SUMMARY status=FAIL stages=" .. tostring(last_cnt) .. " goal=" .. tostring(goal_touched) .. " frames=" .. tostring(f))
    emu.stop(1)
  end
end, emu.eventType.endFrame)
"""
tf = Path(tempfile.mktemp(suffix=".lua"))
tf.write_text(lua)
try:
    r = subprocess.run([mesen_bin, "--testRunner", str(tf), rom_path], capture_output=True, text=True, check=True)
    seeds = []
    goal_ok = False
    for ln in r.stdout.splitlines():
        if ln.startswith("PATCHED_GOAL_CLEARED "):
            goal_ok = True
        elif ln.startswith("PATCHED_FORGE "):
            parts = dict(tok.split("=", 1) for tok in ln.split()[1:] if "=" in tok)
            cnt = int(parts["cnt"])
            seed = int(parts["seed"].lstrip("$"), 16)
            lfsr_end = int(parts["lfsr_end"].lstrip("$"), 16)
            lo_b, hi_b = bytes.fromhex(parts["lo"]), bytes.fromhex(parts["hi"])
            exp_lo, exp_hi, _, edits, exp_lfsr = simulate_smw_stage_python(seed, payload)
            assert lo_b == exp_lo and hi_b == exp_hi and lfsr_end == exp_lfsr, f"Mode 2 Stage {cnt} parity mismatch!"
            seeds.append(seed)
            print(f"PASS: Mode 2 Stage {cnt} per-tile parity verified ({len(lo_b):,}/{len(lo_b):,} Map16 tiles, edits={edits}/1120, seed=0x{seed:04X})!")
    assert goal_ok and len(seeds) >= 2 and seeds[0] != seeds[1], f"Native Goal-to-Goal chain failed: goal={goal_ok}, seeds={seeds}"
    print(f"PASS: Unassisted Mode 2 Goal Tape clear -> native 65C816 GM$0B->$10 endless chain verified (Stage 1 0x{seeds[0]:04X} -> Stage 2 0x{seeds[1]:04X}, 0 Lua memory writes)!")
finally:
    tf.unlink(missing_ok=True)
PY
    if [[ "$STAGE5_OK" -eq 1 ]]; then
      PASSED=$((PASSED + 1))
    fi
  else
    echo "SKIP: Mesen 2 not found — skipped Mode 2 Mesen 2 playtest."
    SKIPPED=$((SKIPPED + 1))
  fi
else
  echo "SKIP: Local gitignored $ROM_PATH not found — skipped ROM patching & Mesen 2 tests."
  SKIPPED=$((SKIPPED + 1))
fi

echo "=== [6/6] Pure-Controller .r16m SMW ACE Movie Determinism Check ==="
"$PYTHON" src/build_smw_pure_ace_r16m.py --out "$WORK/smw_ace_1.r16m"
"$PYTHON" src/build_smw_pure_ace_r16m.py --out "$WORK/smw_ace_2.r16m"
cmp -s "$WORK/smw_ace_1.r16m" "$WORK/smw_ace_2.r16m"
echo "PASS: Deterministic pure-controller .r16m SMW ACE movie build verified bit-for-bit!"
PASSED=$((PASSED + 1))

echo ""
echo "VERIFICATION COMPLETE: ${PASSED} passed, ${SKIPPED} skipped (6 stages total)."
