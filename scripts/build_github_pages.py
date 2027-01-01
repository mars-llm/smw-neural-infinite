#!/usr/bin/env python3
# Copyright (c) 2026 Marsmensch <marsmensch+928334@users.noreply.github.com>
# SPDX-License-Identifier: MIT
"""Build the unified SMW-themed GitHub Pages site (Root Article + Embedded Interactive Exhibit).

Zero third-party Python dependencies (stdlib only) so GitHub Actions deploys in <15s.
Stages:
  - <out>/index.html          Unified article + embedded interactive exhibit (./app/)
  - <out>/app/*               Interactive web patcher & 12-screen neural inspector with ?v=<sha256[:8]>
  - <out>/.nojekyll           Bypass Jekyll processing on GitHub Pages
"""

from __future__ import annotations

import argparse
import hashlib
import html
import re
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def sha256_short(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def render_inline(text: str) -> str:
    """Render safe inline Markdown (code, links, bold, italic) to HTML."""
    # Protect inline code spans first
    code_tokens: list[str] = []

    def _stash_code(m: re.Match[str]) -> str:
        code_tokens.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00CODE{len(code_tokens) - 1}\x00"

    s = re.sub(r"`([^`]+)`", _stash_code, text)
    s = html.escape(s)

    # Markdown links [label](url)
    def _link(m: re.Match[str]) -> str:
        lbl = m.group(1)
        url = m.group(2)
        ext = ' target="_blank" rel="noopener"' if url.startswith("http") else ""
        return f'<a href="{url}"{ext}>{lbl}</a>'

    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link, s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*(.+?)\*", r"<em>\1</em>", s)

    for i, tok in enumerate(code_tokens):
        s = s.replace(f"\x00CODE{i}\x00", tok)
    return s


def markdown_to_article_html(md_text: str) -> tuple[str, str, str]:
    """Parse our engineering article Markdown into (title, subtitle, body_html)."""
    # Strip leading HTML license comment
    md_text = re.sub(r"^\s*<!--.*?-->\s*", "", md_text, count=1, flags=re.S)
    lines = md_text.splitlines()
    title = "SMW Neural Infinite"
    subtitle = ""
    start_idx = 0
    for i, ln in enumerate(lines):
        if ln.startswith("# "):
            title = ln[2:].strip()
            start_idx = i + 1
            break
    while start_idx < len(lines) and not lines[start_idx].strip():
        start_idx += 1
    if start_idx < len(lines) and lines[start_idx].startswith("*") and lines[start_idx].endswith("*"):
        subtitle = lines[start_idx].strip("*").strip()
        start_idx += 1
    while start_idx < len(lines) and lines[start_idx].strip() in ("", "---"):
        start_idx += 1

    out: list[str] = []
    i = start_idx
    n = len(lines)
    inserted_exhibit = False
    sec_count = 0

    while i < n:
        ln = lines[i]
        stripped = ln.strip()
        if not stripped:
            i += 1
            continue
        if stripped == "---":
            if not inserted_exhibit:
                out.append("<!--EXHIBIT_SLOT-->")
                inserted_exhibit = True
            else:
                out.append("<hr />")
            i += 1
            continue
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            i += 1
            code_lines: list[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            cls = f' class="language-{html.escape(lang)}"' if lang else ""
            out.append(f"<pre><code{cls}>{html.escape(chr(10).join(code_lines))}</code></pre>")
            continue
        if stripped.startswith("## "):
            if not inserted_exhibit:
                out.append("<!--EXHIBIT_SLOT-->")
                inserted_exhibit = True
            sec_count += 1
            h2_txt = stripped[3:].strip()
            out.append(f"<h2>{render_inline(h2_txt)}</h2>")
            if h2_txt.startswith("2. "):
                out.append("<!--FIG02_SLOT-->")
            elif h2_txt.startswith("3. "):
                out.append("<!--FIG03_SLOT-->")
            elif h2_txt.startswith("4. "):
                out.append("<!--FIG04_SLOT-->")
            i += 1
            continue
        if stripped.startswith("### "):
            out.append(f"<h3>{render_inline(stripped[4:].strip())}</h3>")
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < n and lines[i + 1].strip().startswith("|"):
            hdr = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2  # skip separator row
            rows: list[list[str]] = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            th_html = "".join(f"<th>{render_inline(c)}</th>" for c in hdr)
            tr_html = "".join(
                "<tr>" + "".join(f"<td>{render_inline(c)}</td>" for c in r) + "</tr>" for r in rows
            )
            out.append(f'<div class="table-wrap"><table><thead><tr>{th_html}</tr></thead><tbody>{tr_html}</tbody></table></div>')
            continue
        if re.match(r"^\d+\.\s+", stripped):
            items: list[str] = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                items.append(re.sub(r"^\d+\.\s+", "", lines[i].strip()))
                i += 1
            out.append("<ol>" + "".join(f"<li>{render_inline(it)}</li>" for it in items) + "</ol>")
            continue
        if stripped.startswith("- "):
            items = []
            while i < n and lines[i].strip().startswith("- "):
                items.append(lines[i].strip()[2:].strip())
                i += 1
            out.append("<ul>" + "".join(f"<li>{render_inline(it)}</li>" for it in items) + "</ul>")
            continue
        # Paragraph
        para: list[str] = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if not nxt or nxt.startswith(("#", "|", "- ", "```", "---")) or re.match(r"^\d+\.\s+", nxt):
                break
            para.append(nxt)
            i += 1
        out.append(f"<p>{render_inline(' '.join(para))}</p>")

    if not inserted_exhibit:
        out.insert(0, "<!--EXHIBIT_SLOT-->")
    return title, subtitle, "\n".join(out)


def build_site(out_dir: Path, force: bool = False) -> None:
    article_md = REPO_ROOT / "docs" / "article" / "endless_neural_smw_article.md"
    web_dir = REPO_ROOT / "web"
    if not article_md.is_file():
        raise FileNotFoundError(f"Missing article markdown: {article_md}")

    resolved_out = out_dir.resolve()
    resolved_repo = REPO_ROOT.resolve()
    resolved_home = Path.home().resolve()
    if (
        resolved_out == resolved_out.parent
        or resolved_out == resolved_home
        or resolved_out == resolved_repo
        or resolved_out in resolved_repo.parents
    ):
        raise ValueError(f"Refusing unsafe --out directory: {resolved_out}")
    if out_dir.exists():
        entries = list(out_dir.iterdir())
        looks_like_site = (out_dir / "index.html").is_file() or (out_dir / ".nojekyll").is_file()
        if entries and not looks_like_site and not force:
            raise ValueError(
                f"Refusing to delete non-empty directory {resolved_out} that does not look like a built site "
                "(pass --force to override)."
            )
        shutil.rmtree(out_dir)
    app_out = out_dir / "app"
    app_out.mkdir(parents=True, exist_ok=True)

    # Copy web/ assets into site/app/ with content-hash cache busting
    for fname in ("index.html", "app.js", "smw_neural_core.js", "smw_patch_payload.bin", "smw_auto_ace_mesen.lua"):
        src = web_dir / fname
        if src.is_file():
            shutil.copy2(src, app_out / fname)

    v_core = sha256_short(app_out / "smw_neural_core.js")
    v_app = sha256_short(app_out / "app.js")
    v_bin = sha256_short(app_out / "smw_patch_payload.bin")

    app_html = (app_out / "index.html").read_text(encoding="utf-8")
    app_html = app_html.replace('src="./smw_neural_core.js"', f'src="./smw_neural_core.js?v={v_core}"')
    app_html = app_html.replace('src="./app.js"', f'src="./app.js?v={v_app}"')
    (app_out / "index.html").write_text(app_html, encoding="utf-8")

    app_js = (app_out / "app.js").read_text(encoding="utf-8")
    app_js = app_js.replace('fetch("./smw_patch_payload.bin"', f'fetch("./smw_patch_payload.bin?v={v_bin}"')
    (app_out / "app.js").write_text(app_js, encoding="utf-8")

    title, subtitle, body_html = markdown_to_article_html(article_md.read_text(encoding="utf-8"))
    v_embed = sha256_short(app_out / "index.html")

    exhibit_html = f"""
<div class="video-cta">
  <div class="video-cta-head">
    <div>
      <div class="video-cta-kicker">LIVE MESEN 2 HIGHLIGHT (EMBEDDED FROM X · ZERO NINTENDO ASSETS HOSTED IN GIT)</div>
      <div class="video-cta-title">28s Gameplay Highlight: Random Neural Level, 32×32 Battle Mech Boss &amp; Lap 2 Wrap</div>
    </div>
    <a class="video-cta-btn" href="https://x.com/Marsmensch/status/2138984525086789923" target="_blank" rel="noopener">Open Highlight on X ↗</a>
  </div>
  <div class="x-embed-wrap">
    <blockquote class="twitter-tweet" data-theme="dark" data-dnt="true" data-align="center">
      <p lang="en" dir="ltr">Skip straight to the good part: Mario sprinting through a live generated level, running straight into our injected 32×32 Battle Mech boss (crammed into 448 bytes of SNES sprite RAM), and looping right into Lap 2 with a brand new sky.</p>
      <a href="https://twitter.com/Marsmensch/status/2138984525086789923">Watch the 28s Battle Mech highlight on X</a>
    </blockquote>
  </div>
  <div class="video-cta-divider"></div>
  <div class="video-cta-head" style="margin-top:14px;">
    <div>
      <div class="video-cta-kicker">FULL 80s END-TO-END FLOW (0-BYTE UNMODIFIED ROM → ACE GLITCH → SPLASH → ENDLESS)</div>
      <div class="video-cta-title">Complete 80s Mesen 2 Run: From Yoshi's Island 2 Glitch ($00:4A15) to Lap 2</div>
    </div>
    <a class="video-cta-btn" href="https://x.com/Marsmensch/status/2138826169449697674" target="_blank" rel="noopener">Open Full Run on X ↗</a>
  </div>
  <div class="x-embed-wrap">
    <blockquote class="twitter-tweet" data-theme="dark" data-dnt="true" data-align="center">
      <p lang="en" dir="ltr">I tricked an unmodified 1990 Super Mario World ROM with a Yoshi's Island 2 glitch and snuck a 658 byte neural network into SNES RAM.<br><br>Now Mario can never finish the level. Endless stages, a Battle Mech boss every 12 screens, real Game Over.</p>
      <a href="https://twitter.com/Marsmensch/status/2138826169449697674">Watch the full 80s Mesen 2 run on X</a>
    </blockquote>
  </div>
</div>
<script async src="https://platform.twitter.com/widgets.js" charset="utf-8"></script>

<figure class="exhibit" id="interactive-exhibit">
  <div class="exhibit-frame">
    <iframe
      id="smw-exhibit-frame"
      src="./app/index.html?v={v_embed}"
      title="SMW Neural Infinite: Live 658-Byte Neural Stage Inspector &amp; Client-Side Patcher"
      loading="eager"
      scrolling="no"
    ></iframe>
  </div>
  <div class="exhibit-bar">
    <span class="exhibit-badge">LIVE 658-BYTE MLP EXHIBIT · 0 UPLOADS</span>
    <a class="exhibit-open" href="./app/index.html" target="_blank" rel="noopener">Open Full-Screen App ↗</a>
  </div>
  <figcaption>
    <strong>Fig. 01: Interactive 12-Screen Neural Inspector &amp; Client-Side ROM Patcher.</strong>
    Scrub all 12 screens across 4 SMW biomes using the exact shipped 658-byte INT8 weights, or drop your own legally dumped <code>.sfc</code>/<code>.smc</code> ROM (all 4 official releases live-verified: USA Rev 0, Japan Rev 0, Europe PAL Rev 0 &amp; Rev 1) to patch locally or play in-browser.
  </figcaption>
</figure>
""".strip()

    fig02_html = """
<figure class="diagram-fig">
  <svg viewBox="0 0 780 235" role="img" aria-label="658-Byte Causal Per-Tile MLP Architecture on 65C816">
    <rect x="0" y="0" width="780" height="235" rx="12" fill="#f8fbff" stroke="#cfe0f2" stroke-width="2"/>
    <text x="20" y="28" font-family="ui-monospace,Menlo,monospace" font-size="12" font-weight="700" fill="#1d4ed8">FIG. 02 · 658-BYTE CAUSAL PER-TILE MLP (16 → 24 RELU → 10, 624 MACS/TILE)</text>
    <!-- Input box -->
    <rect x="20" y="48" width="165" height="156" rx="10" fill="#e0f2fe" stroke="#1d4ed8" stroke-width="2"/>
    <text x="102" y="72" text-anchor="middle" font-size="13" font-weight="700" fill="#0f1c2e">16 Binary Features</text>
    <text x="32" y="96" font-family="ui-monospace,Menlo,monospace" font-size="11" fill="#1e3a5f">• below / left / diag</text>
    <text x="32" y="116" font-family="ui-monospace,Menlo,monospace" font-size="11" fill="#1e3a5f">• left_floor support</text>
    <text x="32" y="136" font-family="ui-monospace,Menlo,monospace" font-size="11" fill="#1e3a5f">• row height (0..9)</text>
    <text x="32" y="156" font-family="ui-monospace,Menlo,monospace" font-size="11" fill="#1e3a5f">• 4-bit LFSR ($B400)</text>
    <text x="32" y="176" font-family="ui-monospace,Menlo,monospace" font-size="11" fill="#15803d" font-weight="700">0 column templates</text>
    <!-- Arrow 1 -->
    <line x1="185" y1="126" x2="218" y2="126" stroke="#1d4ed8" stroke-width="2.5"/>
    <polygon points="218,120 228,126 218,132" fill="#1d4ed8"/>
    <!-- Layer 1 -->
    <rect x="230" y="48" width="165" height="156" rx="10" fill="#dcfce7" stroke="#15803d" stroke-width="2"/>
    <text x="312" y="72" text-anchor="middle" font-size="13" font-weight="700" fill="#0f1c2e">Layer 1 (408 B)</text>
    <text x="312" y="92" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="11" fill="#14532d">16 × 24 INT7 + bias</text>
    <rect x="246" y="106" width="133" height="44" rx="6" fill="#ffffff" stroke="#86efac"/>
    <text x="312" y="124" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="11" font-weight="700" fill="#15803d">0 Multiplies</text>
    <text x="312" y="140" text-anchor="middle" font-size="10.5" fill="#3b5169">i-outer zero-skip ADC</text>
    <text x="312" y="176" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="11" font-weight="700" fill="#0f1c2e">→ 24 ReLU [0..15]</text>
    <!-- Arrow 2 -->
    <line x1="395" y1="126" x2="428" y2="126" stroke="#15803d" stroke-width="2.5"/>
    <polygon points="428,120 438,126 428,132" fill="#15803d"/>
    <!-- Layer 2 -->
    <rect x="440" y="48" width="165" height="156" rx="10" fill="#fef9c3" stroke="#ca8a04" stroke-width="2"/>
    <text x="522" y="72" text-anchor="middle" font-size="13" font-weight="700" fill="#0f1c2e">Layer 2 (250 B)</text>
    <text x="522" y="92" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="11" fill="#713f12">24 × 10 INT5 + bias</text>
    <rect x="456" y="106" width="133" height="44" rx="6" fill="#ffffff" stroke="#fde047"/>
    <text x="522" y="124" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="11" font-weight="700" fill="#a16207">Ricoh 5A22 8×8 HW</text>
    <text x="522" y="140" text-anchor="middle" font-size="10.5" fill="#3b5169">$4202/$4203 (D=$0000)</text>
    <text x="522" y="176" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="11" font-weight="700" fill="#0f1c2e">→ Argmax 10 Classes</text>
    <!-- Arrow 3 -->
    <line x1="605" y1="126" x2="634" y2="126" stroke="#ca8a04" stroke-width="2.5"/>
    <polygon points="634,120 644,126 634,132" fill="#ca8a04"/>
    <!-- Guardrail + Map16 -->
    <rect x="646" y="48" width="114" height="156" rx="10" fill="#fee2e2" stroke="#dc2626" stroke-width="2"/>
    <text x="703" y="72" text-anchor="middle" font-size="12.5" font-weight="700" fill="#0f1c2e">Guardrail</text>
    <text x="703" y="94" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="10.5" fill="#991b1b">4.48% edits</text>
    <text x="703" y="114" text-anchor="middle" font-size="10.5" fill="#3b5169">2-col max pit</text>
    <text x="703" y="132" text-anchor="middle" font-size="10.5" fill="#3b5169">pipe pairing</text>
    <text x="703" y="150" text-anchor="middle" font-size="10.5" fill="#3b5169">solid hills</text>
    <text x="703" y="178" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="10.5" font-weight="700" fill="#0f1c2e">→ Map16 RAM</text>
  </svg>
  <figcaption><strong>Fig. 02: Causal 658-Byte Integer MLP.</strong> Every tile is predicted from its local causal neighborhood and 4-bit LFSR latents, keeping Direct Page at <code>D = $0000</code> so SMW's NMI and IRQ handlers run untouched.</figcaption>
</figure>
""".strip()

    fig03_html = """
<figure class="diagram-fig">
  <svg viewBox="0 0 780 230" role="img" aria-label="60-FPS Streaming and 1-Frame MVN Ring-Buffer Wrap">
    <rect x="0" y="0" width="780" height="230" rx="12" fill="#f8fbff" stroke="#cfe0f2" stroke-width="2"/>
    <text x="20" y="28" font-family="ui-monospace,Menlo,monospace" font-size="12" font-weight="700" fill="#15803d">FIG. 03 · 60-FPS STREAMING &amp; 1-FRAME MVN RING-BUFFER WRAP (3,072 PX = 6 × 512 PX BG1)</text>
    <!-- 16-screen bar -->
    <rect x="24" y="56" width="460" height="58" rx="8" fill="#dcfce7" stroke="#15803d" stroke-width="2"/>
    <text x="254" y="80" text-anchor="middle" font-size="13" font-weight="700" fill="#14532d">Screens 0..10: Live Neural Gameplay (176 cols)</text>
    <text x="254" y="100" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="11" fill="#166534">1 tile/frame (~43.5% frame, 98.7% full 60 FPS) forged 44 cols ahead</text>
    <rect x="488" y="56" width="96" height="58" rx="8" fill="#fee2e2" stroke="#dc2626" stroke-width="2"/>
    <text x="536" y="80" text-anchor="middle" font-size="12" font-weight="700" fill="#991b1b">Screen 11</text>
    <text x="536" y="100" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="10.5" fill="#991b1b">Boss Arena</text>
    <rect x="588" y="56" width="168" height="58" rx="8" fill="#e0f2fe" stroke="#1d4ed8" stroke-width="2"/>
    <text x="672" y="80" text-anchor="middle" font-size="12" font-weight="700" fill="#1e3a8a">Screens 12..15</text>
    <text x="672" y="100" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="10.5" fill="#1d4ed8">Lap N+1 Buffer (64 cols)</text>
    <!-- Wrap arrow underneath -->
    <path d="M 672 118 L 672 152 L 106 152 L 106 122" fill="none" stroke="#ca8a04" stroke-width="3"/>
    <polygon points="100,126 106,115 112,126" fill="#ca8a04"/>
    <rect x="206" y="136" width="368" height="32" rx="7" fill="#fef9c3" stroke="#ca8a04" stroke-width="2"/>
    <text x="390" y="156" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="11.5" font-weight="700" fill="#713f12">1-Frame 65C816 MVN: Copy Scr 12..15 → 0..3 (-3,072 px)</text>
    <!-- Bottom pills -->
    <rect x="24" y="182" width="232" height="30" rx="6" fill="#ffffff" stroke="#cfe0f2"/>
    <text x="140" y="201" text-anchor="middle" font-size="11.5" fill="#0f1c2e"><tspan font-weight="700">0 Black Frames</tspan> · Audio Unbroken</text>
    <rect x="274" y="182" width="232" height="30" rx="6" fill="#ffffff" stroke="#cfe0f2"/>
    <text x="390" y="201" text-anchor="middle" font-size="11.5" fill="#0f1c2e"><tspan font-weight="700">Live NMI CGRAM</tspan> ($7E:0682 Biome)</text>
    <rect x="524" y="182" width="232" height="30" rx="6" fill="#ffffff" stroke="#cfe0f2"/>
    <text x="640" y="201" text-anchor="middle" font-size="11.5" fill="#0f1c2e"><tspan font-weight="700">Timer → 400</tspan> · HUD Lap +1</text>
  </svg>
  <figcaption><strong>Fig. 03: Pixel-Aligned 12-Screen Ring Buffer.</strong> Because 12 screens (<code>3,072 px</code>) is an exact multiple of the SNES <code>512 px</code> BG1 tilemap width, an <code>MVN</code> block shift loops Lap <code>N → N+1</code> with zero black frames and unbroken audio.</figcaption>
</figure>
""".strip()

    fig04_html = """
<figure class="diagram-fig">
  <svg viewBox="0 0 780 215" role="img" aria-label="SNES WRAM Memory Map and 448-Byte Battle Mech Upload">
    <rect x="0" y="0" width="780" height="215" rx="12" fill="#f8fbff" stroke="#cfe0f2" stroke-width="2"/>
    <text x="20" y="28" font-family="ui-monospace,Menlo,monospace" font-size="12" font-weight="700" fill="#dc2626">FIG. 04 · 5,500-BYTE WRAM LAYOUT ($7F:9A7C) &amp; NMI-SAFE 448 B BATTLE MECH UPLOAD</text>
    <!-- WRAM bar -->
    <rect x="20" y="48" width="250" height="54" rx="6" fill="#dcfce7" stroke="#15803d" stroke-width="2"/>
    <text x="145" y="71" text-anchor="middle" font-size="12" font-weight="700" fill="#14532d">65C816 Code (3,824 B)</text>
    <text x="145" y="90" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="10.5" fill="#166534">$7F:9A7C · 16 B Bank-$0E spare</text>
    <rect x="276" y="48" width="120" height="54" rx="6" fill="#fef9c3" stroke="#ca8a04" stroke-width="2"/>
    <text x="336" y="71" text-anchor="middle" font-size="12" font-weight="700" fill="#713f12">658 B MLP</text>
    <text x="336" y="90" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="10.5" fill="#854d0e">+ LUTs (1,228 B)</text>
    <rect x="402" y="48" width="118" height="54" rx="6" fill="#fee2e2" stroke="#dc2626" stroke-width="2"/>
    <text x="461" y="71" text-anchor="middle" font-size="12" font-weight="700" fill="#991b1b">Battle Mech</text>
    <text x="461" y="90" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="10.5" fill="#991b1b">448 B (3bpp+Pal)</text>
    <rect x="526" y="48" width="104" height="54" rx="6" fill="#e0f2fe" stroke="#1d4ed8" stroke-width="2"/>
    <text x="578" y="71" text-anchor="middle" font-size="12" font-weight="700" fill="#1e3a8a">State (8 B gap)</text>
    <text x="578" y="90" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="10.5" fill="#1d4ed8">$7F:B000..B0CF</text>
    <rect x="636" y="48" width="124" height="54" rx="6" fill="#ede9fe" stroke="#6d28d9" stroke-width="2"/>
    <text x="698" y="71" text-anchor="middle" font-size="12" font-weight="700" fill="#4c1d95">ST_GRID (2.5 KiB)</text>
    <text x="698" y="90" text-anchor="middle" font-family="ui-monospace,Menlo,monospace" font-size="10.5" fill="#5b21b6">$7F:B200..BBFF</text>
    <!-- VBlank Upload Strip -->
    <rect x="20" y="122" width="740" height="72" rx="8" fill="#0f1c2e" stroke="#334155" stroke-width="2"/>
    <text x="36" y="146" font-family="ui-monospace,Menlo,monospace" font-size="11.5" font-weight="700" fill="#facc15">BYTE-CHECKED NMI/IRQ-SAFE UPLOAD (sub_cb_upload_chr):</text>
    <text x="36" y="168" font-family="ui-monospace,Menlo,monospace" font-size="11" fill="#e2e8f0">1. Wait VBlank (D=$0000)  →  2. PHP; SEI; STZ $4200  →  3. PHD; PEA $2100; PLD (Forced Blank)</text>
    <text x="36" y="185" font-family="ui-monospace,Menlo,monospace" font-size="11" fill="#86efac">4. 18× 3bpp→4bpp VRAM ($E0..$FF) + OBJ Pal 6 ($E0)  →  5. Restore INIDISP; PLD; LDA $4210; $A1→$4200; PLP</text>
  </svg>
  <figcaption><strong>Fig. 04: Untouched WRAM Footprint &amp; Byte-Checked Forced-Blank Upload.</strong> Stage 3 checks on raw assembled bytes that Direct Page <code>D = $2100</code> executes strictly inside masked NMI/IRQ forced blank.</figcaption>
</figure>
""".strip()

    body_html = body_html.replace("<!--EXHIBIT_SLOT-->", exhibit_html, 1)
    body_html = body_html.replace("<!--FIG02_SLOT-->", fig02_html, 1)
    body_html = body_html.replace("<!--FIG03_SLOT-->", fig03_html, 1)
    body_html = body_html.replace("<!--FIG04_SLOT-->", fig04_html, 1)

    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self' 'unsafe-inline' https://platform.twitter.com; style-src 'self' 'unsafe-inline' https://platform.twitter.com; img-src 'self' data: https://pbs.twimg.com https://abs.twimg.com https://syndication.twitter.com; frame-src 'self' https://platform.twitter.com https://syndication.twitter.com https://x.com https://twitter.com; object-src 'none'; base-uri 'self'; form-action 'none';" />
  <title>{html.escape(re.sub(r"\*+", "", title))} · SMW Neural Infinite</title>
  <meta name="description" content="{html.escape(subtitle)}" />
  <style>
    :root {{
      /* 16-Bit Super Mario World Inspired Editorial Palette */
      --paper: #f4f9ff;
      --surface: #ffffff;
      --ink: #0f1c2e;
      --muted: #3b5169;
      --border: #cfe0f2;
      --sky: #1d4ed8;
      --sky-soft: #e0f2fe;
      --yoshi: #15803d;
      --yoshi-bright: #22c55e;
      --gold: #ca8a04;
      --gold-soft: #fef9c3;
      --mario-red: #dc2626;
      --code-bg: #eef5fc;
    }}
    * {{ box-sizing: border-box; }}
    html {{ background: var(--paper); color: var(--ink); scroll-behavior: smooth; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, Helvetica, Arial, sans-serif;
      font-size: 17px;
      line-height: 1.68;
      background:
        linear-gradient(180deg, #dff0ff 0px, #edf6ff 160px, var(--paper) 340px);
      color: var(--ink);
    }}
    .top-stripe {{
      height: 5px;
      background: linear-gradient(90deg, var(--mario-red) 0% 25%, var(--gold) 25% 50%, var(--yoshi-bright) 50% 75%, var(--sky) 75% 100%);
    }}
    .wrap {{
      max-width: 840px;
      margin: 0 auto;
      padding: 20px 24px 72px;
    }}
    .masthead {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
      padding-bottom: 14px;
      margin-bottom: 26px;
      border-bottom: 2px solid var(--border);
      font-size: 13.5px;
      color: var(--muted);
    }}
    .brand {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      font-weight: 800;
      letter-spacing: 0.04em;
      color: var(--ink);
      text-decoration: none;
    }}
    .brand-dot {{
      width: 12px;
      height: 12px;
      border-radius: 3px;
      background: var(--yoshi-bright);
      border: 2px solid var(--yoshi);
      box-shadow: 2px 2px 0 var(--gold);
      display: inline-block;
    }}
    .masthead a {{ color: var(--sky); text-decoration: none; font-weight: 600; }}
    .masthead a:hover {{ text-decoration: underline; }}
    h1 {{
      font-size: clamp(1.9rem, 3.6vw, 2.55rem);
      line-height: 1.16;
      letter-spacing: -0.02em;
      margin: 0 0 14px;
      color: var(--ink);
    }}
    .subtitle {{
      font-size: 1.12rem;
      line-height: 1.5;
      color: var(--muted);
      margin: 0 0 28px;
      padding-left: 14px;
      border-left: 4px solid var(--yoshi-bright);
    }}
    h2 {{
      font-size: 1.48rem;
      line-height: 1.28;
      margin: 42px 0 14px;
      padding-bottom: 6px;
      border-bottom: 2px solid var(--border);
      color: var(--ink);
    }}
    h3 {{
      font-size: 1.15rem;
      margin: 28px 0 10px;
      color: var(--yoshi);
    }}
    p {{ margin: 0 0 16px; }}
    ul, ol {{ margin: 0 0 18px; padding-left: 22px; }}
    li {{ margin-bottom: 8px; }}
    a {{ color: var(--sky); text-underline-offset: 2px; }}
    code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 0.88em;
      background: var(--code-bg);
      color: #0b3b75;
      padding: 2px 6px;
      border-radius: 5px;
      border: 1px solid #d5e4f5;
    }}
    pre {{
      background: #0f1c2e;
      color: #e6f0ff;
      padding: 16px 18px;
      border-radius: 10px;
      overflow-x: auto;
      border: 2px solid #243b55;
      margin: 18px 0 22px;
      font-size: 13.5px;
      line-height: 1.55;
    }}
    pre code {{
      background: transparent;
      color: inherit;
      border: none;
      padding: 0;
      font-size: inherit;
    }}
    hr {{
      border: none;
      border-top: 2px dashed var(--border);
      margin: 34px 0;
    }}
    .exhibit {{
      margin: 28px 0 34px;
      background: var(--surface);
      border: 2px solid var(--border);
      border-top: 4px solid var(--sky);
      border-radius: 14px;
      overflow: hidden;
      box-shadow: 0 10px 28px rgba(15, 28, 46, 0.08);
    }}
    .exhibit-frame {{
      width: 100%;
      background: #0b1628;
    }}
    .exhibit-frame iframe {{
      width: 100%;
      height: 1080px;
      border: 0;
      display: block;
    }}
    .exhibit-bar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
      padding: 10px 16px;
      background: #eef6ff;
      border-top: 1px solid var(--border);
      border-bottom: 1px solid var(--border);
      font-size: 13px;
    }}
    .exhibit-badge {{
      font-weight: 700;
      color: var(--yoshi);
      letter-spacing: 0.03em;
    }}
    .exhibit-open {{
      font-weight: 700;
      color: var(--sky);
      text-decoration: none;
    }}
    .exhibit-open:hover {{ text-decoration: underline; }}
    .exhibit figcaption {{
      padding: 12px 16px;
      font-size: 14px;
      line-height: 1.5;
      color: var(--muted);
      background: var(--surface);
    }}
    .video-cta {{
      margin: 24px 0 26px;
      padding: 18px 20px;
      border-radius: 14px;
      background: linear-gradient(135deg, #0f1c2e 0%, #1b365d 100%);
      border: 2px solid var(--gold);
      color: #f8fbff;
      box-shadow: 0 10px 26px rgba(15, 28, 46, 0.16);
    }}
    .video-cta-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 14px;
      flex-wrap: wrap;
      margin-bottom: 14px;
    }}
    .video-cta-divider {{
      height: 1px;
      background: rgba(250, 204, 21, 0.35);
      margin: 18px 0 4px;
    }}
    .x-embed-wrap {{
      display: flex;
      justify-content: center;
      min-height: 180px;
    }}
    .x-embed-wrap blockquote.twitter-tweet {{
      margin: 0 auto;
      padding: 14px 16px;
      max-width: 550px;
      border-radius: 10px;
      background: rgba(15, 28, 46, 0.72);
      border: 1px solid rgba(255, 255, 255, 0.18);
      color: #e2e8f0;
      font-size: 14px;
      line-height: 1.5;
    }}
    .x-embed-wrap blockquote.twitter-tweet a {{
      color: #fde047;
      font-weight: 700;
    }}
    .video-cta-kicker {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.05em;
      color: #fde047;
      margin-bottom: 4px;
    }}
    .video-cta-title {{
      font-size: 1.08rem;
      font-weight: 800;
      margin-bottom: 3px;
    }}
    .video-cta-sub {{
      font-size: 13.5px;
      color: #cfe4ff;
      line-height: 1.45;
    }}
    .video-cta-sub code {{
      background: rgba(255, 255, 255, 0.12);
      color: #fef08a;
      border-color: rgba(255, 255, 255, 0.22);
    }}
    .video-cta-btn {{
      display: inline-block;
      padding: 10px 18px;
      border-radius: 9px;
      background: #facc15;
      color: #0f1c2e;
      font-weight: 800;
      font-size: 14px;
      text-decoration: none;
      white-space: nowrap;
      border: 2px solid #0f1c2e;
    }}
    .video-cta-btn:hover {{ background: #fde047; }}
    .diagram-fig {{
      margin: 22px 0 26px;
      background: var(--surface);
      border: 1.5px solid var(--border);
      border-radius: 12px;
      padding: 12px 14px 10px;
      box-shadow: 0 4px 14px rgba(15, 28, 46, 0.05);
    }}
    .diagram-fig svg {{
      width: 100%;
      height: auto;
      display: block;
    }}
    .diagram-fig figcaption {{
      margin-top: 10px;
      font-size: 13.5px;
      line-height: 1.5;
      color: var(--muted);
    }}
    .table-wrap {{
      width: 100%;
      overflow-x: auto;
      margin: 20px 0 24px;
      border: 1.5px solid var(--border);
      border-radius: 10px;
      background: var(--surface);
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 14px;
      line-height: 1.45;
    }}
    thead th {{
      background: #e6f2ff;
      color: var(--ink);
      font-weight: 700;
      font-size: 12.5px;
      text-align: left;
      padding: 8px 10px;
      border-bottom: 2px solid var(--border);
    }}
    tbody td {{
      padding: 9px 12px;
      border-bottom: 1px solid #e6eff8;
      vertical-align: top;
      overflow-wrap: break-word;
    }}
    tbody td code {{
      white-space: nowrap;
      font-size: 12px;
    }}
    tbody td code {{
      overflow-wrap: anywhere;
    }}
    tbody tr:last-child td {{ border-bottom: none; }}
    tbody tr:nth-child(even) {{ background: #fafdff; }}
    .site-footer {{
      margin-top: 52px;
      padding-top: 18px;
      border-top: 2px solid var(--border);
      font-size: 13.5px;
      color: var(--muted);
      display: flex;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 10px;
    }}
    @media (max-width: 780px) {{
      .wrap {{ padding: 16px 16px 56px; }}
      body {{ font-size: 16px; }}
      table {{ font-size: 13px; }}
      thead th, tbody td {{ padding: 8px 9px; }}
    }}
  </style>
</head>
<body>
  <div class="top-stripe" aria-hidden="true"></div>
  <main class="wrap">
    <header class="masthead">
      <a class="brand" href="./"><span class="brand-dot" aria-hidden="true"></span>SMW NEURAL INFINITE</a>
      <span>By Marsmensch · ~8 min read · <a href="https://github.com/mars-llm/smw-neural-infinite" target="_blank" rel="noopener">GitHub (MIT) ↗</a></span>
    </header>

    <article>
      <h1>{render_inline(title)}</h1>
      <p class="subtitle">{render_inline(subtitle)}</p>
      {body_html}
    </article>

    <footer class="site-footer">
      <span>MIT License · Copyright (c) 2026 Marsmensch · 100% Clean-Room (0 ROMs)</span>
      <span>Not affiliated with Nintendo. Super Mario World™ &amp; SNES™ are trademarks of Nintendo Co., Ltd.</span>
    </footer>
  </main>

  <script>
    (function () {{
      const frame = document.getElementById("smw-exhibit-frame");
      window.addEventListener("message", (ev) => {{
        if (!ev.data || ev.data.type !== "smw-embed-height") return;
        const h = Number(ev.data.height);
        if (Number.isFinite(h) && h >= 400 && h <= 3600) {{
          frame.style.height = Math.ceil(h) + "px";
        }}
      }});
    }})();
  </script>
</body>
</html>
"""

    (out_dir / "index.html").write_text(page_html, encoding="utf-8")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    print(f"[OK] Built SMW GitHub Pages site at {out_dir} (index.html={len(page_html):,} B, app/ staged with ?v={v_core}/{v_app}/{v_bin})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build unified SMW-themed GitHub Pages site.")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "site")
    parser.add_argument("--force", action="store_true", help="Allow deleting an existing non-site output directory.")
    args = parser.parse_args()
    build_site(args.out, force=args.force)


if __name__ == "__main__":
    main()
