#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -z "${PYTHON:-}" ]]; then
  if [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/python" ]]; then
    PYTHON="$VIRTUAL_ENV/bin/python"
  elif [[ -x "$REPO_ROOT/venv/bin/python" ]]; then
    PYTHON="$REPO_ROOT/venv/bin/python"
  elif [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
    PYTHON="$REPO_ROOT/.venv/bin/python"
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON="python3"
  else
    PYTHON="python"
  fi
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/smw_neural_verify.XXXXXXXX")"
trap 'rm -rf "$WORK"' EXIT INT TERM

STRICT=0
for arg in "$@"; do
  if [[ "$arg" == "--strict" ]]; then
    STRICT=1
  else
    echo "Usage: bash scripts/verify_from_scratch.sh [--strict]" >&2
    exit 1
  fi
done

PASSED=0
SKIPPED=0

echo "=== [1/6] Clean-Room Repository & License Audit ==="
"$PYTHON" scripts/check_clean_room.py
PASSED=$((PASSED + 1))

echo "=== [2/6] Shipped-Weights Threshold Eval + From-Scratch 658-Byte Retrain ==="
"$PYTHON" src/train_smw_neural.py --eval-only weights/smw_neural_658b.npz --assert-thresholds
"$PYTHON" src/train_smw_neural.py --out "$WORK/retrained.npz" --epochs 180 --assert-thresholds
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

echo "=== [5/6] Mode 2: Clean-Room Bundle, Browser JS 192-Col Parity & 60-FPS Streaming + Battle Mech Mesen 2 Test ==="
"$PYTHON" src/patch_smw.py --emit-patch-bundle "$WORK/smw_patch_payload.bin"
cmp -s "$WORK/smw_patch_payload.bin" "web/smw_patch_payload.bin"
echo "PASS: Clean-room web/smw_patch_payload.bin matches builder bit-for-bit!"
"$PYTHON" src/smw_auto_ace_play.py --emit-lua "$WORK/smw_auto_ace_mesen.lua"
cmp -s "$WORK/smw_auto_ace_mesen.lua" "web/smw_auto_ace_mesen.lua"
echo "PASS: Clean-room web/smw_auto_ace_mesen.lua matches builder bit-for-bit!"
STAGE5_OK=1
# ROM-independent 32-seed Big-Mario BFS + Browser JS <-> Python 192-col neural rollout parity (runs even without a ROM!)
if command -v node >/dev/null 2>&1; then
  "$PYTHON" -c '
import json, numpy as np
from src.train_smw_neural import rollout_stage_exact, check_stage_playable, check_pipe_integrity
d = np.load("weights/smw_neural_658b.npz")
w1, b1, w2, b2 = d["w1"].astype(np.int32), d["b1"].astype(np.int32), d["w2"].astype(np.int32), d["b2"].astype(np.int32)
bfs_ok = pipe_ok = 0
for i in range(32):
    s = (0x1990 + i * 0x1337) & 0xFFFF or 1
    _, rep, _, _ = rollout_stage_exact(s, w1, b1, w2, b2)
    bfs_ok += int(check_stage_playable(rep, big_mario=True))
    pipe_ok += int(check_pipe_integrity(rep))
if bfs_ok != 32 or pipe_ok != 32:
    raise SystemExit(f"FAIL: 65C816 streaming guardrail 32-seed Big-Mario BFS={bfs_ok}/32, Pipe={pipe_ok}/32!")
out = {}
for s in (0x1939, 0x12AB, 0x4D57):
    _, rep, _, _ = rollout_stage_exact(s, w1, b1, w2, b2)
    out[f"N_{s}"] = rep.tolist()
print(json.dumps(out))
' > "$WORK/py_stages_3seeds.json"
  node - "web/smw_patch_payload.bin" "$WORK/py_stages_3seeds.json" <<'JS'
const fs = require("fs");
const path = require("path");
const { parseBundle, runExactPerTileNeuralStage } = require(path.resolve("web/smw_neural_core.js"));
const [bundlePath, stagesJsonPath] = process.argv.slice(2);
const b = fs.readFileSync(bundlePath);
const bundle = parseBundle(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
const pyStages = JSON.parse(fs.readFileSync(stagesJsonPath, "utf8"));
let totalCells = 0;
for (const s of [0x1939, 0x12AB, 0x4D57]) {
  const k = "N_" + s;
  const jsGrid = runExactPerTileNeuralStage(s, bundle.weights).map((r) => Array.from(r));
  if (JSON.stringify(jsGrid) !== JSON.stringify(pyStages[k])) throw new Error("JS 192-col stage != Python for " + k);
  totalCells += pyStages[k].length * pyStages[k][0].length;
}
console.log(`PASS: ROM-independent Browser JS <-> Python ${totalCells}-cell 3-seed streaming 192-col neural parity + 32/32 Big-Mario BFS!`);
JS
else
  echo "SKIP: node not found — skipped browser JS <-> Python neural parity check."
  STAGE5_OK=0
fi
if [[ -f "$ROM_PATH" ]]; then
  "$PYTHON" src/patch_smw.py --base-rom "$ROM_PATH" --self-test-regions
  "$PYTHON" src/patch_smw.py --base-rom "$ROM_PATH" --out "$WORK/smw_patched.sfc"
  "$PYTHON" - "$ROM_PATH" "$WORK/pal1m_in.smc" "$WORK/pal1m_py.sfc" <<'PY'
import sys
from pathlib import Path
from src.patch_smw import patch_smw_rom, update_snes_lorom_checksum

raw = bytearray(Path(sys.argv[1]).read_bytes())
if len(raw) == 524800:
    raw = raw[512:]
raw[0x7FD9] = 0x02  # PAL
raw[0x7FDB] = 0x01  # Rev 1
b7_init_sig = bytes(raw[0x3F7D2 : 0x3F7D2 + 9])
for b in range(0x06, 0x10):
    raw[b * 0x8000 : (b + 1) * 0x8000] = b"\xAA" * 0x8000
raw[0x3F7D2 : 0x3F7D2 + 9] = b7_init_sig
raw[0x7800:0x7FB0] = b"\x00" * (0x7FB0 - 0x7800)
raw[0x7A0A : 0x7A0A + 22] = b"\xFF" * 22
update_snes_lorom_checksum(raw)
smc_in = (b"\x00" * 512) + bytes(raw)
Path(sys.argv[2]).write_bytes(smc_in)
Path(sys.argv[3]).write_bytes(patch_smw_rom(smc_in))
PY
  if command -v node >/dev/null 2>&1; then
    node - "$ROM_PATH" "$WORK/smw_patched.sfc" "$WORK/pal1m_in.smc" "$WORK/pal1m_py.sfc" "web/smw_patch_payload.bin" <<'JS'
const fs = require("fs");
const path = require("path");
const { parseBundle, patchSmwBytes } = require(path.resolve("web/smw_neural_core.js"));
const [romPath, pyOutPath, palInPath, palPyPath, bundlePath] = process.argv.slice(2);
const b = fs.readFileSync(bundlePath);
const bundle = parseBundle(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
for (const [label, inP, pyP] of [["512 KiB USA", romPath, pyOutPath], ["1 MiB PAL SMC", palInPath, palPyPath]]) {
  const raw = new Uint8Array(fs.readFileSync(inP));
  const patched = patchSmwBytes(bundle, raw).out;
  let doubleRejected = false;
  try { patchSmwBytes(bundle, patched); } catch (e) { doubleRejected = true; }
  const pyOut = new Uint8Array(fs.readFileSync(pyP));
  if (!doubleRejected) throw new Error(`JS double-patch guard failed for ${label}!`);
  if (patched.length !== pyOut.length) throw new Error(`Length mismatch for ${label}: ${patched.length} vs ${pyOut.length}`);
  for (let i = 0; i < pyOut.length; i++) if (patched[i] !== pyOut[i]) throw new Error(`Byte diff for ${label} at ${i}`);
}
console.log("PASS: Browser JS patchSmwBytes + double-patch guard <-> Python 0-diff parity (512 KiB USA & 1 MiB PAL SMC)!");
JS
  fi
  if [[ -x "$MESEN_BIN" ]]; then
    EXTRA_PATCHED_ROMS=()
    for extra_rom in "roms/Super Mario World (Japan).sfc" "roms/Super Mario World (Europe).sfc" "roms/Super Mario World (Europe) (Rev 1).sfc"; do
      if [[ -f "$extra_rom" ]]; then
        stem="$(basename "$extra_rom" .sfc)"
        "$PYTHON" src/patch_smw.py --base-rom "$extra_rom" --out "$WORK/${stem}.patched.sfc"
        EXTRA_PATCHED_ROMS+=("$WORK/${stem}.patched.sfc")
      fi
    done
    "$PYTHON" - "$MESEN_BIN" "$WORK/smw_patched.sfc" "${EXTRA_PATCHED_ROMS[@]}" <<'PY'
import re, subprocess, sys, tempfile
from pathlib import Path

mesen_bin = sys.argv[1]
rom_paths = sys.argv[2:]
lua = """
local W = emu.memType.snesWorkRam
local f, ow_f = 0, 0
local gm12_start, gm14_start = 0, 0
local boot_frames = 0
local saw_cb_active, saw_cb_shot, saw_cb_explode = false, false, false
local saw_wrap, saw_respawn, saw_gameover, forced_cb_seed, triggered_resp, triggered_go = false, false, false, false, false, false
local resp_wait_f = 0
local max_gen_col = 0
local prev_13 = -1
local f_1t, lag_1t, f_2t, lag_2t = 0, 0, 0, 0

emu.addEventCallback(function()
  local gm = emu.read(0x0100, W)
  local tl = emu.read(0x13BF, W)
  if gm == 0x0E and ow_f == 0 then ow_f = f end
  if gm == 0x14 and tl ~= 0x2A then ow_f = 0 end
  local inp = {}
  if gm == 0x07 or gm == 0x08 or gm == 0x0A or gm == 0x1A or gm == 0x1B or gm == 0x1C then
    if (f % 16) < 4 then inp.start = true; inp.a = true end
  elseif gm == 0x14 and tl ~= 0x2A then
    if (f % 16) < 4 then inp.a = true; inp.b = true end
    if emu.read(0x13D4, W) ~= 0 and (f % 16) == 8 then inp.start = true end
  elseif gm == 0x0E and ow_f > 0 then
    local dt = f - ow_f
    if dt >= 20 and dt < 75 then inp.right = true
    elseif dt >= 95 and (dt % 16) < 4 then inp.a = true; inp.b = true end
  elseif gm == 0x12 and tl == 0x2A then
    if (f % 8) < 4 then inp.start = true end
  end
  emu.setInput(inp, 0)
end, emu.eventType.inputPolled)

emu.addEventCallback(function()
  f = f + 1
  local gm = emu.read(0x0100, W)
  local tl = emu.read(0x13BF, W)
  local mx = emu.read(0x0094, W) + emu.read(0x0095, W) * 256
  local gen_col = emu.read(0x1B058, W)
  local wrap_cnt = emu.read(0x1B05D, W)
  local boss_sp = emu.read(0x1B05B, W)
  local cb_state = emu.read(0x1B0B0, W)
  local cb_hp = emu.read(0x1B0B1, W)
  local cb_chr = emu.read(0x1B0BA, W)
  local lives = emu.read(0x0DBE, W)
  if gen_col > max_gen_col then max_gen_col = gen_col end

  if gm == 0x12 and tl == 0x2A and gm12_start == 0 then gm12_start = f end
  if gm == 0x14 and tl == 0x2A and gm14_start == 0 then
    gm14_start = f
    boot_frames = gm14_start - gm12_start
    print(string.format("MODE2_BOOT boot_frames=%d gen_col=%d lives=%d db0=$%02X dae=$%02X",
      boot_frames, gen_col, lives, emu.read(0x0DB0, W), emu.read(0x0DAE, W)))
  end

  if gm == 0x14 and tl == 0x2A and gm14_start > 0 then
    local c13 = emu.read(0x0013, W)
    if prev_13 >= 0 and emu.read(0x0071, W) == 0 then
      local mcol = math.floor(mx / 16)
      if (gen_col - mcol) < 24 then
        f_2t = f_2t + 1
        if c13 == prev_13 then lag_2t = lag_2t + 1 end
      else
        f_1t = f_1t + 1
        if c13 == prev_13 then lag_1t = lag_1t + 1 end
      end
    end
    prev_13 = c13
    if not saw_cb_active and mx < 2864 then
      local nx = mx + 2
      if (f % 3) == 0 then nx = nx + 1 end
      emu.write(0x0094, nx & 0xFF, W); emu.write(0x0095, (nx >> 8) & 0xFF, W)
      emu.write(0x0096, 0x10, W); emu.write(0x0097, 0x01, W)
      emu.write(0x007B, 0x00, W); emu.write(0x007D, 0x00, W); emu.write(0x1497, 0x20, W)
      if nx >= 2676 and nx < 2696 then
        emu.write(0x1B000, wrap_cnt, W)
        forced_cb_seed = true
      end
    end
    if cb_state == 1 and not saw_cb_active then
      saw_cb_active = true
      emu.write(0x0094, 0x30, W); emu.write(0x0095, 0x0B, W)
      emu.write(0x0096, 0x60, W); emu.write(0x0097, 0x01, W)
      print(string.format("MODE2_CB_SPAWN hp=%d cb_chr=%d gen_col=%d", cb_hp, cb_chr, gen_col))
    end
    if saw_cb_active and cb_state == 1 and emu.read(0x1B0BC, W) ~= 0 and not saw_cb_shot then
      saw_cb_shot = true
      print(string.format("MODE2_CB_LIVE body_t=$%02X shot_t=$%02X hp_t=$%02X", emu.read(0x0382, W), emu.read(0x0392, W), emu.read(0x03A2, W)))
    end
    if saw_cb_shot and cb_state == 1 then
      emu.write(0x1497, 0x20, W)
      if emu.read(0x1B0B8, W) == 0 then
        local cbx_lo = emu.read(0x1B0B2, W)
        local cbx_hi = emu.read(0x1B0B3, W)
        local cby_lo = emu.read(0x1B0B4, W)
        emu.write(0x0094, cbx_lo, W); emu.write(0x0095, cbx_hi, W)
        emu.write(0x0096, (cby_lo - 16) & 0xFF, W); emu.write(0x0097, 0x01, W)
        emu.write(0x007D, 0x20, W)
      end
    end
    if cb_state == 2 then
      emu.write(0x0096, 0x10, W); emu.write(0x0097, 0x01, W)
      emu.write(0x007B, 0x00, W); emu.write(0x007D, 0x00, W); emu.write(0x1497, 0x20, W)
      if not saw_cb_explode and emu.read(0x1B0B7, W) >= 12 then
        saw_cb_explode = true
        print(string.format("MODE2_CB_EXPLODE hp=%d orb_t=$%02X", cb_hp, emu.read(0x0382, W)))
      end
    end
    if saw_cb_explode and cb_state == 0 and not saw_wrap then
      local nx = (mx < 3200) and (mx + 3) or mx
      emu.write(0x0094, nx & 0xFF, W); emu.write(0x0095, (nx >> 8) & 0xFF, W)
      emu.write(0x0096, 0x10, W); emu.write(0x0097, 0x01, W)
      emu.write(0x007B, 0x00, W); emu.write(0x007D, 0x00, W); emu.write(0x1497, 0x20, W)
    end
    if wrap_cnt >= 1 and not saw_wrap then
      saw_wrap = true
      print(string.format("MODE2_MVN_WRAP wrap_cnt=%d mx=%d gen_col=%d boss_sp=%d", wrap_cnt, mx, gen_col, boss_sp))
    end
    if saw_wrap and not triggered_resp then
      -- Test authentic non-zero-life gm0b_respawn (lives=4 -> 3, preserves ST_WRAP_CNT=1!)
      triggered_resp = true
      resp_wait_f = f
      emu.write(0x0019, 0x00, W); emu.write(0x1497, 0x00, W)
      emu.write(0x0071, 0x09, W); emu.write(0x1496, 0x30, W)
    elseif triggered_resp and not saw_respawn and (f - resp_wait_f) > 80 and emu.read(0x0071, W) == 0 and lives == 3 then
      saw_respawn = true
      print(string.format("MODE2_RESPAWN lives=%d wrap_cnt=%d gen_col=%d", lives, wrap_cnt, gen_col))
    elseif saw_respawn and not triggered_go then
      triggered_go = true
      emu.write(0x0DBE, 0x00, W); emu.write(0x0019, 0x00, W)
      emu.write(0x1497, 0x00, W); emu.write(0x0071, 0x09, W); emu.write(0x1496, 0x30, W)
    end
  end

  if triggered_go and (gm == 0x16 or gm == 0x17) and not saw_gameover then
    saw_gameover = true
    print(string.format("MODE2_GAMEOVER gm=$%02X lives=$%02X max_gen_col=%d f_1t=%d lag_1t=%d f_2t=%d lag_2t=%d", gm, lives, max_gen_col, f_1t, lag_1t, f_2t, lag_2t))
    emu.stop(0)
  end
  if f >= 4200 then
    print(string.format("MODE2_TIMEOUT f=%d gm=$%02X gen_col=%d wrap=%d cb=%d", f, gm, gen_col, wrap_cnt, cb_state))
    emu.stop(1)
  end
end, emu.eventType.endFrame)
"""
with tempfile.TemporaryDirectory(prefix="smw_stage5_") as td:
    tf = Path(td) / "verify_mode2.lua"
    tf.write_text(lua, encoding="utf-8")
    for rom_path in rom_paths:
        print(f"  [Mesen 2 Mode 2] {Path(rom_path).name}")
        r = subprocess.run([mesen_bin, "--testRunner", "--timeout=120", str(tf), rom_path], capture_output=True, text=True, timeout=150)
        if r.returncode != 0:
            print(r.stdout)
            raise RuntimeError(f"Mesen exited {r.returncode} on {rom_path}")
        seen = {}
        for ln in r.stdout.splitlines():
            for tag in ("MODE2_BOOT", "MODE2_CB_SPAWN", "MODE2_CB_LIVE", "MODE2_CB_EXPLODE", "MODE2_MVN_WRAP", "MODE2_RESPAWN", "MODE2_GAMEOVER"):
                if ln.startswith(tag + " "):
                    seen[tag] = ln
                    print("    PASS: " + ln)
        required = ("MODE2_BOOT", "MODE2_CB_SPAWN", "MODE2_CB_LIVE", "MODE2_CB_EXPLODE", "MODE2_MVN_WRAP", "MODE2_RESPAWN", "MODE2_GAMEOVER")
        missing = [k for k in required if k not in seen]
        if missing:
            raise RuntimeError(f"Mode 2 streaming verification missing checks on {rom_path}: {missing}")
        if "db0=$00" not in seen["MODE2_BOOT"] or "dae=$0F" not in seen["MODE2_BOOT"] or "lives=4" not in seen["MODE2_BOOT"] or "gen_col=48" not in seen["MODE2_BOOT"]:
            raise RuntimeError("Bad MODE2_BOOT state: " + seen["MODE2_BOOT"])
        if "hp=6" not in seen["MODE2_CB_SPAWN"] or "cb_chr=1" not in seen["MODE2_CB_SPAWN"]:
            raise RuntimeError("Bad MODE2_CB_SPAWN state: " + seen["MODE2_CB_SPAWN"])
        if "body_t=$E0" not in seen["MODE2_CB_LIVE"] or "shot_t=$FE" not in seen["MODE2_CB_LIVE"] or "hp_t=$FF" not in seen["MODE2_CB_LIVE"]:
            raise RuntimeError("Bad Battle Mech OAM: " + seen["MODE2_CB_LIVE"])
        if "hp=0" not in seen["MODE2_CB_EXPLODE"] or "orb_t=$FF" not in seen["MODE2_CB_EXPLODE"]:
            raise RuntimeError("Bad Battle Mech explosion OAM: " + seen["MODE2_CB_EXPLODE"])
        if "wrap_cnt=1" not in seen["MODE2_MVN_WRAP"] or "boss_sp=0" not in seen["MODE2_MVN_WRAP"] or ("mx=128" not in seen["MODE2_MVN_WRAP"] and "mx=130" not in seen["MODE2_MVN_WRAP"]) or "gen_col=32" not in seen["MODE2_MVN_WRAP"]:
            raise RuntimeError("Bad MODE2_MVN_WRAP state: " + seen["MODE2_MVN_WRAP"])
        if "lives=3" not in seen["MODE2_RESPAWN"] or "wrap_cnt=1" not in seen["MODE2_RESPAWN"] or "gen_col=48" not in seen["MODE2_RESPAWN"]:
            raise RuntimeError("Bad MODE2_RESPAWN state: " + seen["MODE2_RESPAWN"])
        if "gm=$16" not in seen["MODE2_GAMEOVER"] or "lives=$FF" not in seen["MODE2_GAMEOVER"]:
            raise RuntimeError("Bad MODE2_GAMEOVER state: " + seen["MODE2_GAMEOVER"])
        m_lag = re.search(r"f_1t=(\d+)\s+lag_1t=(\d+)\s+f_2t=(\d+)\s+lag_2t=(\d+)", seen["MODE2_GAMEOVER"])
        if not m_lag or int(m_lag.group(1)) < 200 or int(m_lag.group(2)) > max(10, int(0.05 * int(m_lag.group(1)))):
            raise RuntimeError("Excessive 1-tile/frame SNES lag during live streaming: " + seen["MODE2_GAMEOVER"])
    print(f"PASS: Mode 2 Streaming + 32x32 Armored Battle Mech + MVN Wrap + Respawn + Real Game Over verified in Mesen 2 across {len(rom_paths)} ROM(s)!")
PY
    if [[ "$STAGE5_OK" -eq 1 ]]; then
      PASSED=$((PASSED + 1))
    else
      SKIPPED=$((SKIPPED + 1))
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
R16M_BYTES=$(wc -c < "$WORK/smw_ace_1.r16m" | tr -d ' ')
if [[ "$R16M_BYTES" -lt 65536 || $((R16M_BYTES % 16)) -ne 0 ]]; then
  echo "FAIL: Invalid .r16m movie size ($R16M_BYTES B)" >&2
  exit 1
fi
echo "PASS: Deterministic pure-controller .r16m SMW ACE movie build verified bit-for-bit ($R16M_BYTES B)!"
PASSED=$((PASSED + 1))

echo ""
echo "VERIFICATION COMPLETE: ${PASSED} passed, ${SKIPPED} skipped (6 stages total)."
if [[ "$STRICT" -eq 1 && "$SKIPPED" -gt 0 ]]; then
  echo "FAIL: --strict requested, but ${SKIPPED} stage(s) were skipped (provide roms/Super Mario World (USA).sfc, node, and MESEN_BIN)." >&2
  exit 1
fi
