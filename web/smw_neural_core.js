// Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
// SPDX-License-Identifier: MIT
// Shared clean-room SMW2 bundle parser, multi-region LoROM patcher, and bit-exact 192-column 65C816 neural rollout.
(function (root) {
  "use strict";

  function runExactPerTileNeuralStage(seedU16, weights) {
    const { w1, b1, w2, b2 } = weights;
    let lfsr = (seedU16 & 0xffff) || 0x1990;
    let zMicro = 0;
    let zMacro = (lfsr >> 8) & 3;
    const cols = 192;
    const grid = Array.from({ length: 10 }, () => new Uint8Array(cols));
    const x = new Uint8Array(16);
    const h = new Uint8Array(24);

    for (let col = 0; col < cols; col++) {
      const lsb = lfsr & 1;
      lfsr = (lfsr >> 1) ^ (lsb ? 0xb400 : 0);
      if (col === 0 || (lfsr & 4) === 0) zMicro = lfsr & 3;
      if ((lfsr & 0x18) === 0) zMacro = (zMacro + 1 + ((lfsr >> 5) & 1)) & 3;
      const lfFloor = col > 0 ? grid[9][col - 1] : 1;

      for (let r = 9; r >= 0; r--) {
        const bl = r < 9 ? grid[r + 1][col] : 1;
        const lf = col > 0 ? grid[r][col - 1] : (r === 9 ? 1 : 0);
        const lb = (col > 0 && r < 9) ? grid[r + 1][col - 1] : 1;
        x[0] = r & 1; x[1] = (r >> 1) & 1; x[2] = (r >> 2) & 1; x[3] = (r >> 3) & 1;
        x[4] = r === 9 ? 1 : 0;
        x[5] = bl === 7 ? 1 : 0; x[6] = bl === 8 ? 1 : 0;
        x[7] = lf === 7 ? 1 : 0; x[8] = (lf >= 1 && lf <= 5) ? 1 : 0;
        x[9] = (lb === 1 || lb === 5) ? 1 : 0;
        x[10] = (bl >= 1 && bl <= 5) ? 1 : 0;
        x[11] = lfFloor === 0 ? 1 : 0;
        x[12] = zMicro & 1; x[13] = (zMicro >> 1) & 1;
        x[14] = zMacro & 1; x[15] = (zMacro >> 1) & 1;

        for (let j = 0; j < 24; j++) {
          let acc = b1[j];
          for (let i = 0; i < 16; i++) if (x[i]) acc += w1[i * 24 + j];
          h[j] = acc <= 0 ? 0 : Math.min(15, acc >> 3);
        }
        let bestC = 0, bestS = -32768;
        for (let c = 0; c < 10; c++) {
          let acc = b2[c];
          const rowOff = c * 24;
          for (let j = 0; j < 24; j++) if (h[j]) acc += w2[rowOff + j] * h[j];
          if (acc > bestS) { bestS = acc; bestC = c; }
        }
        grid[r][col] = bestC;
      }
    }

    // Exact production 192-column Pass-2 guardrail (bit-identical to train_smw_neural.py / 65C816)
    const isSolid = (t) => t >= 1 && t <= 5;
    for (const col of [0, 1, cols - 2, cols - 1]) {
      for (let r = 0; r < 9; r++) grid[r][col] = 0;
    }
    const pwrCols = [179];
    const spwCols = [184];
    for (const col of [...pwrCols, ...spwCols]) {
      for (const nc of [col - 1, col + 1]) {
        for (let r = 0; r < 9; r++) if (grid[r][nc] === 7) grid[r][nc] = 0;
      }
      for (const r of [4, 6, 7]) grid[r][col] = 0;
      if (pwrCols.includes(col)) {
        grid[5][col] = 4;
        grid[8][col] = 0;
      } else {
        grid[8][col] = 9;
      }
    }
    for (let col = 0; col < cols; col++) {
      const prevHasPipe = col > 0 && grid[8][col - 1] === 7;
      for (let r = 0; r < 9; r++) {
        const t = grid[r][col];
        if (t === 7) {
          if (prevHasPipe || col >= cols - 3) {
            grid[r][col] = 0;
          } else {
            grid[r][col + 1] = 8;
            if (r > 0 && grid[r - 1][col] !== 7) {
              for (const dc of [-1, 0, 1]) {
                const tc = col + dc;
                if (tc >= 0 && tc < cols) {
                  for (const hr of [r - 1, r - 2]) {
                    if (hr >= 0) {
                      const ht = grid[hr][tc];
                      if (ht !== 0 && ht !== 6 && ht !== 7 && ht !== 8) grid[hr][tc] = 0;
                    }
                  }
                }
              }
            }
            if (r + 1 < 9) {
              grid[r + 1][col] = 7;
              grid[r + 1][col + 1] = 8;
            }
          }
        } else if (t === 8 && (col === 0 || grid[r][col - 1] !== 7)) {
          grid[r][col] = 0;
        }
      }
    }
    for (let col = 2; col < cols - 2; col++) {
      const r8s = isSolid(grid[8][col]) || grid[8][col] === 7 || grid[8][col] === 8;
      const r7s = isSolid(grid[7][col]) || grid[7][col] === 7 || grid[7][col] === 8;
      if (r8s && r7s) {
        if (isSolid(grid[4][col])) grid[4][col] = 0;
        if (isSolid(grid[5][col])) grid[5][col] = 0;
      }
      if (isSolid(grid[4][col]) && isSolid(grid[5][col])) grid[4][col] = 0;
    }
    for (let col = 2; col < cols - 2; col++) {
      const hasPipe = grid[8][col] === 7 || grid[8][col] === 8;
      for (let r = 0; r < 9; r++) {
        if (grid[r][col] === 1) {
          if (hasPipe || r <= 5) grid[r][col] = 0;
          else grid[r + 1][col] = 1;
        }
      }
    }
    for (let col = 2; col < cols - 2; col++) {
      for (let r = 6; r < 9; r++) {
        if (grid[r][col] === 1 && grid[r][col - 1] !== 1 && grid[r][col + 1] !== 1) {
          grid[r][col] = 5;
        }
      }
    }
    const isSol = (v) => v >= 1 && v <= 8 && v !== 6;
    let pitRun = 0;
    for (let col = 0; col < cols; col++) {
      const mustSolid =
        col < 2 || col >= 178 ||
        grid[8][col] === 7 || grid[8][col] === 8 ||
        (col > 0 && isSol(grid[8][col - 1])) ||
        (col + 1 < cols && isSol(grid[8][col + 1])) ||
        pitRun >= 2;
      if (grid[9][col] !== 1) {
        if (mustSolid) {
          grid[9][col] = 1;
          pitRun = 0;
        } else {
          grid[9][col] = 0;
          if (isSol(grid[6][col])) grid[6][col] = 0;
          if (isSol(grid[7][col])) grid[7][col] = 0;
          pitRun++;
        }
      } else {
        pitRun = 0;
      }
    }
    return grid;
  }

  function parseBundle(buf) {
    if (buf.byteLength < 28) throw new Error("Truncated SMW3 patch bundle header.");
    const view = new DataView(buf);
    const bytes = new Uint8Array(buf);
    const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
    if (magic !== "SMW3") throw new Error(`Invalid patch bundle magic: ${magic}`);
    const romSize = view.getUint32(4, true);
    const baseOrigin24 = view.getUint32(8, true);
    const gm0bRelOff = view.getUint16(12, true);
    const gm14RelOff = view.getUint16(14, true);
    const dataSplitOff = view.getUint16(16, true);
    const nReloc16 = view.getUint16(18, true);
    const nReloc24 = view.getUint16(20, true);
    const totalLen = view.getUint32(24, true);
    const expectedLen = 28 + (nReloc16 + nReloc24) * 2 + totalLen;
    const baseLo = baseOrigin24 & 0xffff;
    if (
      buf.byteLength !== expectedLen ||
      romSize !== 524288 ||
      baseLo < 0x8000 ||
      baseLo + totalLen > 0x10000 ||
      gm0bRelOff >= dataSplitOff ||
      gm14RelOff >= dataSplitOff ||
      dataSplitOff + 658 > totalLen
    ) {
      throw new Error("Corrupt or invalid SMW3 patch bundle payload.");
    }
    let pos = 28;
    const relocs16 = [];
    for (let i = 0; i < nReloc16; i++, pos += 2) {
      const off = view.getUint16(pos, true);
      if (off + 2 > dataSplitOff) throw new Error("Out-of-bounds 16-bit relocation offset.");
      relocs16.push(off);
    }
    const relocs24 = [];
    for (let i = 0; i < nReloc24; i++, pos += 2) {
      const off = view.getUint16(pos, true);
      if (off + 3 > dataSplitOff) throw new Error("Out-of-bounds 24-bit relocation offset.");
      relocs24.push(off);
    }
    const code = bytes.slice(pos, pos + totalLen);
    const i8 = new Int8Array(code.buffer, code.byteOffset + dataSplitOff, 658);
    const weights = {
      w1: i8.subarray(0, 384),
      b1: i8.subarray(384, 408),
      w2: i8.subarray(408, 648),
      b2: i8.subarray(648, 658),
    };
    return {
      romSize, baseOrigin24, gm0bRelOff, gm14RelOff, dataSplitOff,
      w1RelOff: dataSplitOff, relocs16, relocs24, code, weights,
    };
  }

  function findFfCave(bytes, start, end, minLen) {
    let i = start;
    while (i < end) {
      if (bytes[i] === 0xff) {
        let j = i;
        while (j < end && bytes[j] === 0xff) j++;
        if (j - i >= minLen) return i;
        i = j;
      } else {
        i++;
      }
    }
    return -1;
  }

  function discoverSmwLayout(raw, codeLen, dataLen) {
    if (!raw || raw.length !== 524288) {
      throw new Error(`Expected 524,288 B headerless SMW LoROM, got ${raw ? raw.length : 0} B.`);
    }
    const title = String.fromCharCode(...raw.slice(0x7fc0, 0x7fd5));
    if (title !== "SUPER MARIOWORLD     ") {
      throw new Error(`Not a stock Super Mario World LoROM header (got "${title.trim()}").`);
    }
    const rv = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
    const comp = rv.getUint16(0x7fdc, true);
    const csum = rv.getUint16(0x7fde, true);
    if ((comp ^ csum) !== 0xffff) {
      throw new Error("Invalid SNES LoROM checksum header.");
    }
    let calcSum = 0;
    for (let i = 0; i < raw.length; i++) calcSum = (calcSum + raw[i]) & 0xffff;
    calcSum = (calcSum - raw[0x7fdc] - raw[0x7fdd] - raw[0x7fde] - raw[0x7fdf] + 0x1fe) & 0xffff;
    if (calcSum !== csum) {
      throw new Error(`Corrupt or already-modified input ROM: header checksum 0x${csum.toString(16).toUpperCase().padStart(4, "0")} != computed 0x${calcSum.toString(16).toUpperCase().padStart(4, "0")}.`);
    }
    const regions = { 0: "Japan (NTSC-J)", 1: "USA (NTSC-U)", 2: "Europe (PAL)" };
    const regionName = regions[raw[0x7fd9]] || `Region 0x${raw[0x7fd9].toString(16)}`;
    const revision = raw[0x7fdb];

    const matches = [];
    for (let i = 0; i + 7 <= 0x7fb0; i++) {
      if (raw[i] === 0xad && raw[i + 1] === 0x00 && raw[i + 2] === 0x01 && raw[i + 3] === 0x22 && raw[i + 6] === 0x00) {
        matches.push(i);
      }
    }
    if (matches.length !== 1) {
      throw new Error(`Expected 1 GameMode dispatcher signature in Bank $00, found ${matches.length}.`);
    }
    const gmTableOff = matches[0] + 7;
    const gm0bPtrOff = gmTableOff + 0x0b * 2;
    const gm12PtrOff = gmTableOff + 0x12 * 2;
    const gm14PtrOff = gmTableOff + 0x14 * 2;
    if (gm14PtrOff + 2 > 0x7fb0) {
      throw new Error("GameMode table offset overlaps SNES internal header.");
    }
    const gm0bOrig = rv.getUint16(gm0bPtrOff, true);
    const gm12Orig = rv.getUint16(gm12PtrOff, true);
    const gm14Orig = rv.getUint16(gm14PtrOff, true);
    if (gm0bOrig < 0x8000 || gm12Orig < 0x8000 || gm14Orig < 0x8000) {
      throw new Error(`Invalid GameMode pointers: GM$0B=$${gm0bOrig.toString(16)}, GM$12=$${gm12Orig.toString(16)}, GM$14=$${gm14Orig.toString(16)}.`);
    }
    const gm12TargetOff = gm12Orig - 0x8000;
    if (gm12TargetOff + 7 <= 0x8000 && raw[gm12TargetOff] === 0x22 && raw[gm12TargetOff + 4] === 0x4c) {
      const b12 = raw[gm12TargetOff + 3] & 0x7f;
      if (b12 >= 0x06 && b12 <= 0x0f) {
        throw new Error("Input ROM is already patched (GM$12 points to a Bank $06-$0F trampoline). Supply an unmodified stock ROM.");
      }
    }
    const gm14TargetOff = gm14Orig - 0x8000;
    if (gm14TargetOff + 8 <= 0x8000 && raw[gm14TargetOff] === 0x20 && raw[gm14TargetOff + 3] === 0x22) {
      const b14 = raw[gm14TargetOff + 6] & 0x7f;
      if (b14 >= 0x06 && b14 <= 0x0f) {
        throw new Error("Input ROM is already patched (GM$14 points to a Bank $06-$0F trampoline). Supply an unmodified stock ROM.");
      }
    }

    let trampOff = 0xf9f5 - 0x8000;
    let prefOk = true;
    for (let k = 0; k < 24; k++) if (raw[trampOff + k] !== 0xff) { prefOk = false; break; }
    if (!prefOk) {
      trampOff = findFfCave(raw, 0x0000, 0x7fb0, 24);
      if (trampOff < 0) throw new Error("No >= 24 B unused $FF cave found in Bank $00.");
    }

    let codeBank = -1, codeFileOff = -1;
    for (let bank = 0x0f; bank >= 0x06; bank--) {
      const bStart = bank * 0x8000;
      const found = findFfCave(raw, bStart, bStart + 0x8000, codeLen);
      if (found >= 0) { codeBank = bank; codeFileOff = found; break; }
    }
    if (codeBank < 0) throw new Error(`No >= ${codeLen} B unused $FF cave found for code in Banks $0F..$06.`);
    let dataBank = -1, dataFileOff = -1;
    for (let bank = 0x0f; bank >= 0x06; bank--) {
      if (bank === codeBank) continue;
      const bStart = bank * 0x8000;
      const found = findFfCave(raw, bStart, bStart + 0x8000, dataLen);
      if (found >= 0) { dataBank = bank; dataFileOff = found; break; }
    }
    if (dataBank < 0) throw new Error(`No >= ${dataLen} B unused $FF cave found for data in Banks $0F..$06.`);
    const codeAddr16 = 0x8000 + (codeFileOff - codeBank * 0x8000);
    const dataAddr16 = 0x8000 + (dataFileOff - dataBank * 0x8000);
    return {
      regionName, revision, gm0bPtrOff, gm0bOrig, gm12PtrOff, gm12Orig, gm14PtrOff, gm14Orig,
      trampOff, trampAddr: 0x8000 + trampOff, codeBank, codeAddr16, codeFileOff,
      codeAddr24: (codeBank << 16) | codeAddr16,
      dataBank, dataAddr16, dataFileOff,
      dataAddr24: (dataBank << 16) | dataAddr16,
    };
  }

  function relocateCodeSplit(bundle, codeDst24, dataDst24) {
    const out = new Uint8Array(bundle.code);
    const dv = new DataView(out.buffer);
    const srcCodeLo = bundle.baseOrigin24 & 0xffff;
    const srcDataLo = (srcCodeLo + bundle.dataSplitOff) & 0xffff;
    const codeDelta16 = (codeDst24 & 0xffff) - srcCodeLo;
    const dataDelta16 = (dataDst24 & 0xffff) - srcDataLo;
    const codeBank = (codeDst24 >> 16) & 0xff;
    const dataBank = (dataDst24 >> 16) & 0xff;
    for (const off of bundle.relocs16) {
      dv.setUint16(off, (dv.getUint16(off, true) + codeDelta16) & 0xffff, true);
    }
    for (const off of bundle.relocs24) {
      const oldLo = dv.getUint16(off, true);
      if (oldLo >= srcDataLo) {
        dv.setUint16(off, (oldLo + dataDelta16) & 0xffff, true);
        out[off + 2] = dataBank;
      } else {
        dv.setUint16(off, (oldLo + codeDelta16) & 0xffff, true);
        out[off + 2] = codeBank;
      }
    }
    return {
      relocCode: out.subarray(0, bundle.dataSplitOff),
      relocData: out.subarray(bundle.dataSplitOff),
    };
  }

  function patchSmwBytes(bundle, inputBytes) {
    let raw = inputBytes;
    let strippedHeader = false;
    if (raw.length === bundle.romSize + 512) {
      raw = raw.slice(512);
      strippedHeader = true;
    }
    if (raw.length !== bundle.romSize) {
      throw new Error(`Expected 524,288 B (.sfc) or 524,800 B (.smc) SMW LoROM, got ${raw.length.toLocaleString()} B.`);
    }
    const codeLen = bundle.dataSplitOff;
    const dataLen = bundle.code.length - bundle.dataSplitOff;
    const layout = discoverSmwLayout(raw, codeLen, dataLen);
    const { relocCode, relocData } = relocateCodeSplit(bundle, layout.codeAddr24, layout.dataAddr24);
    const gm0bHook24 = (layout.codeBank << 16) | ((layout.codeAddr16 + bundle.gm0bRelOff) & 0xffff);
    const gm14Hook24 = (layout.codeBank << 16) | ((layout.codeAddr16 + bundle.gm14RelOff) & 0xffff);
    const tramp = new Uint8Array([
      0x22, layout.codeAddr24 & 0xff, (layout.codeAddr24 >> 8) & 0xff, (layout.codeAddr24 >> 16) & 0xff,
      0x4c, layout.gm12Orig & 0xff, (layout.gm12Orig >> 8) & 0xff,
      0x22, gm0bHook24 & 0xff, (gm0bHook24 >> 8) & 0xff, (gm0bHook24 >> 16) & 0xff,
      0xd0, 0x0a,
      0x4c, layout.gm0bOrig & 0xff, (layout.gm0bOrig >> 8) & 0xff,
      0x20, layout.gm14Orig & 0xff, (layout.gm14Orig >> 8) & 0xff,
      0x22, gm14Hook24 & 0xff, (gm14Hook24 >> 8) & 0xff, (gm14Hook24 >> 16) & 0xff,
      0x60,
    ]);

    const out = new Uint8Array(raw);
    const view = new DataView(out.buffer);
    out.set(relocCode, layout.codeFileOff);
    out.set(relocData, layout.dataFileOff);
    out.set(tramp, layout.trampOff);
    view.setUint16(layout.gm12PtrOff, layout.trampAddr, true);
    view.setUint16(layout.gm0bPtrOff, layout.trampAddr + 7, true);
    view.setUint16(layout.gm14PtrOff, layout.trampAddr + 16, true);
    out[0x7fdc] = 0xff; out[0x7fdd] = 0xff; out[0x7fde] = 0x00; out[0x7fdf] = 0x00;
    let sum = 0;
    for (let i = 0; i < out.length; i++) sum = (sum + out[i]) & 0xffff;
    const comp = sum ^ 0xffff;
    view.setUint16(0x7fdc, comp, true);
    view.setUint16(0x7fde, sum, true);
    return { out, layout, relocLen: relocCode.length + relocData.length, sum, comp, strippedHeader };
  }

  const api = {
    runExactPerTileNeuralStage,
    parseBundle,
    findFfCave,
    discoverSmwLayout,
    relocateCodeSplit,
    patchSmwBytes,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.SMWNeuralCore = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : window);
