// Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
// SPDX-License-Identifier: MIT
// Interactive UI controller for Endless Neural SMW (clean-room client-side ROM patcher & preview).
(() => {
  "use strict";
  const { runExactPerTileNeuralStage, parseBundle, patchSmwBytes } = window.SMWNeuralCore;
  const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // --- 1. Crisp pixel-art showcase of our 100% original clean-room 65C816 sprites (0 antialiased fillText!) ---
  const spCanvas = document.getElementById("splash-canvas");
  const sctx = spCanvas.getContext("2d");
  let pulseTick = 0;

  const GIO_ART = [
    ".......33.......", "......1221......", "....11222211....", "...1222332221...",
    "..111111111111..", "...1333333331...", "..131133331131..", "..131333331331..",
    "...1333223331...", "...1311111131...", "..112213312211..", ".12222132122221.",
    ".13122133122131.", "..112221122211..", "...1111..1111...", "..12221..12221..",
  ];
  const MECH_ART = [
    "......................1111111...", ".........11111111111.12444321...",
    "........124444443321112565321...", ".......1243333333221122565321...",
    "......12332222222221122222221...", ".....123211111111122112344321...",
    ".....1231555775551221123332211..", ".....1231577777551221122222341..",
    ".....1232111111111222111122331..", "....11222234444332222222122321..",
    "...124443222222222234443222221..", "..1243332112344321123333222221..",
    ".11232222123166132122222223421..", "176111111123677632122266223321..",
    "165524443223677632122266222221..", "176523332223166132122222222221..",
    "16552222222233332212234432221...", "1761111111222222221223332221....",
    ".11222222112222221122222221.....", "....111111.123321..1111111......",
    ".........1122662211.............", "........124432234421............",
    ".......12433211233421...........", ".......123221..122321...........",
    "......123261....162321..........", "......123261....162321..........",
    ".....1243221....1223421.........", ".....1233221....1223321.........",
    "....12432221....12223421........", "...123322221....122223321.......",
    "..1222222221....1222222221......", "..1111111111....1111111111......",
  ];
  const ORB_ART = [
    "..1111..", ".156651.", "15677651", "16777761",
    "16777761", "15677651", ".156651.", "..1111..",
  ];
  const PX_FONT = {
    A:["01110","10001","11111","10001","10001"], B:["11110","10001","11110","10001","11110"],
    C:["01111","10000","10000","10000","01111"], D:["11110","10001","10001","10001","11110"],
    E:["11111","10000","11110","10000","11111"], F:["11111","10000","11110","10000","10000"],
    G:["01111","10000","10111","10001","01110"], H:["10001","10001","11111","10001","10001"],
    I:["111","010","010","010","111"],           L:["10000","10000","10000","10000","11111"],
    M:["10001","11011","10101","10001","10001"], N:["10001","11001","10101","10011","10001"],
    O:["01110","10001","10001","10001","01110"], P:["11110","10001","11110","10000","10000"],
    R:["11110","10001","11110","10010","10001"], S:["01111","10000","01110","00001","11110"],
    T:["11111","00100","00100","00100","00100"], U:["10001","10001","10001","10001","01110"],
    V:["10001","10001","10001","01010","00100"], W:["10001","10001","10101","11011","10001"],
    X:["10001","01010","00100","01010","10001"], "0":["01110","10011","10101","11001","01110"],
    "1":["010","110","010","010","111"],         "2":["01110","10001","00110","01000","11111"],
    "3":["11110","00001","01110","00001","11110"], "4":["10010","10010","11111","00010","00010"],
    "5":["11111","10000","11110","00001","11110"], "6":["01110","10000","11110","10001","01110"],
    "8":["01110","10001","01110","10001","01110"], "!":["1","1","1","0","1"],
    "-":["000","000","111","000","000"],         ".":["0","0","0","0","1"],
    " ":["000","000","000","000","000"],
  };

  function drawSprite(ctx, x0, y0, art, pal, scale = 1) {
    for (let r = 0; r < art.length; r++) {
      for (let c = 0; c < art[r].length; c++) {
        const col = pal[art[r][c]];
        if (col) { ctx.fillStyle = col; ctx.fillRect(x0 + c * scale, y0 + r * scale, scale, scale); }
      }
    }
  }

  function drawPxText(ctx, text, cx, y, scale, fill, shadow = "#0f172a") {
    const up = text.toUpperCase();
    let totalW = 0;
    for (const ch of up) totalW += ((PX_FONT[ch] || PX_FONT[" "])[0].length + 1) * scale;
    let x = Math.round(cx - (totalW - scale) / 2);
    for (const ch of up) {
      const g = PX_FONT[ch] || PX_FONT[" "];
      for (let r = 0; r < g.length; r++) {
        for (let c = 0; c < g[r].length; c++) {
          if (g[r][c] === "1") {
            ctx.fillStyle = shadow;
            ctx.fillRect(x + c * scale + scale, y + r * scale + scale, scale, scale);
            ctx.fillStyle = fill;
            ctx.fillRect(x + c * scale, y + r * scale, scale, scale);
          }
        }
      }
      x += (g[0].length + 1) * scale;
    }
  }

  function drawSplashPreview() {
    // 1. Crisp 16-bit Dinosaur Land Sky + layered clouds + rolling hills
    sctx.fillStyle = "#52a8f8";
    sctx.fillRect(0, 0, 256, 224);
    sctx.fillStyle = "#7cc0fc";
    sctx.fillRect(0, 118, 256, 62);
    // Soft pixel clouds
    for (const [cx, cy, cw] of [[28, 56, 36], [116, 48, 44], [204, 62, 34]]) {
      sctx.fillStyle = "#e8f6ff";
      sctx.fillRect(cx, cy, cw, 10);
      sctx.fillRect(cx + 6, cy - 4, cw - 12, 6);
      sctx.fillStyle = "#b8e0ff";
      sctx.fillRect(cx + 2, cy + 8, cw - 4, 2);
    }
    // Rounded 16-bit SMW hills
    for (const [hx, hw, hh, fill, hi] of [
      [-10, 96, 56, "#1f8a4c", "#34b868"],
      [82, 110, 70, "#176e3c", "#269e58"],
      [184, 96, 52, "#1f8a4c", "#34b868"],
    ]) {
      sctx.fillStyle = fill;
      sctx.fillRect(hx, 180 - hh, hw, hh);
      sctx.fillRect(hx + 8, 180 - hh - 6, hw - 16, 6);
      sctx.fillStyle = hi;
      sctx.fillRect(hx + 10, 180 - hh - 4, hw - 20, 4);
    }
    // Crisp SMW grass & checkered dirt floor (y=180..224)
    sctx.fillStyle = "#0e3b1e"; sctx.fillRect(0, 179, 256, 2);
    sctx.fillStyle = "#4ade80"; sctx.fillRect(0, 181, 256, 4);
    sctx.fillStyle = "#16a34a"; sctx.fillRect(0, 185, 256, 5);
    sctx.fillStyle = "#0e3b1e"; sctx.fillRect(0, 190, 256, 2);
    sctx.fillStyle = "#c28e50"; sctx.fillRect(0, 192, 256, 32);
    sctx.fillStyle = "#9c6c38";
    for (let gx = 0; gx < 256; gx += 16) {
      sctx.fillRect(gx + 2, 196, 10, 8);
      sctx.fillRect(gx + 8, 208, 10, 8);
    }

    // 2. Top 16-bit Pixel Title Ribbon (100% crisp integer bitmap font!)
    sctx.fillStyle = "#0f1c2e"; sctx.fillRect(10, 8, 236, 36);
    sctx.fillStyle = "#facc15"; sctx.fillRect(12, 10, 232, 2); sctx.fillRect(12, 40, 232, 2);
    sctx.fillStyle = "#1d4ed8"; sctx.fillRect(12, 12, 232, 28);
    drawPxText(sctx, "NEURAL ENDLESS SMW", 128, 16, 2, "#fffce0", "#0f172a");
    drawPxText(sctx, "658B AI - 32X32 BATTLE MECH", 128, 31, 1, "#fde047", "#0f172a");

    // 3. Original Clean-Room Sprites on Stage: Pixel-Bot Giovanni (left) vs 32x32 Armored Battle Mech (right)
    const gioPal = { "1": "#0f172a", "2": "#ef4444", "3": "#fff8e0" };
    const mechPal = {
      "1": "#101820", "2": "#304058", "3": "#587090", "4": "#a8c0d8",
      "5": "#f82018", "6": "#f8b818", "7": "#fff8f0",
    };
    const bob = reducedMotion ? 0 : (Math.floor(pulseTick / 12) % 2);
    drawSprite(sctx, 32, 147 - bob * 2, GIO_ART, gioPal, 2);
    drawSprite(sctx, 152, 115 - bob, MECH_ART, mechPal, 2);

    // Animated Rail-Cannon Plasma Shot between Mech & Giovanni
    const shotX = reducedMotion ? 116 : (144 - ((pulseTick * 2) % 80));
    drawSprite(sctx, shotX, 142, ORB_ART, mechPal, 1);

    // 6-Segment Battle Mech Armor Bar (top-right inside arena)
    for (let i = 0; i < 6; i++) {
      drawSprite(sctx, 234, 62 + i * 10, ORB_ART, mechPal, 1);
    }

    // 4. Bottom crisp pixel CTA badge
    const pulseCol = (reducedMotion || Math.floor(pulseTick / 18) % 2 === 0) ? "#fef08a" : "#ffffff";
    drawPxText(sctx, "PRESS START!", 128, 202, 2, pulseCol, "#3b230c");

    if (!reducedMotion) {
      pulseTick++;
      requestAnimationFrame(drawSplashPreview);
    }
  }
  drawSplashPreview();

  // --- 2. Live 4-World Per-Tile Neural Preview (runs the EXACT 658 B 65C816 weights + streaming guardrail!) ---
  const bCanvas = document.getElementById("biome-canvas");
  const bctx = bCanvas.getContext("2d");
  const BIOMES = [
    { name: "WORLD 1-1 · EMERALD FOREST",  sky: "#1b5e20", hill: "#2e7d32", grass: "#22c55e", dirt: "#c29258", stageNum: 1 },
    { name: "WORLD 2-1 · AZURE SKY",       sky: "#4088e0", hill: "#2c68b8", grass: "#22c55e", dirt: "#c29258", stageNum: 5 },
    { name: "WORLD 3-1 · SUNSET CANYON",   sky: "#c86840", hill: "#a04030", grass: "#22c55e", dirt: "#c29258", stageNum: 9 },
    { name: "WORLD 4-1 · TWILIGHT STORM",  sky: "#283070", hill: "#403890", grass: "#22c55e", dirt: "#c29258", stageNum: 13 },
  ];
  let curBiome = 0;
  let curSeed = 0x1939;
  let curScreen = 0;

  function drawBiomePreview() {
    const b = BIOMES[curBiome];
    bctx.fillStyle = b.sky;
    bctx.fillRect(0, 0, 256, 224);
    bctx.fillStyle = b.hill;
    for (let i = 0; i < 4; i++) {
      bctx.beginPath();
      bctx.arc(32 + i * 72, 188, 52, Math.PI, 0);
      bctx.fill();
    }
    if (bundle && bundle.weights) {
      const grid = runExactPerTileNeuralStage(curSeed, bundle.weights);
      const tilePx = 16;
      const yBase = 36;
      const cStart = curScreen * 16;
      for (let i = 0; i < 16; i++) {
        const col = cStart + i;
        const x0 = i * tilePx;
        for (let r = 0; r < 10; r++) {
          const cls = grid[r][col];
          const y0 = yBase + r * tilePx;
          if (cls === 1) {
            bctx.fillStyle = b.dirt;
            bctx.fillRect(x0, y0, tilePx, tilePx);
            if (r === 0 || grid[r - 1][col] !== 1) {
              bctx.fillStyle = b.grass;
              bctx.fillRect(x0, y0, tilePx, 5);
            }
          } else if (cls === 2) {
            bctx.fillStyle = "#f59e0b";
            bctx.fillRect(x0 + 1, y0 + 1, tilePx - 2, tilePx - 2);
          } else if (cls === 3 || cls === 4) {
            bctx.fillStyle = cls === 4 ? "#f97316" : "#facc15";
            bctx.fillRect(x0 + 1, y0 + 1, tilePx - 2, tilePx - 2);
            bctx.fillStyle = "#0f172a";
            bctx.font = "bold 10px ui-monospace, Menlo, monospace";
            bctx.textAlign = "center";
            bctx.fillText(cls === 4 ? "P" : "?", x0 + 8, y0 + 12);
          } else if (cls === 5) {
            bctx.fillStyle = "#cbd5e1";
            bctx.fillRect(x0 + 1, y0 + 1, tilePx - 2, tilePx - 2);
          } else if (cls === 6) {
            bctx.fillStyle = "#fde047";
            bctx.fillRect(x0 + 5, y0 + 3, 6, 10);
          } else if (cls === 7 || cls === 8) {
            bctx.fillStyle = "#16a34a";
            bctx.fillRect(x0, y0, tilePx, tilePx);
            if (r === 0 || grid[r - 1][col] !== cls) {
              bctx.fillStyle = "#4ade80";
              bctx.fillRect(x0, y0, tilePx, 6);
            }
          } else if (cls === 9) {
            bctx.fillStyle = "#ef4444";
            bctx.fillRect(x0 + 3, y0 + 4, 10, 12);
          }
        }
        if (grid[9][col] === 1) {
          bctx.fillStyle = b.dirt;
          bctx.fillRect(x0, yBase + 10 * tilePx, tilePx, 28);
        }
      }
    } else {
      bctx.fillStyle = "#f0f6fc";
      bctx.font = "bold 10px ui-monospace, Menlo, monospace";
      bctx.textAlign = "center";
      bctx.fillText("Loading 658 B 65C816 neural weights...", 128, 120);
    }
    bctx.fillStyle = "rgba(10,16,28,0.86)";
    bctx.fillRect(0, 0, 256, 22);
    bctx.fillStyle = "#f0f6fc";
    bctx.font = "bold 9px ui-monospace, Menlo, monospace";
    bctx.textAlign = "left";
    bctx.fillText(`${b.name}  (★ x ${b.stageNum})`, 8, 14);
    bctx.textAlign = "right";
    bctx.fillStyle = "#38bdf8";
    bctx.fillText(`$${curSeed.toString(16).toUpperCase().padStart(4, "0")}`, 248, 14);
  }

  document.querySelectorAll(".pill[data-biome]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".pill[data-biome]").forEach((x) => {
        x.classList.remove("active");
        x.setAttribute("aria-pressed", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-pressed", "true");
      curBiome = Number(btn.dataset.biome);
      curSeed = (((curSeed * 1664525 + 1013904223) >>> 16) & 0xffff) | 1;
      drawBiomePreview();
    });
  });
  document.getElementById("reroll-btn").addEventListener("click", () => {
    curSeed = (((curSeed * 22695477 + 1) >>> 8) & 0xffff) | 1;
    drawBiomePreview();
  });
  const screenSlider = document.getElementById("screen-slider");
  const screenLabel = document.getElementById("screen-label");
  screenSlider.addEventListener("input", () => {
    curScreen = Number(screenSlider.value);
    screenLabel.textContent = `Scr ${curScreen + 1}/12 (${curScreen * 16}–${curScreen * 16 + 15})`;
    drawBiomePreview();
  });

  // --- 3. Local Clean-Room SMW3 Multi-Region 2-Cave Relocatable ROM Patcher ---
  const statusEl = document.getElementById("status");
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("rom-input");
  const downloadRomBtn = document.getElementById("download-rom-btn");
  const playBrowserBtn = document.getElementById("play-browser-btn");
  const browserWrap = document.getElementById("browser-snes-wrap");

  let bundle = null;
  let lastBlobUrl = null;
  let patchedRomBytes = null;
  let nostalgistInstance = null;
  let uploadGen = 0;

  function setStatus(msg, cls = "") {
    statusEl.textContent = msg;
    statusEl.className = cls ? `status ${cls}` : "status";
  }

  async function stopActiveEmulator() {
    browserWrap.hidden = true;
    if (nostalgistInstance) {
      const inst = nostalgistInstance;
      nostalgistInstance = null;
      try { await inst.exit({ removeCanvas: false }); } catch (_) { /* ignore */ }
    }
  }

  async function loadBundle() {
    try {
      const res = await fetch("./smw_patch_payload.bin", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      bundle = parseBundle(await res.arrayBuffer());
      drawBiomePreview();
      setStatus(
        `Ready. Loaded SMW3 2-cave relocatable clean-room bundle (${bundle.code.length.toLocaleString()} B 60-FPS Streaming 65C816 Neural Engine + 32x32 Armored Battle Mech Boss).\nDrop your Super Mario World (USA Rev 0, Japan Rev 0, Europe PAL Rev 0/Rev 1) .sfc or .smc ROM above.`
      );
    } catch (err) {
      setStatus(`Could not load smw_patch_payload.bin (${err.message}). Serve via ./scripts/play.sh --web`, "err");
    }
  }

  async function handleFile(file) {
    if (!file) return;
    if (!bundle) {
      setStatus("Error: smw_patch_payload.bin is not loaded yet. Serve via ./scripts/play.sh --web and retry.", "err");
      return;
    }
    const myGen = ++uploadGen;
    patchedRomBytes = null;
    downloadRomBtn.hidden = true;
    playBrowserBtn.hidden = true;
    if (lastBlobUrl) { URL.revokeObjectURL(lastBlobUrl); lastBlobUrl = null; }
    await stopActiveEmulator();
    if (myGen !== uploadGen) return;
    if (file.size !== 524288 && file.size !== 524800) {
      setStatus(`Error: Expected 524,288 B (.sfc) or 524,800 B (.smc) SMW ROM, got ${file.size.toLocaleString()} B.`, "err");
      return;
    }
    const t0 = performance.now();
    try {
      const raw = new Uint8Array(await file.arrayBuffer());
      if (myGen !== uploadGen) return;
      const { out, layout, relocLen, sum, comp, strippedHeader } = patchSmwBytes(bundle, raw);
      if (myGen !== uploadGen) return;
      lastBlobUrl = URL.createObjectURL(new Blob([out], { type: "application/octet-stream" }));
      patchedRomBytes = out;
      downloadRomBtn.href = lastBlobUrl;
      downloadRomBtn.textContent = `Download smw_neural_infinite.sfc (${out.length.toLocaleString()} B)`;
      downloadRomBtn.hidden = false;
      playBrowserBtn.hidden = false;

      const dt = (performance.now() - t0).toFixed(1);
      const hdr = strippedHeader ? " (auto-stripped 512 B SMC copier header)" : "";
      const expNote = layout.expanded1mb ? " | auto-expanded to 1 MiB LoROM" : " | 512 KiB LoROM";
      const sbNote = " | 60-FPS Streaming + 1-Frame MVN Wrap + 32x32 Armored Battle Mech + Real Game Over";
      setStatus(
        `SUCCESS in ${dt} ms — Detected ${layout.regionName} Rev ${layout.revision}${hdr}${expNote}!\n` +
        `Relocated ${relocLen.toLocaleString()} B Streaming Engine: code @ $${layout.codeAddr24.toString(16).toUpperCase().padStart(6, "0")}, data @ $${layout.dataAddr24.toString(16).toUpperCase().padStart(6, "0")} | Tramp @ $${layout.trampAddr.toString(16).toUpperCase()}${sbNote}\n` +
        `Output: ${out.length.toLocaleString()} B | SNES LoROM Checksum: 0x${sum.toString(16).toUpperCase().padStart(4, "0")} / 0x${comp.toString(16).toUpperCase().padStart(4, "0")}`,
        "ok"
      );
    } catch (err) {
      if (myGen !== uploadGen) return;
      setStatus(`Error: ${err.message}`, "err");
    }
  }

  fileInput.addEventListener("change", () => {
    if (fileInput.files?.[0]) handleFile(fileInput.files[0]);
    fileInput.value = "";
  });
  dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("dragover"); });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    if (e.dataTransfer?.files?.[0]) handleFile(e.dataTransfer.files[0]);
  });

  function loadScriptOnce(src, sri) {
    if (window.Nostalgist) return Promise.resolve(window.Nostalgist);
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = src;
      if (sri) {
        s.integrity = sri;
        s.crossOrigin = "anonymous";
      }
      s.onload = () => window.Nostalgist ? resolve(window.Nostalgist) : reject(new Error("Nostalgist global missing"));
      s.onerror = () => { s.remove(); reject(new Error("Could not load Nostalgist UMD script (or SRI integrity mismatch)")); };
      document.head.appendChild(s);
    });
  }

  let launchingBrowser = false;
  playBrowserBtn.addEventListener("click", async () => {
    const romBytes = patchedRomBytes;
    if (!romBytes || launchingBrowser) return;
    const myGen = uploadGen;
    launchingBrowser = true;
    playBrowserBtn.disabled = true;
    const canvas = document.getElementById("browser-snes-canvas");
    setStatus("Loading SRI-pinned nostalgist@0.17.1 JS wrapper from jsDelivr CDN (which fetches Snes9x WASM core on Play)...", "ok");
    try {
      const Nostalgist = await loadScriptOnce(
        "https://cdn.jsdelivr.net/npm/nostalgist@0.17.1/dist/nostalgist.umd.min.js",
        "sha384-EwoeqCvYjtJXi8PG6v5PzJ2MX3VriluVPdByWemquUb+3IFAxrJC78XbDJUFLbgK"
      );
      if (myGen !== uploadGen) return;
      await stopActiveEmulator();
      if (myGen !== uploadGen) return;
      browserWrap.hidden = false;
      const romFile = new File([romBytes], "smw_neural_infinite.sfc", { type: "application/octet-stream" });
      const inst = await Nostalgist.launch({
        core: "snes9x",
        rom: romFile,
        element: canvas,
      });
      if (myGen !== uploadGen) {
        browserWrap.hidden = true;
        try { await inst.exit({ removeCanvas: false }); } catch (_) { /* ignore */ }
        return;
      }
      nostalgistInstance = inst;
      setStatus("LIVE IN-BROWSER SNES RUNNING! Enter Yoshi's Island 2 -> NEURAL SMW Splash Logo -> press Enter (START)!", "ok");
    } catch (err) {
      if (myGen !== uploadGen) return;
      browserWrap.hidden = true;
      setStatus(`In-browser SNES launch failed (${err.message}). Use the Download .sfc button to play offline in Mesen 2.`, "err");
    } finally {
      launchingBrowser = false;
      playBrowserBtn.disabled = false;
    }
  });

  drawBiomePreview();
  loadBundle();

  // Sync iframe height cleanly when embedded inside the GitHub Pages article
  if (window.self !== window.top && typeof ResizeObserver !== "undefined") {
    const reportHeight = () => {
      window.parent.postMessage({ type: "smw-embed-height", height: document.documentElement.scrollHeight }, "*");
    };
    new ResizeObserver(reportHeight).observe(document.body);
    window.addEventListener("load", reportHeight);
    reportHeight();
  }
})();
