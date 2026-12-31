// Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
// SPDX-License-Identifier: MIT
// Interactive UI controller for Endless Neural SMW (clean-room client-side ROM patcher & preview).
(() => {
  "use strict";
  const { runExactPerTileNeuralStage, parseBundle, patchSmwBytes } = window.SMWNeuralCore;
  const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // --- 1. Render our 100% original SMW-Style 65C816 Splash + Pixel-Bot Giovanni preview ---
  const spCanvas = document.getElementById("splash-canvas");
  const sctx = spCanvas.getContext("2d");
  let pulseTick = 0;

  const GIO_ART = [
    ".......33.......", "......1221......", "....11222211....", "...1222332221...",
    "..111111111111..", "...1333333331...", "..131133331131..", "..131333331331..",
    "...1333223331...", "...1311111131...", "..112213312211..", ".12222132122221.",
    ".13122133122131.", "..112221122211..", "...1111..1111...", "..12221..12221..",
  ];
  const STAR_ART = [
    "...11...", "..1331..", "11333311", "13322331",
    ".133331.", ".131131.", "131..131", "11....11",
  ];

  function drawSprite(ctx, x0, y0, art, pal) {
    for (let r = 0; r < art.length; r++) {
      for (let c = 0; c < art[r].length; c++) {
        const col = pal[art[r][c]];
        if (col) { ctx.fillStyle = col; ctx.fillRect(x0 + c, y0 + r, 1, 1); }
      }
    }
  }

  function drawOutlined(ctx, text, x, y, fill, outline = "#182040") {
    ctx.fillStyle = outline;
    ctx.fillText(text, x + 1, y + 1);
    ctx.fillText(text, x + 1, y);
    ctx.fillStyle = fill;
    ctx.fillText(text, x, y);
  }

  function drawSplashPreview() {
    sctx.fillStyle = "#58a8f8";
    sctx.fillRect(0, 0, 256, 224);

    for (const [ry, hi, mid, dark] of [[16, "#e0ffb0", "#28b038", "#104018"], [88, "#fffcf0", "#f8d020", "#182040"], [152, "#e0ffb0", "#28b038", "#104018"]]) {
      sctx.fillStyle = dark; sctx.fillRect(16, ry, 224, 6);
      sctx.fillStyle = hi;   sctx.fillRect(16, ry + 1, 224, 1);
      sctx.fillStyle = mid;  sctx.fillRect(16, ry + 2, 224, 3);
    }

    const starPal = { "1": "#182040", "2": "#e83820", "3": "#ffe830" };
    const gioPal = { "1": "#141c34", "2": "#e83028", "3": "#fff8e0" };
    drawSprite(sctx, 96, 32, STAR_ART, starPal);
    drawSprite(sctx, 120, 32, GIO_ART, gioPal);
    drawSprite(sctx, 152, 32, STAR_ART, starPal);

    sctx.textAlign = "center";
    sctx.font = "bold 11px ui-monospace, Menlo, monospace";
    drawOutlined(sctx, "SUPER MARIO WORLD", 128, 66, "#fffcf0");
    drawOutlined(sctx, "NEURAL ENDLESS", 128, 82, "#ffe830");

    sctx.font = "bold 10px ui-monospace, Menlo, monospace";
    drawOutlined(sctx, "65816 AI LIVE!", 128, 112, "#e0ffb0", "#104018");
    drawOutlined(sctx, "4 WORLDS AND BOSSES", 128, 128, "#fffcf0");
    drawOutlined(sctx, "GIOVANNI INSIDE!", 128, 144, "#e0ffb0", "#104018");

    const pulseCol = (reducedMotion || Math.floor(pulseTick / 16) % 2 === 0) ? "#fffce0" : "#f8c010";
    drawOutlined(sctx, "PRESS START!", 128, 184, pulseCol);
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
        `Ready. Loaded SMW3 2-cave relocatable clean-room bundle (${bundle.code.length.toLocaleString()} B 60-FPS Streaming 65C816 Neural Engine + 32x32 Armored Battle Mech Boss).\nDrop your Super Mario World (USA Rev 0 verified) .sfc or .smc ROM above.`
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
      downloadRomBtn.hidden = false;
      playBrowserBtn.hidden = false;

      const dt = (performance.now() - t0).toFixed(1);
      const hdr = strippedHeader ? " (auto-stripped 512 B SMC copier header)" : "";
      const sbNote = " | 60-FPS Streaming + 1-Frame MVN Wrap + 32x32 Armored Battle Mech + Real Game Over";
      setStatus(
        `SUCCESS in ${dt} ms — Detected ${layout.regionName} Rev ${layout.revision}${hdr}!\n` +
        `Relocated ${relocLen.toLocaleString()} B Streaming Engine: code @ $${layout.codeAddr24.toString(16).toUpperCase().padStart(6, "0")}, data @ $${layout.dataAddr24.toString(16).toUpperCase().padStart(6, "0")} | Tramp @ $${layout.trampAddr.toString(16).toUpperCase()}${sbNote}\n` +
        `SNES LoROM Checksum: 0x${sum.toString(16).toUpperCase().padStart(4, "0")} / 0x${comp.toString(16).toUpperCase().padStart(4, "0")}`,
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
