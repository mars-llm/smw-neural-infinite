// Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
// SPDX-License-Identifier: MIT
// Shared clean-room SMW3 bundle parser, multi-region LoROM patcher, and bit-exact 192-column 65C816 neural rollout.
(function (root) {
  "use strict";

  function runExactPerTileNeuralStage(seedU16, weights) {
    const { w1, b1, w2, b2 } = weights;
    let lfsr = (seedU16 & 0xffff) || 0x1990;
    let zMicro = 0;
    let zMacro = (lfsr >> 8) & 3;
    const cols = 192;
    const grid = Array.from({ length: 10 }, () => new Uint8Array(cols + 2));
    const x = new Uint8Array(16);
    const h = new Uint8Array(24);
    let pitRun = 0;
    const isSolid = (t) => t !== 0 && t !== 6 && t !== 9;

    function commitColStreaming(c) {
      if (c < 2 || (c >= 174 && c < 192)) {
        for (let r = 0; r < 9; r++) grid[r][c] = 0;
        grid[9][c] = 1;
        if (c === 177) grid[5][c] = 4;
        pitRun = 0;
        return;
      }
      for (let r = 0; r < 9; r++) {
        const t = grid[r][c];
        if (t === 7) {
          if (r < 5 || c === 173 || c >= 253 || (c > 0 && grid[8][c - 1] === 7)) {
            grid[r][c] = 0;
          } else {
            grid[r][c + 1] = 8;
            if (grid[r - 1][c] !== 7) {
              grid[r - 1][c] = 0;
              grid[r - 2][c] = 0;
              grid[r - 1][c + 1] = 0;
              grid[r - 2][c + 1] = 0;
            }
            if (r < 8) {
              grid[r + 1][c] = 7;
              grid[r + 1][c + 1] = 8;
            }
          }
        } else if (t === 8) {
          if (c === 0 || grid[r][c - 1] !== 7) grid[r][c] = 0;
        } else if (t === 1) {
          if (r < 6 || grid[r + 1][c] === 7 || grid[r + 1][c] === 8) grid[r][c] = 0;
          else grid[r + 1][c] = 1;
        }
      }
      if (grid[9][c] === 1) {
        pitRun = 0;
      } else {
        const mustSolid =
          pitRun >= 2 ||
          grid[8][c] === 7 || grid[8][c] === 8 ||
          grid[8][c + 1] === 7 || grid[8][c + 1] === 8 ||
          (c > 0 && (grid[8][c - 1] === 7 || grid[8][c - 1] === 8));
        if (mustSolid) {
          grid[9][c] = 1;
          pitRun = 0;
        } else {
          grid[6][c] = 0; grid[7][c] = 0; grid[8][c] = 0; grid[9][c] = 0;
          pitRun++;
        }
      }
      if (isSolid(grid[7][c])) {
        grid[4][c] = 0;
        if (grid[5][c] !== 7 && grid[5][c] !== 8) grid[5][c] = 0;
      }
      if (isSolid(grid[6][c])) {
        grid[3][c] = 0;
        grid[4][c] = 0;
      }
    }

    for (let col = 0; col <= cols; col++) {
      const lsb = lfsr & 1;
      lfsr = (lfsr >> 1) ^ (lsb ? 0xb400 : 0);
      if (col === 0 || (lfsr & 4) === 0) zMicro = lfsr & 3;
      if ((lfsr & 0xD8) === 0) zMacro = (zMacro + 1 + ((lfsr >> 5) & 1)) & 3;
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
      if (col > 0) commitColStreaming(col - 1);
    }
    return grid.map((row) => row.subarray(0, cols));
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

  function findFfCave(bytes, start, end, minLen, guard = 16) {
    let i = start;
    const need = minLen + guard;
    while (i < end) {
      if (bytes[i] === 0xff) {
        let j = i;
        while (j < end && bytes[j] === 0xff) j++;
        if (j - i >= need) return j - minLen;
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
    if (gm12TargetOff + 4 <= 0x8000 && (raw[gm12TargetOff] === 0x22 || raw[gm12TargetOff] === 0x5c)) {
      const b12 = raw[gm12TargetOff + 3] & 0x7f;
      if (b12 >= 0x06 && b12 <= 0x1f) {
        throw new Error("Input ROM is already patched (GM$12 points to a Bank $06-$1F trampoline). Supply an unmodified stock ROM.");
      }
    }
    const gm14TargetOff = gm14Orig - 0x8000;
    if (gm14TargetOff + 8 <= 0x8000 && raw[gm14TargetOff] === 0x20 && raw[gm14TargetOff + 3] === 0x22) {
      const b14 = raw[gm14TargetOff + 6] & 0x7f;
      if (b14 >= 0x06 && b14 <= 0x1f) {
        throw new Error("Input ROM is already patched (GM$14 points to a Bank $06-$1F trampoline). Supply an unmodified stock ROM.");
      }
    }

    let codeBank = -1, codeFileOff = -1;
    for (let bank = 0x0f; bank >= 0x06; bank--) {
      const bStart = bank * 0x8000;
      const found = findFfCave(raw, bStart, bStart + 0x8000, codeLen);
      if (found >= 0) { codeBank = bank; codeFileOff = found; break; }
    }
    let dataBank = -1, dataFileOff = -1;
    if (codeBank >= 0) {
      for (let bank = 0x0f; bank >= 0x06; bank--) {
        if (bank === codeBank) continue;
        const bStart = bank * 0x8000;
        const found = findFfCave(raw, bStart, bStart + 0x8000, dataLen);
        if (found >= 0) { dataBank = bank; dataFileOff = found; break; }
      }
    }
    let expanded1mb = false;
    if (codeBank < 0 || dataBank < 0) {
      expanded1mb = true;
      codeBank = 0x10; codeFileOff = 0x10 * 0x8000;
      dataBank = 0x10; dataFileOff = 0x10 * 0x8000 + 0x1000;
    }

    const trampNeed = expanded1mb ? 16 : 24;
    let trampOff = 0xf9f5 - 0x8000;
    let prefOk = !expanded1mb && trampOff >= 4;
    if (prefOk) {
      for (let k = -4; k < 24; k++) if (raw[trampOff + k] !== 0xff) { prefOk = false; break; }
    }
    if (!prefOk) {
      trampOff = findFfCave(raw, 0x0000, 0x7fb0, trampNeed, 4);
      if (trampOff < 0) throw new Error(`No >= ${trampNeed} B unused $FF cave found in Bank $00.`);
    }
    const codeAddr16 = 0x8000 + (codeFileOff - codeBank * 0x8000);
    const dataAddr16 = 0x8000 + (dataFileOff - dataBank * 0x8000);
    // Dynamically discover stock KillMario in Bank $00 (LDA #$90; STA $7D; LDA #$09; STA $1DFB)
    let killMario24 = -1;
    const kmSig = [0xa9, 0x90, 0x85, 0x7d, 0xa9, 0x09, 0x8d, 0xfb, 0x1d];
    for (let i = 0; i + kmSig.length <= 0x8000; i++) {
      let ok = true;
      for (let k = 0; k < kmSig.length; k++) if (raw[i + k] !== kmSig[k]) { ok = false; break; }
      if (ok) { killMario24 = 0x008000 + i; break; }
    }
    if (killMario24 < 0) throw new Error("Could not locate stock KillMario routine signature in Bank $00; refusing to guess.");
    // Dynamically discover stock InitSpriteTables in Bank $07 (JSL $07:xxxx; JSL $07:yyyy; RTL)
    let initSpr24 = -1;
    for (let i = 0x38000; i + 9 <= 0x40000; i++) {
      if (raw[i] === 0x22 && raw[i + 3] === 0x07 && raw[i + 4] === 0x22 && raw[i + 7] === 0x07 && raw[i + 8] === 0x6b) {
        initSpr24 = 0x078000 + (i - 0x38000);
        break;
      }
    }
    if (initSpr24 < 0) throw new Error("Could not locate stock InitSpriteTables routine signature in Bank $07; refusing to guess.");
    return {
      regionName, revision, gm0bPtrOff, gm0bOrig, gm12PtrOff, gm12Orig, gm14PtrOff, gm14Orig,
      trampOff, trampAddr: 0x8000 + trampOff, codeBank, codeAddr16, codeFileOff,
      codeAddr24: (codeBank << 16) | codeAddr16,
      dataBank, dataAddr16, dataFileOff,
      dataAddr24: (dataBank << 16) | dataAddr16,
      killMario24, initSpr24, expanded1mb,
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
    // Dynamically retarget stock ROM JSL calls (KillMario & InitSpriteTables) for USA/JP/PAL parity
    for (const [src, dst] of [
      [[0x22, 0x06, 0xf6, 0x00], layout.killMario24],
      [[0x22, 0xd2, 0xf7, 0x07], layout.initSpr24],
    ]) {
      const src24 = src[1] | (src[2] << 8) | (src[3] << 16);
      if (dst !== src24) {
        for (let i = 0; i + 4 <= relocCode.length; i++) {
          if (relocCode[i] === src[0] && relocCode[i + 1] === src[1] && relocCode[i + 2] === src[2] && relocCode[i + 3] === src[3]) {
            relocCode[i + 1] = dst & 0xff;
            relocCode[i + 2] = (dst >> 8) & 0xff;
            relocCode[i + 3] = (dst >> 16) & 0xff;
          }
        }
      }
    }
    const gm0bHook24 = (layout.codeBank << 16) | ((layout.codeAddr16 + bundle.gm0bRelOff) & 0xffff);
    const gm14Hook24 = (layout.codeBank << 16) | ((layout.codeAddr16 + bundle.gm14RelOff) & 0xffff);
    let out;
    let view;
    if (layout.expanded1mb) {
      const rtsAddr16 = layout.trampAddr + 15;
      const tramp = new Uint8Array([
        0x5c, 0x00, 0x9f, 0x10,
        0x5c, 0x08, 0x9f, 0x10,
        0x20, layout.gm14Orig & 0xff, (layout.gm14Orig >> 8) & 0xff,
        0x22, gm14Hook24 & 0xff, (gm14Hook24 >> 8) & 0xff, (gm14Hook24 >> 16) & 0xff,
        0x60,
      ]);
      const b10Helper = new Uint8Array([
        0x22, layout.codeAddr24 & 0xff, (layout.codeAddr24 >> 8) & 0xff, (layout.codeAddr24 >> 16) & 0xff,
        0x5c, layout.gm12Orig & 0xff, (layout.gm12Orig >> 8) & 0xff, 0x00,
        0x22, gm0bHook24 & 0xff, (gm0bHook24 >> 8) & 0xff, (gm0bHook24 >> 16) & 0xff,
        0xd0, 0x04,
        0x5c, layout.gm0bOrig & 0xff, (layout.gm0bOrig >> 8) & 0xff, 0x00,
        0x5c, rtsAddr16 & 0xff, (rtsAddr16 >> 8) & 0xff, 0x00,
      ]);
      out = new Uint8Array(1048576);
      out.fill(0xff);
      out.set(raw, 0);
      out[0x7fd7] = 0x0a;
      view = new DataView(out.buffer);
      out.set(relocCode, layout.codeFileOff);
      out.set(relocData, layout.dataFileOff);
      out.set(b10Helper, 0x10 * 0x8000 + 0x1f00);
      out.set(tramp, layout.trampOff);
      view.setUint16(layout.gm12PtrOff, layout.trampAddr, true);
      view.setUint16(layout.gm0bPtrOff, layout.trampAddr + 4, true);
      view.setUint16(layout.gm14PtrOff, layout.trampAddr + 8, true);
    } else {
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
      out = new Uint8Array(raw);
      view = new DataView(out.buffer);
      out.set(relocCode, layout.codeFileOff);
      out.set(relocData, layout.dataFileOff);
      out.set(tramp, layout.trampOff);
      view.setUint16(layout.gm12PtrOff, layout.trampAddr, true);
      view.setUint16(layout.gm0bPtrOff, layout.trampAddr + 7, true);
      view.setUint16(layout.gm14PtrOff, layout.trampAddr + 16, true);
    }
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
