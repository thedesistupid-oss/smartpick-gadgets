"""Zero-dependency static site generator for modern, colorful graphic-rich blogs.

Reads Markdown files from `posts/` and `pages/`, applies `config.json`,
and outputs complete static HTML, CSS, `sitemap.xml`, `robots.txt`, and `rss.xml`
into `docs/` (ready for GitHub Pages or Cloudflare Pages).
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).parent
CONFIG_PATH = ROOT / "config.json"
POSTS_DIR = ROOT / "posts"
PAGES_DIR = ROOT / "pages"
OUT_DIR = ROOT / "docs"

PALETTE = ["#2563eb", "#10b981", "#ef4444"]


def load_config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def parse_frontmatter(raw: str) -> tuple[dict, str]:
    """Parse simple YAML-like frontmatter delimited by --- lines."""
    raw = raw.lstrip("\ufeff")
    if not raw.startswith("---"):
        return {}, raw
    parts = raw.split("---", 2)
    if len(parts) < 3:
        return {}, raw
    meta_block, body = parts[1], parts[2]
    meta: dict = {}
    for line in meta_block.strip().splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key = key.strip().lower()
        val = val.strip().strip('"').strip("'")
        if key == "tags":
            meta[key] = [t.strip() for t in val.strip("[]").split(",") if t.strip()]
        else:
            meta[key] = val
    return meta, body.strip()


def inline_md(text: str, base_path: str = "") -> str:
    """Convert inline Markdown (links, bold, italic, code) to HTML."""
    escaped = html.escape(text, quote=False)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(
        r"!\[([^\]]*)\]\(([^)]+)\)",
        r'<img src="\2" alt="\1" loading="lazy" />',
        escaped,
    )

    def _link_repl(match: re.Match) -> str:
        label, url = match.group(1), match.group(2)
        if url.startswith("http://") or url.startswith("https://"):
            return f'<a href="{url}" target="_blank" rel="noopener noreferrer nofollow">{label}</a>'
        if url.startswith("/"):
            return f'<a href="{base_path}{url}">{label}</a>'
        return f'<a href="{url}">{label}</a>'

    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link_repl, escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", escaped)
    return escaped


def md_to_html(md: str, base_path: str = "") -> str:
    """Convert Markdown text into clean semantic HTML."""
    lines = md.splitlines()
    out: list[str] = []
    i = 0
    in_ul = False
    in_ol = False
    in_code = False
    code_lines: list[str] = []

    def close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            close_lists()
            if not in_code:
                in_code = True
                code_lines = []
            else:
                out.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
                in_code = False
            i += 1
            continue

        if in_code:
            code_lines.append(line)
            i += 1
            continue

        if not stripped:
            close_lists()
            i += 1
            continue

        if stripped in ("---", "***", "___"):
            close_lists()
            out.append("<hr />")
            i += 1
            continue

        if "|" in stripped and i + 1 < len(lines) and re.match(r"^\|?[\s:-]+\|", lines[i + 1].strip()):
            close_lists()
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            out.append('<div class="table-wrap"><table><thead><tr>')
            for h in headers:
                out.append(f"<th>{inline_md(h, base_path)}</th>")
            out.append("</tr></thead><tbody>")
            i += 2
            while i < len(lines) and "|" in lines[i].strip():
                row = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                out.append("<tr>")
                for cell in row:
                    out.append(f"<td>{inline_md(cell, base_path)}</td>")
                out.append("</tr>")
                i += 1
            out.append("</tbody></table></div>")
            continue

        h_match = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if h_match:
            close_lists()
            level = len(h_match.group(1))
            text = h_match.group(2).strip()
            anchor = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
            out.append(f'<h{level} id="{anchor}">{inline_md(text, base_path)}</h{level}>')
            i += 1
            continue

        if stripped.startswith(">"):
            close_lists()
            quote_text = stripped.lstrip(">").strip()
            out.append(f"<blockquote><p>{inline_md(quote_text, base_path)}</p></blockquote>")
            i += 1
            continue

        ul_match = re.match(r"^[-*+]\s+(.+)$", stripped)
        if ul_match:
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{inline_md(ul_match.group(1), base_path)}</li>")
            i += 1
            continue

        ol_match = re.match(r"^\d+\.\s+(.+)$", stripped)
        if ol_match:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{inline_md(ol_match.group(1), base_path)}</li>")
            i += 1
            continue

        close_lists()
        para_lines = [stripped]
        while i + 1 < len(lines):
            nxt = lines[i + 1].strip()
            if (
                not nxt
                or nxt.startswith("#")
                or nxt.startswith(">")
                or nxt.startswith("```")
                or re.match(r"^[-*+]\s+", nxt)
                or re.match(r"^\d+\.\s+", nxt)
                or ("|" in nxt and i + 2 < len(lines) and re.match(r"^\|?[\s:-]+\|", lines[i + 2].strip()))
            ):
                break
            para_lines.append(nxt)
            i += 1
        out.append(f"<p>{inline_md(' '.join(para_lines), base_path)}</p>")
        i += 1

    close_lists()
    return "\n".join(out)


def estimate_reading_time(text: str) -> int:
    words = len(re.findall(r"\w+", text))
    return max(1, round(words / 200))


def hero_svg(site_name: str) -> str:
    """Crisp colorful vector graphic in Blue, Green, Red, Black & White for the hero."""
    name_l = site_name.lower()
    if "ev" in name_l or "volt" in name_l:
        center_icon = (
            '<rect x="115" y="70" width="90" height="60" rx="14" fill="#10b981" stroke="#ffffff" stroke-width="3"/>'
            '<polygon points="163,82 146,104 159,104 154,120 175,97 161,97" fill="#ffffff"/>'
            '<circle cx="95" cy="142" r="14" fill="#2563eb" stroke="#ffffff" stroke-width="3"/>'
            '<circle cx="225" cy="142" r="14" fill="#ef4444" stroke="#ffffff" stroke-width="3"/>'
        )
    elif "ai" in name_l or "stack" in name_l:
        center_icon = (
            '<circle cx="160" cy="100" r="34" fill="#2563eb" stroke="#ffffff" stroke-width="3"/>'
            '<circle cx="100" cy="65" r="14" fill="#10b981" stroke="#ffffff" stroke-width="2.5"/>'
            '<circle cx="220" cy="65" r="14" fill="#ef4444" stroke="#ffffff" stroke-width="2.5"/>'
            '<circle cx="100" cy="135" r="14" fill="#ef4444" stroke="#ffffff" stroke-width="2.5"/>'
            '<circle cx="220" cy="135" r="14" fill="#10b981" stroke="#ffffff" stroke-width="2.5"/>'
            '<line x1="112" y1="73" x2="132" y2="85" stroke="#ffffff" stroke-width="2.5"/>'
            '<line x1="208" y1="73" x2="188" y2="85" stroke="#ffffff" stroke-width="2.5"/>'
            '<line x1="112" y1="127" x2="132" y2="115" stroke="#ffffff" stroke-width="2.5"/>'
            '<line x1="208" y1="127" x2="188" y2="115" stroke="#ffffff" stroke-width="2.5"/>'
            '<path d="M160 82 L165 95 L178 100 L165 105 L160 118 L155 105 L142 100 L155 95 Z" fill="#ffffff"/>'
        )
    else:
        center_icon = (
            '<rect x="95" y="58" width="130" height="84" rx="14" fill="#111827" stroke="#ffffff" stroke-width="3"/>'
            '<rect x="108" y="72" width="48" height="56" rx="8" fill="#2563eb"/>'
            '<rect x="166" y="72" width="46" height="24" rx="6" fill="#10b981"/>'
            '<rect x="166" y="104" width="46" height="24" rx="6" fill="#ef4444"/>'
        )
    return f"""<svg viewBox="0 0 320 200" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{html.escape(site_name)} graphic">
  <rect x="6" y="6" width="308" height="188" rx="22" fill="#0b0f19" stroke="#1e293b" stroke-width="2"/>
  <circle cx="52" cy="44" r="24" fill="#2563eb" opacity="0.35"/>
  <circle cx="272" cy="156" r="28" fill="#ef4444" opacity="0.32"/>
  <circle cx="268" cy="44" r="18" fill="#10b981" opacity="0.35"/>
  <path d="M24 166 Q90 132 160 154 T296 138" fill="none" stroke="#2563eb" stroke-width="3" opacity="0.7"/>
  <path d="M24 176 Q100 148 175 168 T296 156" fill="none" stroke="#10b981" stroke-width="2.5" opacity="0.65"/>
  {center_icon}
