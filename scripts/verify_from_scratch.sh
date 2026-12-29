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

echo "=== [5/6] Mode 2: Multi-Region Dynamic Signature Patcher & Standalone Mesen 2 Playtest ==="
if [[ -f "$ROM_PATH" && -x "$MESEN_BIN" ]]; then
  "$PYTHON" src/patch_smw.py --base-rom "$ROM_PATH" --self-test-regions
  "$PYTHON" src/patch_smw.py --base-rom "$ROM_PATH" --out "$WORK/smw_patched.sfc"
  "$PYTHON" - "$WORK/smw_patched.sfc" "$MESEN_BIN" <<'PY'
import subprocess, sys, tempfile
from pathlib import Path
from src.smw_inram_65816 import (
    ST_LAST_SEED_HI, ST_LAST_SEED_LO, ST_LFSR_HI, ST_LFSR_LO,
    build_smw_65816_payload, simulate_smw_stage_python,
)
from src import smw_spec as spec

rom_path, mesen_bin = sys.argv[1], sys.argv[2]
payload = build_smw_65816_payload(origin_24=0x0FEF90)
lua = f"""
local W = emu.memType.snesWorkRam
local f = 0
local ow_f = 0
local forged = false
emu.addEventCallback(function()
  local gm = emu.read(0x0100, W)
  local inp = {{}}
  if gm == 0x07 or gm == 0x08 or gm == 0x0A or gm == 0x0B then
    if (f % 16) < 4 then inp.start = true; inp.a = true end
  elseif gm == 0x14 and ow_f == 0 then
    if (f % 8) < 4 then inp.start = true; inp.a = true; inp.b = true end
  elseif gm == 0x0E and ow_f > 0 then
    local dt = f - ow_f
    if dt >= 20 and dt < 65 then inp.right = true
    elseif dt >= 90 and (dt % 16) < 4 then inp.a = true; inp.b = true end
  elseif gm == 0x14 and forged then
    inp.right = true; inp.y = true
    if (f % 48) < 14 then inp.b = true end
  end
  emu.setInput(inp, 0)
end, emu.eventType.inputPolled)
emu.addEventCallback(function()
  f = f + 1
  local gm = emu.read(0x0100, W)
  if gm == 0x0E and ow_f == 0 then ow_f = f end
  if ow_f > 0 and gm == 0x14 and not forged then
    forged = true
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
    print(string.format("PATCHED_FORGE seed=$%02X%02X lfsr_end=$%02X%02X lo=%s hi=%s",
      seed_hi, seed_lo, lfsr_hi, lfsr_lo, table.concat(lo_t), table.concat(hi_t)))
  end
  if forged and f >= 2200 then
    print("PATCHED_SUMMARY status=PASS frames=" .. tostring(f))
    emu.stop(0)
  end
  if f >= 2800 then
    print("PATCHED_SUMMARY status=FAIL frames=" .. tostring(f))
    emu.stop(1)
  end
end, emu.eventType.endFrame)
"""
tf = Path(tempfile.mktemp(suffix=".lua"))
tf.write_text(lua)
try:
    r = subprocess.run([mesen_bin, "--testRunner", str(tf), rom_path], capture_output=True, text=True, check=True)
    ok = False
    for ln in r.stdout.splitlines():
        if ln.startswith("PATCHED_FORGE "):
            parts = dict(tok.split("=", 1) for tok in ln.split()[1:] if "=" in tok)
            seed = int(parts["seed"].lstrip("$"), 16)
            lfsr_end = int(parts["lfsr_end"].lstrip("$"), 16)
            lo_b, hi_b = bytes.fromhex(parts["lo"]), bytes.fromhex(parts["hi"])
            exp_lo, exp_hi, _, edits, exp_lfsr = simulate_smw_stage_python(seed, payload)
            assert lo_b == exp_lo and hi_b == exp_hi and lfsr_end == exp_lfsr, "Mode 2 parity mismatch!"
            print(f"PASS: Standalone patched SMW ROM per-tile parity verified ({len(lo_b):,}/{len(lo_b):,} Map16 tiles, edits={edits}/1120, seed=0x{seed:04X})!")
            ok = True
    assert ok, "No PATCHED_FORGE output!"
