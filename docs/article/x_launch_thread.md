<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# X Launch Thread Draft — SMW Neural Infinite

> **Distribution rules (`technical-article-craft`):**
> - Concise `<= 4` short posts
> - Real capture (`roms/smw_neural_x_60s.mp4`, 80s 1280×720 30 FPS) attached to Post 1
> - Unified GitHub Pages article + interactive exhibit URL upfront; open-source MIT repo at the end
> - Zero banned clichés (`seamless`, `robust`, `revolutionary`, `cutting-edge`, `game-changer`, `delve`, `leverage`)

---

## Post 1 (Hook + 80s Live Mesen 2 Video)

**Media:** Attach `roms/smw_neural_x_60s.mp4` (`80.0 s`, 1280×720 30 FPS, 0 deaths, 0 black frames)

> I hijacked an **unmodified 1990 Super Mario World ROM** (`0 / 524,288 bytes` patched) using a real Yoshi's Island 2 controller glitch — and injected a **658-byte neural network** into SNES RAM that streams endless levels at **60 FPS**.
>
> Watch the full live Mesen 2 run:
> Glitch (`$00:4A15`) → Live SNES Splash → Endless streaming levels → `32×32` Armored Battle Mech Boss → `MVN` ring-buffer wrap into Lap 2.
>
> Full write-up + interactive browser patcher (bring your own ROM):
> https://mars-llm.github.io/smw-neural-infinite/

---

## Post 2 (How 658 Bytes Run at 60 FPS on 1990 Silicon)

> How does a 1990 65C816 CPU (`~2.68 MHz` SlowROM effective) generate endless Mario levels without black loading screens?
>
> • **658-byte causal MLP** (`16 → 24 ReLU → 10`, zero column templates) predicts each Map16 tile live
> • **1 tile forged per frame** (`~43.5%` of a 60-Hz frame, `98.7%` full 60 FPS steady-state in Mesen 2; 2-tile/frame catch-up bursts during full sprints) 44 columns ahead of Mario inside `GM $14`
> • **Pixel-aligned `MVN` ring-buffer wrap** (`3,072 px = 6 × 512 px` BG1 tilemap) resets Lap 1 → Lap 2 with zero black frames + live NMI CGRAM biome shifts
> • **5 real lives → real 1990 SMW Game Over** when you lose your last life

---

## Post 3 (Clean-Room 32×32 Battle Mech + Honest Numbers)

> Every 12 screens spawns a random boss: native 3-HP SMW Chucks or a **100% original 32×32 Armored Battle Mech** packed into `448 bytes` (18 3bpp→4bpp OBJ tiles + dedicated Gunmetal/Crimson/Amber OBJ Palette 6, 6-segment Armor Bar, Jump-Jet salvos, 16-orb meltdown).
>
> Controlled 32-seed benchmark (same 65C816 guardrail on all models):
> • `92.7%` held-out tile accuracy on synthetic stages (`+18.7 pp` vs. row-majority)
> • `3.16×` fewer guardrail edits than IID noise (`4.48%` vs. `14.15%`), `78.1%` raw valid pipes vs. `0.0%` noise
> • `100%` Big-Mario terrain-only BFS (`200/200` seeds), `352/352` unique gameplay screens, `0/384` training overlap

---

## Post 4 (Try It Yourself + Open-Source Clean-Room Repo)

> Everything is 100% clean-room MIT-licensed with **zero** copyrighted ROMs, sprites, audio, or footage in Git (`roms_tracked = 0`).
>
> Supported ROMs (`.sfc` `524,288 B` / `.smc` `524,800 B`): **all 4 official releases live-verified in Mesen 2** for Mode 2 (USA Rev 0, Japan Rev 0, Europe PAL Rev 0 & Rev 1) + USA Rev 0 for Mode 1 ACE (full SHA-1 table):
> https://github.com/mars-llm/smw-neural-infinite#bringing-your-own-rom
>
> Play via 0-Byte Unmodified-ROM ACE (`./scripts/play.sh --ace`) or Standalone Patched ROM (zero Lua / browser WASM).
>
> Companion 1985 `40 KiB` NES neural cartridge — Super Giovanni:
> https://mars-llm.github.io/super-giovanni-llm/