</svg>"""


def card_svg(idx: int, category: str) -> str:
    """Generate a vibrant, distinct vector cover graphic per post card."""
    c1 = PALETTE[idx % 3]
    c2 = PALETTE[(idx + 1) % 3]
    c3 = PALETTE[(idx + 2) % 3]
    cat_label = html.escape(category.upper()[:16])
    pattern = idx % 3
    if pattern == 0:
        shapes = (
            f'<circle cx="265" cy="42" r="46" fill="{c1}" opacity="0.9"/>'
            f'<circle cx="220" cy="96" r="30" fill="{c2}" opacity="0.9"/>'
            f'<rect x="24" y="24" width="54" height="54" rx="14" fill="{c3}"/>'
            f'<rect x="38" y="38" width="26" height="26" rx="7" fill="#ffffff"/>'
        )
    elif pattern == 1:
        shapes = (
            f'<polygon points="230,18 302,126 158,126" fill="{c2}" opacity="0.9"/>'
            f'<circle cx="274" cy="42" r="22" fill="{c3}"/>'
            f'<rect x="24" y="26" width="96" height="16" rx="8" fill="{c1}"/>'
            f'<rect x="24" y="52" width="64" height="16" rx="8" fill="#ffffff" opacity="0.85"/>'
        )
    else:
        shapes = (
            f'<rect x="198" y="20" width="96" height="96" rx="22" fill="{c1}" transform="rotate(10 246 68)"/>'
            f'<circle cx="220" cy="88" r="26" fill="{c3}"/>'
            f'<circle cx="52" cy="54" r="26" fill="{c2}"/>'
            f'<circle cx="52" cy="54" r="10" fill="#ffffff"/>'
        )
    return f"""<svg class="card-art" viewBox="0 0 320 132" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <rect width="320" height="132" fill="#0b0f19"/>
  <path d="M0 112 Q90 80 175 108 T320 88 L320 132 L0 132 Z" fill="#111827"/>
  {shapes}
  <rect x="20" y="96" width="128" height="22" rx="11" fill="#ffffff"/>
  <text x="84" y="111" text-anchor="middle" font-family="Plus Jakarta Sans, Arial, sans-serif" font-size="10.5" font-weight="800" fill="#0b0f19">{cat_label}</text>
