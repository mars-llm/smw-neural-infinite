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
            out.append(f"<h2>{render_inline(stripped[3:].strip())}</h2>")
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


def build_site(out_dir: Path) -> None:
    article_md = REPO_ROOT / "docs" / "article" / "endless_neural_smw_article.md"
    web_dir = REPO_ROOT / "web"
    if not article_md.is_file():
        raise FileNotFoundError(f"Missing article markdown: {article_md}")

    if out_dir.exists():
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
<figure class="exhibit" id="interactive-exhibit">
  <div class="exhibit-frame">
    <iframe
      id="smw-exhibit-frame"
      src="./app/index.html?v={v_embed}"
      title="SMW Neural Infinite — Live 658-Byte Neural Stage Inspector &amp; Client-Side Patcher"
      loading="eager"
      scrolling="no"
    ></iframe>
  </div>
  <div class="exhibit-bar">
    <span class="exhibit-badge">LIVE 658-BYTE MLP EXHIBIT · 0 UPLOADS</span>
    <a class="exhibit-open" href="./app/index.html" target="_blank" rel="noopener">Open Full-Screen App ↗</a>
  </div>
  <figcaption>
    <strong>Fig. 01 — Interactive 12-Screen Neural Inspector &amp; Client-Side ROM Patcher.</strong>
    Scrub all 12 screens across 4 SMW biomes using the exact shipped 658-byte INT8 weights, or drop your own legally dumped USA Rev 0 <code>.sfc</code>/<code>.smc</code> ROM to patch locally or play in-browser.
  </figcaption>
</figure>
""".strip()

    body_html = body_html.replace("<!--EXHIBIT_SLOT-->", exhibit_html, 1)

    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src 'self'; object-src 'none'; base-uri 'self'; form-action 'none';" />
  <title>{html.escape(re.sub(r"\*+", "", title))} — SMW Neural Infinite</title>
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
      text-align: left;
      padding: 10px 12px;
      border-bottom: 2px solid var(--border);
    }}
    tbody td {{
      padding: 9px 12px;
      border-bottom: 1px solid #e6eff8;
      vertical-align: top;
      overflow-wrap: break-word;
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
    args = parser.parse_args()
    build_site(args.out)


if __name__ == "__main__":
    main()
