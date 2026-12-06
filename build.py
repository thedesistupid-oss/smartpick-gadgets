"""Zero-dependency static site generator for modern SEO-ready blogs.

Reads Markdown files from `posts/` and `pages/`, applies `config.json`,
and outputs complete static HTML, CSS, `sitemap.xml`, `robots.txt`, and `rss.xml`
into `docs/` (ready for GitHub Pages or Cloudflare Pages).
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).parent
CONFIG_PATH = ROOT / "config.json"
POSTS_DIR = ROOT / "posts"
PAGES_DIR = ROOT / "pages"
OUT_DIR = ROOT / "docs"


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


def build_css(accent: str) -> str:
    return f""":root {{
  --accent: {accent};
  --accent-soft: color-mix(in srgb, {accent} 10%, transparent);
  --accent-border: color-mix(in srgb, {accent} 26%, transparent);
  --bg: #f8fafc;
  --surface: #ffffff;
  --surface-alt: #f1f5f9;
  --text: #0f172a;
  --muted: #475569;
  --border: #e2e8f0;
  --radius: 16px;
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
a {{ color: var(--accent); text-decoration: none; }}
a:hover {{ text-decoration: underline; }}
.container {{ max-width: 1080px; margin: 0 auto; padding: 0 22px; }}
.article-wrap {{ max-width: 780px; margin: 0 auto; }}

/* Header */
header {{
  border-bottom: 1px solid var(--border);
  background: rgba(255, 255, 255, 0.88);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  position: sticky;
  top: 0;
  z-index: 50;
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
  gap: 10px;
  font-weight: 800;
  font-size: 1.18rem;
  letter-spacing: -0.02em;
  color: var(--text);
}}
.brand:hover {{ text-decoration: none; }}
.brand-dot {{
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: var(--accent);
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-weight: 800;
  font-size: 0.95rem;
  box-shadow: 0 4px 12px var(--accent-border);
}}
.nav-links {{ display: flex; gap: 22px; font-size: 0.94rem; align-items: center; }}
.nav-links a {{ color: var(--muted); font-weight: 600; transition: color 0.15s ease; }}
.nav-links a:hover {{ color: var(--accent); text-decoration: none; }}

/* Hero */
.hero {{
  margin: 28px 0 36px;
  padding: 44px 36px;
  border-radius: 22px;
  background: linear-gradient(135deg, #ffffff 0%, var(--accent-soft) 100%);
  border: 1px solid var(--accent-border);
  box-shadow: 0 10px 30px rgba(15, 23, 42, 0.04);
}}
.hero-pill {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: var(--surface);
  border: 1px solid var(--accent-border);
  color: var(--accent);
  font-size: 0.78rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  padding: 5px 12px;
  border-radius: 999px;
  margin-bottom: 14px;
}}
.hero h1 {{
  margin: 0 0 12px;
  font-size: clamp(1.75rem, 3.2vw, 2.55rem);
  line-height: 1.18;
  letter-spacing: -0.03em;
  color: var(--text);
}}
.hero p {{
  margin: 0 0 20px;
  color: var(--muted);
  font-size: 1.06rem;
  max-width: 660px;
}}
.trust-strip {{
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  font-size: 0.86rem;
  font-weight: 600;
  color: var(--muted);
}}
.trust-strip span {{ display: inline-flex; align-items: center; gap: 6px; }}
.trust-strip span::before {{
  content: "";
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent);
}}

/* Section heading */
.section-head {{
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 18px;
}}
.section-head h2 {{
  margin: 0;
  font-size: 1.25rem;
  letter-spacing: -0.02em;
}}
.section-head span {{ font-size: 0.88rem; color: var(--muted); font-weight: 600; }}

/* Post Grid */
.grid {{
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 22px;
  margin-bottom: 64px;
}}
.card {{
  border: 1px solid var(--border);
  border-top: 3px solid var(--accent);
  border-radius: var(--radius);
  padding: 24px;
  background: var(--surface);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
}}
.card:hover {{
  transform: translateY(-4px);
  box-shadow: 0 14px 30px rgba(15, 23, 42, 0.08);
}}
.badge {{
  display: inline-block;
  font-size: 0.74rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--accent);
  background: var(--accent-soft);
  padding: 4px 10px;
  border-radius: 999px;
  margin-bottom: 12px;
}}
.card h3 {{ margin: 0 0 10px; font-size: 1.2rem; line-height: 1.35; letter-spacing: -0.01em; }}
.card h3 a {{ color: var(--text); }}
.card h3 a:hover {{ color: var(--accent); text-decoration: none; }}
.card p {{ margin: 0 0 18px; color: var(--muted); font-size: 0.94rem; }}
.card-foot {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  font-size: 0.84rem;
  color: var(--muted);
}}
.read-more {{ font-weight: 700; color: var(--accent); }}