finally:
    tf.unlink(missing_ok=True)
PY
  "$PYTHON" src/patch_smw.py --emit-patch-bundle "$WORK/smw_patch_payload.bin"
  cmp -s "$WORK/smw_patch_payload.bin" "web/smw_patch_payload.bin"
  echo "PASS: Clean-room web/smw_patch_payload.bin matches builder bit-for-bit!"
  if command -v node >/dev/null 2>&1; then
    node - "$ROM_PATH" "$WORK/smw_patched.sfc" "web/smw_patch_payload.bin" "web/index.html" <<'JS'
const fs = require("fs");
const [romPath, pyOutPath, bundlePath, htmlPath] = process.argv.slice(2);
const html = fs.readFileSync(htmlPath, "utf8");
const m = html.match(/function parseBundle[\s\S]*?function relocateCode[\s\S]*?\n      \}/);
if (!m) throw new Error("SMW2 JS patcher functions not found in web/index.html");
const run = new Function("buf", "raw", m[0] + `
  const bundle = parseBundle(buf);
  const layout = discoverSmwLayout(raw, bundle.code.length);
  const relocCode = relocateCode(bundle, layout.codeAddr24);
  const gm0bHook24 = (layout.codeBank << 16) | ((layout.codeAddr16 + bundle.gm0bRelOff) & 0xffff);
  const tramp = new Uint8Array([
    0x22, layout.codeAddr24 & 0xff, (layout.codeAddr24 >> 8) & 0xff, (layout.codeAddr24 >> 16) & 0xff,
    0x4c, layout.gm12Orig & 0xff, (layout.gm12Orig >> 8) & 0xff,
    0x22, gm0bHook24 & 0xff, (gm0bHook24 >> 8) & 0xff, (gm0bHook24 >> 16) & 0xff,
    0xd0, 0x03, 0x4c, layout.gm0bOrig & 0xff, (layout.gm0bOrig >> 8) & 0xff, 0x60,
  ]);
  const out = new Uint8Array(raw);
  const view = new DataView(out.buffer);
  out.set(relocCode, layout.codeFileOff);
  out.set(tramp, layout.trampOff);
  view.setUint16(layout.gm12PtrOff, layout.trampAddr, true);
  view.setUint16(layout.gm0bPtrOff, layout.trampAddr + 7, true);
  const marioSig = [0x30, 0x28, 0x31, 0x28, 0x32, 0x28, 0x33, 0x28, 0x34, 0x28];
  for (let i = 0; i <= 0x4000 - 24; i++) {
    let ok = true;
    for (let k = 0; k < 10; k++) if (out[i + k] !== marioSig[k]) { ok = false; break; }
    if (ok) {
      out.set([0x0e, 0x38, 0x17, 0x38, 0x0d, 0x38, 0x15, 0x38, 0x0e, 0x38, 0x1c, 0x38, 0x1c, 0x38], i + 10);
      break;
    }
  }
  out[0x7fdc] = 0xff; out[0x7fdd] = 0xff; out[0x7fde] = 0x00; out[0x7fdf] = 0x00;
  let sum = 0; for (let i = 0; i < out.length; i++) sum = (sum + out[i]) & 0xffff;
  view.setUint16(0x7fdc, sum ^ 0xffff, true); view.setUint16(0x7fde, sum, true);
  return out;
`);
const b = fs.readFileSync(bundlePath);
const jsOut = run(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength), new Uint8Array(fs.readFileSync(romPath)));
const pyOut = new Uint8Array(fs.readFileSync(pyOutPath));
if (jsOut.length !== pyOut.length) throw new Error("Length mismatch");
for (let i = 0; i < pyOut.length; i++) if (jsOut[i] !== pyOut[i]) throw new Error("Byte diff at " + i);
console.log("PASS: Browser JS (web/index.html) <-> Python SMW2 patcher byte-for-byte parity (0 diffs)!");
JS
  fi
  PASSED=$((PASSED + 1))
else
  echo "SKIP: Local gitignored $ROM_PATH or Mesen 2 not found."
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