</svg>"""


def build_css(accent: str) -> str:
    return f""":root {{
  --blue: #2563eb;
  --green: #10b981;
  --red: #ef4444;
  --black: #0b0f19;
  --white: #ffffff;
  --accent: {accent};
  --bg: #f1f5f9;
  --text: #0b0f19;
  --muted: #475569;
  --border: #e2e8f0;
  --radius: 18px;
}}
* {{ box-sizing: border-box; }}
html {{ scroll-behavior: smooth; }}
body {{
  margin: 0;
  font-family: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  color: var(--text);
  background: var(--bg);
  line-height: 1.72;
  -webkit-font-smoothing: antialiased;
}}
a {{ color: var(--blue); text-decoration: none; }}
a:hover {{ text-decoration: underline; }}
.container {{ max-width: 1100px; margin: 0 auto; padding: 0 22px; }}
.article-wrap {{ max-width: 800px; margin: 0 auto; }}

/* Top Rainbow Bar (Blue, Green, Red) */
.top-stripe {{
  height: 4px;
  background: linear-gradient(90deg, var(--blue), var(--green), var(--red));
}}

/* Black Glass Header */
header {{
  background: var(--black);
  color: var(--white);
  position: sticky;
  top: 0;
  z-index: 50;
  border-bottom: 1px solid #1e293b;
}}
.nav-inner {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 0;
  gap: 16px;
  flex-wrap: wrap;
}}
.brand {{
  display: inline-flex;
  align-items: center;
  gap: 11px;
  font-weight: 800;
  font-size: 1.2rem;
  letter-spacing: -0.02em;
  color: var(--white);
}}
.brand:hover {{ text-decoration: none; }}
.brand-badge {{
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: linear-gradient(135deg, var(--blue), var(--green) 55%, var(--red));
  color: var(--white);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-weight: 800;
  font-size: 1rem;
  box-shadow: 0 4px 14px rgba(37, 99, 235, 0.4);
}}
.nav-links {{ display: flex; gap: 22px; font-size: 0.94rem; align-items: center; }}
.nav-links a {{ color: #cbd5e1; font-weight: 600; transition: color 0.15s ease; }}
.nav-links a:hover {{ color: var(--white); text-decoration: none; }}

/* Bold Dark Hero with Graphic */
.hero {{
  margin: 26px 0 36px;
  padding: 38px 36px;
  border-radius: 24px;
  background: radial-gradient(circle at top right, rgba(37, 99, 235, 0.25), transparent 45%),
              radial-gradient(circle at bottom left, rgba(16, 185, 129, 0.2), transparent 45%),
              var(--black);
  color: var(--white);
  display: grid;
  grid-template-columns: 1.35fr 1fr;
  gap: 28px;
  align-items: center;
  box-shadow: 0 18px 40px rgba(11, 15, 25, 0.22);
}}
.hero-pill {{
  display: inline-flex;
  align-items: center;
  gap: 8px;
  background: rgba(255, 255, 255, 0.1);
  border: 1px solid rgba(255, 255, 255, 0.2);
  color: var(--white);
  font-size: 0.78rem;
  font-weight: 700;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  padding: 5px 13px;
  border-radius: 999px;
  margin-bottom: 14px;
}}
.hero-pill::before {{
  content: "";
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--green);
}}
.hero h1 {{
  margin: 0 0 12px;
  font-size: clamp(1.75rem, 3.1vw, 2.5rem);
  line-height: 1.16;
  letter-spacing: -0.03em;
  color: var(--white);
}}
.hero p {{
  margin: 0 0 20px;
  color: #cbd5e1;
  font-size: 1.03rem;
}}
.trust-strip {{
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}}
.trust-chip {{
  font-size: 0.82rem;
  font-weight: 700;
  padding: 5px 12px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.08);
  color: var(--white);
  border: 1px solid rgba(255, 255, 255, 0.14);
}}
.trust-chip.c-0 {{ border-color: rgba(37, 99, 235, 0.6); color: #93c5fd; }}
.trust-chip.c-1 {{ border-color: rgba(16, 185, 129, 0.6); color: #6ee7b7; }}
.trust-chip.c-2 {{ border-color: rgba(239, 68, 68, 0.6); color: #fca5a5; }}
.hero-graphic svg {{ width: 100%; height: auto; display: block; }}

/* Section heading */
.section-head {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 18px;
}}
.section-head h2 {{
  margin: 0;
  font-size: 1.35rem;
  font-weight: 800;
  letter-spacing: -0.02em;
}}
.count-pill {{
  font-size: 0.82rem;
  font-weight: 700;
  background: var(--black);
  color: var(--white);
  padding: 4px 12px;
  border-radius: 999px;
}}

/* Colorful Post Cards */
.grid {{
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(310px, 1fr));
  gap: 24px;
  margin-bottom: 64px;
}}
.card {{
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
  background: var(--white);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  box-shadow: 0 6px 18px rgba(11, 15, 25, 0.05);
  transition: transform 0.18s ease, box-shadow 0.18s ease;
}}
.card:hover {{
  transform: translateY(-5px);
  box-shadow: 0 18px 34px rgba(11, 15, 25, 0.12);
}}
.card-art {{ width: 100%; height: auto; display: block; }}
.card-body {{
  padding: 20px 22px 22px;
  display: flex;
  flex-direction: column;
  flex-grow: 1;
  justify-content: space-between;
}}
.badge {{
  display: inline-block;
  font-size: 0.72rem;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--white);
  padding: 4px 10px;
  border-radius: 999px;
  margin-bottom: 10px;
}}
.badge-0 {{ background: var(--blue); }}
.badge-1 {{ background: var(--green); }}
.badge-2 {{ background: var(--red); }}

.card h3 {{ margin: 0 0 10px; font-size: 1.2rem; line-height: 1.32; letter-spacing: -0.015em; }}
.card h3 a {{ color: var(--black); }}
.card h3 a:hover {{ color: var(--blue); text-decoration: none; }}
.card p {{ margin: 0 0 18px; color: var(--muted); font-size: 0.94rem; }}
.card-foot {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  font-size: 0.84rem;
  color: var(--muted);
  font-weight: 600;
}}
.read-more a {{
  color: var(--white);
  background: var(--black);
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 0.8rem;
  font-weight: 700;
}}
.read-more a:hover {{ background: var(--blue); text-decoration: none; }}

/* Article Page */
.article-card {{
  background: var(--white);
  border: 1px solid var(--border);
  border-radius: 22px;
  padding: 36px 40px;
  margin: 30px 0 40px;
  box-shadow: 0 10px 28px rgba(11, 15, 25, 0.06);
}}
.article-hero-art {{
  margin: 18px 0 22px;
  border-radius: 16px;
  overflow: hidden;
  border: 1px solid var(--border);
}}
.article-hero-art svg {{ width: 100%; height: auto; display: block; }}
.breadcrumb {{ font-size: 0.85rem; color: var(--muted); margin-bottom: 12px; font-weight: 600; }}
.breadcrumb a {{ color: var(--blue); }}
.article-card h1 {{
  font-size: clamp(1.75rem, 3vw, 2.35rem);
  line-height: 1.2;
  letter-spacing: -0.025em;
  margin: 8px 0 12px;
  color: var(--black);
}}
.meta {{ font-size: 0.88rem; color: var(--muted); font-weight: 600; }}
.disclosure {{
  background: #eff6ff;
  border-left: 4px solid var(--blue);
  padding: 13px 16px;
  border-radius: 8px;
  font-size: 0.88rem;
  color: #1e3a8a;
  margin: 20px 0 26px;
}}
.article-card h2 {{
  margin-top: 34px;
  margin-bottom: 12px;
  font-size: 1.42rem;
  letter-spacing: -0.02em;
  color: var(--black);
  padding-bottom: 6px;
  border-bottom: 2px solid var(--bg);
}}
.article-card h3 {{ margin-top: 24px; margin-bottom: 8px; font-size: 1.15rem; color: var(--black); }}
.article-card ul, .article-card ol {{ padding-left: 22px; }}
.article-card li {{ margin-bottom: 8px; }}
.article-card img {{ max-width: 100%; border-radius: 12px; margin: 18px 0; }}
.article-card hr {{ border: 0; border-top: 1px solid var(--border); margin: 28px 0; }}
blockquote {{
  margin: 22px 0;
  padding: 15px 20px;
  border-left: 4px solid var(--green);
  background: #ecfdf5;
  border-radius: 0 12px 12px 0;
  color: #065f46;
  font-weight: 600;
}}
blockquote p {{ margin: 0; }}
.table-wrap {{
  overflow-x: auto;
  margin: 22px 0;
  border: 1px solid var(--border);
  border-radius: 12px;
}}
table {{ width: 100%; border-collapse: collapse; font-size: 0.94rem; }}
th {{
  background: var(--black);
  color: var(--white);
  font-weight: 700;
  padding: 12px 14px;
  text-align: left;
}}
td {{ border-bottom: 1px solid var(--border); padding: 12px 14px; text-align: left; }}
tr:last-child td {{ border-bottom: 0; }}
tr:nth-child(even) td {{ background: #f8fafc; }}
code {{ background: #f1f5f9; padding: 2px 6px; border-radius: 5px; font-size: 0.88em; color: var(--red); font-weight: 600; }}
pre {{
  background: var(--black);
  color: #f8fafc;
  padding: 18px;
  border-radius: 12px;
  overflow-x: auto;
  font-size: 0.9rem;
  border-left: 4px solid var(--red);
}}
pre code {{ background: transparent; padding: 0; color: inherit; font-weight: 400; }}

.author-box {{
  margin-top: 36px;
  padding: 20px 22px;
  background: var(--black);
  color: var(--white);
  border-radius: 14px;
  font-size: 0.92rem;
}}
.author-box strong {{ display: block; margin-bottom: 4px; color: var(--green); font-size: 1rem; }}
.author-box p {{ margin: 0; color: #cbd5e1; }}

.more-guides {{ margin: 0 0 56px; }}
.more-guides h2 {{ font-size: 1.28rem; font-weight: 800; margin-bottom: 16px; }}

/* Footer */
footer {{
  background: var(--black);
  color: #cbd5e1;
  padding: 0 0 32px;
  font-size: 0.9rem;
}}
.footer-inner-wrap {{ padding-top: 40px; }}
.footer-grid {{
  display: grid;
  grid-template-columns: 2fr 1fr 1fr;
  gap: 28px;
  margin-bottom: 28px;
}}
.footer-brand {{ font-weight: 800; font-size: 1.15rem; color: var(--white); margin-bottom: 8px; }}
.footer-desc {{ color: #94a3b8; margin: 0; max-width: 340px; font-size: 0.88rem; }}
.footer-col h4 {{ color: var(--white); margin: 0 0 10px; font-size: 0.88rem; text-transform: uppercase; letter-spacing: 0.05em; }}
.footer-col a {{ display: block; color: #94a3b8; margin-bottom: 7px; font-size: 0.88rem; }}
.footer-col a:hover {{ color: var(--white); text-decoration: none; }}
.footer-bottom {{
  border-top: 1px solid #1e293b;
  padding-top: 18px;
  color: #64748b;
  font-size: 0.84rem;
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}}

@media (max-width: 780px) {{
  .hero {{ grid-template-columns: 1fr; padding: 26px 22px; }}
  .article-card {{ padding: 24px 20px; border-radius: 16px; }}
  .footer-grid {{ grid-template-columns: 1fr; }}
}}
"""


def render_layout(
    cfg: dict,
    title: str,
    description: str,
    canonical: str,
    body_html: str,
    og_type: str = "website",
    base_path: str = "",
) -> str:
    site_name = html.escape(cfg["site_name"])
    safe_title = html.escape(title)
    safe_desc = html.escape(description)
    year = dt.date.today().year
    home_href = f"{base_path}/" if base_path else "/"
    initial = html.escape(cfg["site_name"][:1].upper())
    return f"""<!DOCTYPE html>
<html lang="{html.escape(cfg.get('language', 'en'))}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_title}</title>
  <meta name="description" content="{safe_desc}" />
  <link rel="canonical" href="{html.escape(canonical)}" />
  <meta property="og:type" content="{og_type}" />
  <meta property="og:title" content="{safe_title}" />
  <meta property="og:description" content="{safe_desc}" />
  <meta property="og:url" content="{html.escape(canonical)}" />
  <meta property="og:site_name" content="{site_name}" />
  <meta name="twitter:card" content="summary_large_image" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet" />
  <link rel="alternate" type="application/rss+xml" title="{site_name} RSS" href="{base_path}/rss.xml" />
  <link rel="stylesheet" href="{base_path}/style.css?v={int(time.time())}" />
</head>
<body>
  <div class="top-stripe"></div>
  <header>
    <div class="container nav-inner">
      <a class="brand" href="{home_href}">
        <span class="brand-badge">{initial}</span>
        <span>{site_name}</span>
      </a>
      <nav class="nav-links">
        <a href="{home_href}">Home</a>
        <a href="{base_path}/about.html">About</a>
        <a href="{base_path}/contact.html">Contact</a>
        <a href="{base_path}/affiliate-disclosure.html">Disclosure</a>
      </nav>
    </div>
  </header>
  <main class="container">
    {body_html}
  </main>
  <footer>
    <div class="top-stripe"></div>
    <div class="container footer-inner-wrap">
      <div class="footer-grid">
        <div>
          <div class="footer-brand">{site_name}</div>
          <p class="footer-desc">{html.escape(cfg['description'])}</p>
        </div>
        <div class="footer-col">
          <h4>Explore</h4>
          <a href="{home_href}">All Stories</a>
          <a href="{base_path}/about.html">About Us</a>
          <a href="{base_path}/contact.html">Contact</a>
        </div>
        <div class="footer-col">
          <h4>Legal</h4>
          <a href="{base_path}/privacy-policy.html">Privacy Policy</a>
          <a href="{base_path}/affiliate-disclosure.html">Affiliate Disclosure</a>
          <a href="{base_path}/sitemap.xml">Sitemap</a>
        </div>
      </div>
      <div class="footer-bottom">
        <span>&copy; {year} {site_name}. All rights reserved.</span>
        <span>{html.escape(cfg.get('footer_note', 'Independent notes & practical guides.'))}</span>
      </div>
    </div>
  </footer>
</body>
</html>
"""


def main() -> None:
    cfg = load_config()
    base_url = cfg["base_url"].rstrip("/")
    base_path = urlparse(base_url).path.rstrip("/")
    home_href = f"{base_path}/" if base_path else "/"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "posts").mkdir(parents=True, exist_ok=True)

    (OUT_DIR / "style.css").write_text(build_css(cfg.get("accent_color", "#2563eb")), encoding="utf-8")

    posts: list[dict] = []
    if POSTS_DIR.exists():
        for md_file in sorted(POSTS_DIR.glob("*.md")):
            raw = md_file.read_text(encoding="utf-8")
            meta, body = parse_frontmatter(raw)
            slug = meta.get("slug") or md_file.stem
            title = meta.get("title") or slug.replace("-", " ").title()
            date_str = meta.get("date") or dt.date.today().isoformat()
            desc = meta.get("description") or cfg["description"]
            category = meta.get("category") or "Guides"
            read_mins = estimate_reading_time(body)
            url_path = f"/posts/{slug}.html"
            posts.append(
                {
                    "slug": slug,
                    "title": title,
                    "date": date_str,
                    "description": desc,
                    "category": category,
                    "read_mins": read_mins,
                    "url": url_path,
                    "body": body,
                }
            )

    posts.sort(key=lambda p: p["date"], reverse=True)

    for idx, p in enumerate(posts):
        content_html = md_to_html(p["body"], base_path)
        related_cards = []
        for r_idx, other in enumerate(posts):
            if other["slug"] == p["slug"]:
                continue
            badge_cls = f"badge-{r_idx % 3}"
            related_cards.append(
                f"""<article class="card">
  {card_svg(r_idx, other['category'])}
  <div class="card-body">
    <div>
      <span class="badge {badge_cls}">{html.escape(other['category'])}</span>
      <h3><a href="{base_path}{other['url']}">{html.escape(other['title'])}</a></h3>
      <p>{html.escape(other['description'])}</p>
    </div>
    <div class="card-foot">
      <span>{other['read_mins']} min read</span>
      <span class="read-more"><a href="{base_path}{other['url']}">Read &rarr;</a></span>
    </div>
  </div>
</article>"""
            )
            if len(related_cards) >= 2:
                break

        more_html = ""
        if related_cards:
            more_html = f"""<section class="more-guides article-wrap">
  <h2>Keep Reading</h2>
  <div class="grid">{''.join(related_cards)}</div>
</section>"""

        author_name = html.escape(cfg.get("author", cfg["site_name"]))
        author_bio = html.escape(
            cfg.get(
                "author_bio",
                "Practical comparisons, real-world pricing checks, and straight-to-the-point takeaways.",
            )
        )
        badge_cls = f"badge-{idx % 3}"

        article_html = f"""<div class="article-wrap">
  <article class="article-card">
    <div class="breadcrumb"><a href="{home_href}">Home</a> &rsaquo; {html.escape(p['category'])}</div>
    <span class="badge {badge_cls}">{html.escape(p['category'])}</span>
    <h1>{html.escape(p['title'])}</h1>
    <div class="meta">Updated {html.escape(p['date'])} &bull; {p['read_mins']} min read &bull; {author_name}</div>
    <div class="article-hero-art">{card_svg(idx, p['category'])}</div>
    <div class="disclosure">{html.escape(cfg.get('affiliate_notice', ''))}</div>
    {content_html}
    <div class="author-box">
      <strong>{author_name}</strong>
      <p>{author_bio}</p>
    </div>
  </article>
</div>
{more_html}"""

        full_html = render_layout(
            cfg,
            title=f"{p['title']} | {cfg['site_name']}",
            description=p["description"],
            canonical=f"{base_url}{p['url']}",
            body_html=article_html,
            og_type="article",
            base_path=base_path,
        )
        (OUT_DIR / "posts" / f"{p['slug']}.html").write_text(full_html, encoding="utf-8")

    cards = []
    for idx, p in enumerate(posts):
        badge_cls = f"badge-{idx % 3}"
        cards.append(
            f"""<article class="card">
  {card_svg(idx, p['category'])}
  <div class="card-body">
    <div>
      <span class="badge {badge_cls}">{html.escape(p['category'])}</span>
      <h3><a href="{base_path}{p['url']}">{html.escape(p['title'])}</a></h3>
      <p>{html.escape(p['description'])}</p>
    </div>
    <div class="card-foot">
      <span>{html.escape(p['date'])} &bull; {p['read_mins']} min read</span>
      <span class="read-more"><a href="{base_path}{p['url']}">Read &rarr;</a></span>
    </div>
  </div>
</article>"""
        )

    hero_pill = html.escape(cfg.get("hero_badge", "Reviews & Guides"))
    trust_items = cfg.get("trust_items", ["Practical Picks", "No Sponsored Rankings", "Clear Comparisons"])
    trust_html = "".join(
        f'<span class="trust-chip c-{i % 3}">{html.escape(t)}</span>'
        for i, t in enumerate(trust_items)
    )

    index_body = f"""<section class="hero">
  <div>
    <span class="hero-pill">{hero_pill}</span>
    <h1>{html.escape(cfg['tagline'])}</h1>
    <p>{html.escape(cfg['description'])}</p>
    <div class="trust-strip">
      {trust_html}
    </div>
  </div>
  <div class="hero-graphic">
    {hero_svg(cfg['site_name'])}
  </div>
</section>
<div class="section-head">
  <h2>Latest Stories</h2>
  <span class="count-pill">{len(posts)} Articles</span>
</div>
<section class="grid">
  {''.join(cards) if cards else '<p>No posts published yet.</p>'}
</section>"""

    (OUT_DIR / "index.html").write_text(
        render_layout(
            cfg,
            title=f"{cfg['site_name']} - {cfg['tagline']}",
            description=cfg["description"],
            canonical=f"{base_url}/",
            body_html=index_body,
            base_path=base_path,
        ),
        encoding="utf-8",
    )

    page_urls: list[str] = ["/"]
    if PAGES_DIR.exists():
        for md_file in sorted(PAGES_DIR.glob("*.md")):
            raw = md_file.read_text(encoding="utf-8")
            meta, body = parse_frontmatter(raw)
            slug = meta.get("slug") or md_file.stem
            title = meta.get("title") or slug.replace("-", " ").title()
            desc = meta.get("description") or cfg["description"]
            body_html = f'<div class="article-wrap"><article class="article-card"><h1>{html.escape(title)}</h1>{md_to_html(body, base_path)}</article></div>'
            url_path = f"/{slug}.html"
            (OUT_DIR / f"{slug}.html").write_text(
                render_layout(
                    cfg,
                    title=f"{title} | {cfg['site_name']}",
                    description=desc,
                    canonical=f"{base_url}{url_path}",
                    body_html=body_html,
                    base_path=base_path,
                ),
                encoding="utf-8",
            )
            page_urls.append(url_path)

    (OUT_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\n\nSitemap: {base_url}/sitemap.xml\n",
        encoding="utf-8",
    )

    url_entries = []
    for u in page_urls:
        url_entries.append(f"  <url><loc>{base_url}{u}</loc></url>")
    for p in posts:
        url_entries.append(f"  <url><loc>{base_url}{p['url']}</loc><lastmod>{p['date']}</lastmod></url>")
    sitemap_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(url_entries)
        + "\n</urlset>\n"
    )
    (OUT_DIR / "sitemap.xml").write_text(sitemap_xml, encoding="utf-8")

    rss_items = []
    for p in posts[:20]:
        rss_items.append(
            f"""  <item>
    <title>{html.escape(p['title'])}</title>
    <link>{base_url}{p['url']}</link>
    <description>{html.escape(p['description'])}</description>
    <pubDate>{p['date']}</pubDate>
  </item>"""
        )
    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
  <title>{html.escape(cfg['site_name'])}</title>
  <link>{base_url}/</link>
  <description>{html.escape(cfg['description'])}</description>
{chr(10).join(rss_items)}
</channel>
</rss>
"""
    (OUT_DIR / "rss.xml").write_text(rss_xml, encoding="utf-8")
    print(f"Built {len(posts)} posts and {len(page_urls) - 1} pages into {OUT_DIR}")


if __name__ == "__main__":
    main()