/* Article Page */
.article-card {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 22px;
  padding: 38px 40px;
  margin: 32px 0 40px;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.04);
}}
.breadcrumb {{
  font-size: 0.86rem;
  color: var(--muted);
  margin-bottom: 14px;
}}
.breadcrumb a {{ color: var(--muted); font-weight: 600; }}
.article-card h1 {{
  font-size: clamp(1.75rem, 3vw, 2.35rem);
  line-height: 1.22;
  letter-spacing: -0.025em;
  margin: 8px 0 14px;
}}
.meta {{ font-size: 0.88rem; color: var(--muted); font-weight: 500; }}
.disclosure {{
  background: var(--surface-alt);
  border-left: 4px solid var(--accent);
  padding: 13px 16px;
  border-radius: 8px;
  font-size: 0.88rem;
  color: var(--muted);
  margin: 22px 0 28px;
}}
.article-card h2 {{
  margin-top: 34px;
  margin-bottom: 12px;
  font-size: 1.42rem;
  letter-spacing: -0.02em;
}}
.article-card h3 {{ margin-top: 24px; margin-bottom: 8px; font-size: 1.15rem; }}
.article-card ul, .article-card ol {{ padding-left: 22px; }}
.article-card li {{ margin-bottom: 8px; }}
.article-card img {{ max-width: 100%; border-radius: 12px; margin: 18px 0; }}
.article-card hr {{ border: 0; border-top: 1px solid var(--border); margin: 28px 0; }}
blockquote {{
  margin: 22px 0;
  padding: 14px 20px;
  border-left: 4px solid var(--accent);
  background: var(--accent-soft);
  border-radius: 0 10px 10px 0;
  color: var(--text);
  font-weight: 500;
}}
blockquote p {{ margin: 0; }}
.table-wrap {{
  overflow-x: auto;
  margin: 22px 0;
  border: 1px solid var(--border);
  border-radius: 12px;
}}
table {{ width: 100%; border-collapse: collapse; font-size: 0.94rem; }}
th, td {{ border-bottom: 1px solid var(--border); padding: 12px 14px; text-align: left; }}
th {{ background: var(--surface-alt); font-weight: 700; color: var(--text); }}
tr:last-child td {{ border-bottom: 0; }}
tr:hover td {{ background: #f8fafc; }}
code {{ background: var(--surface-alt); padding: 2px 6px; border-radius: 5px; font-size: 0.88em; }}
pre {{
  background: #0f172a;
  color: #f8fafc;
  padding: 18px;
  border-radius: 12px;
  overflow-x: auto;
  font-size: 0.9rem;
}}
pre code {{ background: transparent; padding: 0; color: inherit; }}

.author-box {{
  margin-top: 36px;
  padding: 20px 22px;
  background: var(--surface-alt);
  border-radius: 14px;
  border: 1px solid var(--border);
  font-size: 0.92rem;
}}
.author-box strong {{ display: block; margin-bottom: 4px; color: var(--text); }}
.author-box p {{ margin: 0; color: var(--muted); }}

.more-guides {{ margin: 0 0 56px; }}
.more-guides h2 {{ font-size: 1.25rem; margin-bottom: 16px; }}

/* Footer */
footer {{
  background: #0f172a;
  color: #cbd5e1;
  padding: 44px 0 32px;
  font-size: 0.9rem;
}}
.footer-grid {{
  display: grid;
  grid-template-columns: 2fr 1fr 1fr;
  gap: 28px;
  margin-bottom: 28px;
}}
.footer-brand {{ font-weight: 800; font-size: 1.1rem; color: #ffffff; margin-bottom: 8px; }}
.footer-desc {{ color: #94a3b8; margin: 0; max-width: 340px; font-size: 0.88rem; }}
.footer-col h4 {{ color: #ffffff; margin: 0 0 10px; font-size: 0.9rem; text-transform: uppercase; letter-spacing: 0.04em; }}
.footer-col a {{ display: block; color: #94a3b8; margin-bottom: 7px; font-size: 0.88rem; }}
.footer-col a:hover {{ color: #ffffff; text-decoration: none; }}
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

@media (max-width: 700px) {{
  .hero {{ padding: 28px 22px; }}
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
  <link rel="stylesheet" href="{base_path}/style.css" />
</head>
<body>
  <header>
    <div class="container nav-inner">
      <a class="brand" href="{home_href}">
        <span class="brand-dot">{initial}</span>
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
    <div class="container">
      <div class="footer-grid">
        <div>
          <div class="footer-brand">{site_name}</div>
          <p class="footer-desc">{html.escape(cfg['description'])}</p>
        </div>
        <div class="footer-col">
          <h4>Explore</h4>
          <a href="{home_href}">All Guides</a>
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

    # First pass: collect post metadata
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

    # Render each post with "More Guides" links
    for p in posts:
        content_html = md_to_html(p["body"], base_path)
        related_cards = []
        for other in posts:
            if other["slug"] == p["slug"]:
                continue
            related_cards.append(
                f"""<article class="card">
  <div>
    <span class="badge">{html.escape(other['category'])}</span>
    <h3><a href="{base_path}{other['url']}">{html.escape(other['title'])}</a></h3>
    <p>{html.escape(other['description'])}</p>
  </div>
  <div class="card-foot">
    <span>{other['read_mins']} min read</span>
    <span class="read-more"><a href="{base_path}{other['url']}">Read Guide &rarr;</a></span>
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
                "Practical comparisons, real-world pricing checks, and straight-to-the-point takeaways—without the usual fluff.",
            )
        )

        article_html = f"""<div class="article-wrap">
  <article class="article-card">
    <div class="breadcrumb"><a href="{home_href}">Home</a> &rsaquo; {html.escape(p['category'])}</div>
    <span class="badge">{html.escape(p['category'])}</span>
    <h1>{html.escape(p['title'])}</h1>
    <div class="meta">Updated {html.escape(p['date'])} &bull; {p['read_mins']} min read &bull; {author_name}</div>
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

    # Build index.html
    cards = []
    for p in posts:
        cards.append(
            f"""<article class="card">
  <div>
    <span class="badge">{html.escape(p['category'])}</span>
    <h3><a href="{base_path}{p['url']}">{html.escape(p['title'])}</a></h3>
    <p>{html.escape(p['description'])}</p>
  </div>
  <div class="card-foot">
    <span>{html.escape(p['date'])} &bull; {p['read_mins']} min read</span>
    <span class="read-more"><a href="{base_path}{p['url']}">Read &rarr;</a></span>
  </div>
</article>"""
        )

    hero_pill = html.escape(cfg.get("hero_badge", "Independent Reviews & Notes"))
    trust_items = cfg.get("trust_items", ["Hands-On Research", "No Sponsored Rankings", "Updated Weekly"])
    trust_html = "".join(f"<span>{html.escape(t)}</span>" for t in trust_items)

    index_body = f"""<section class="hero">
  <span class="hero-pill">{hero_pill}</span>
  <h1>{html.escape(cfg['tagline'])}</h1>
  <p>{html.escape(cfg['description'])}</p>
  <div class="trust-strip">
    {trust_html}
  </div>
</section>
<div class="section-head">
  <h2>Latest Stories</h2>
  <span>{len(posts)} Articles</span>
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

    # Build static pages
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

    # Build robots.txt
    (OUT_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\n\nSitemap: {base_url}/sitemap.xml\n",
        encoding="utf-8",
    )

    # Build sitemap.xml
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

    # Build rss.xml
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
