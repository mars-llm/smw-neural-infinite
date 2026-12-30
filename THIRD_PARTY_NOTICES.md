<!--
Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
SPDX-License-Identifier: MIT
-->

# Third-Party Notices

This repository follows a clean-room policy: no copyrighted Nintendo ROMs, tiles, sprites, audio, or level data are intentionally included (see `scripts/check_clean_room.py` and `docs/VERIFICATION.md` for the automated checks performed and their scope). The SNES pure-controller ACE prefix (`data/smw_ace_prefix.r16m`) incorporates the following third-party open-source work:

| Component | Author | License | Source | Modifications |
| --- | --- | --- | --- | --- |
| `data/smw_ace_prefix.r16m` (`smw_pcm/smw_base.r16m`, 3,721-poll Yoshi's Island 2 `$4218` ACE prefix) | Thomas Backmark (`tewtal/snes-pcm-streaming`) | MIT License | https://github.com/tewtal/snes-pcm-streaming | Renamed from `smw_base.r16m`; unmodified bytes. Also embedded in `web/smw_auto_ace_mesen.lua`. |
| Opt-in browser playback (`web/index.html` Play button only, NOT vendored in Git) | `nostalgist@0.17.1` (MIT) + `Snes9x` core (non-commercial license) | MIT / Snes9x Non-Commercial | https://cdn.jsdelivr.net/npm/nostalgist@0.17.1/ | Loaded via SRI-pinned jsDelivr CDN only when user clicks Play. |

---

## MIT License (`tewtal/snes-pcm-streaming`)

```text
MIT License

Copyright (c) 2018 Thomas Backmark

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
