"""Zero-dependency static site generator for SEO-ready blogs.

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
    # Inline code
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    # Images ![alt](url)
    escaped = re.sub(
        r"!\[([^\]]*)\]\(([^)]+)\)",
        r'<img src="\2" alt="\1" loading="lazy" />',
        escaped,
    )
    # Links [text](url)
    def _link_repl(match: re.Match) -> str:
        label, url = match.group(1), match.group(2)
        if url.startswith("http://") or url.startswith("https://"):
            return f'<a href="{url}" target="_blank" rel="noopener noreferrer nofollow">{label}</a>'
        if url.startswith("/"):
            return f'<a href="{base_path}{url}">{label}</a>'
        return f'<a href="{url}">{label}</a>'

    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link_repl, escaped)
    # Bold **text**
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    # Italic *text*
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

        # Code block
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

        # Blank line
        if not stripped:
            close_lists()
            i += 1
            continue

        # Horizontal rule
        if stripped in ("---", "***", "___"):
            close_lists()
            out.append("<hr />")
            i += 1
            continue

        # Markdown Table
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

        # Headings
        h_match = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if h_match:
            close_lists()
            level = len(h_match.group(1))
            text = h_match.group(2).strip()
            anchor = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
            out.append(f'<h{level} id="{anchor}">{inline_md(text, base_path)}</h{level}>')
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            close_lists()
            quote_text = stripped.lstrip(">").strip()
            out.append(f"<blockquote><p>{inline_md(quote_text, base_path)}</p></blockquote>")
            i += 1
            continue

        # Unordered list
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

        # Ordered list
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

        # Paragraph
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
  --bg: #ffffff;
  --surface: #f8fafc;
  --text: #0f172a;
  --muted: #475569;
  --border: #e2e8f0;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
  color: var(--text);
  background: var(--bg);
  line-height: 1.7;
}}
a {{ color: var(--accent); text-decoration: none; }}
a:hover {{ text-decoration: underline; }}
.container {{ max-width: 860px; margin: 0 auto; padding: 0 20px; }}
header {{
  border-bottom: 1px solid var(--border);
  background: #fff;
  position: sticky;
  top: 0;
  z-index: 10;
}}
.nav-inner {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 0;
  gap: 16px;
  flex-wrap: wrap;
}}
.brand {{ font-weight: 800; font-size: 1.2rem; color: var(--text); }}
.nav-links {{ display: flex; gap: 18px; font-size: 0.95rem; }}
.nav-links a {{ color: var(--muted); font-weight: 500; }}
.nav-links a:hover {{ color: var(--accent); text-decoration: none; }}
.hero {{
  padding: 40px 0 28px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 28px;
}}
.hero h1 {{ margin: 0 0 8px; font-size: 2rem; line-height: 1.2; }}
.hero p {{ margin: 0; color: var(--muted); font-size: 1.05rem; }}
.grid {{
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 20px;
  margin-bottom: 48px;
}}
.card {{
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 20px;
  background: var(--surface);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  transition: transform 0.15s ease, box-shadow 0.15s ease;
}}
.card:hover {{ transform: translateY(-2px); box-shadow: 0 8px 20px rgba(15, 23, 42, 0.06); }}
.badge {{
  display: inline-block;
  font-size: 0.75rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--accent);
  margin-bottom: 8px;
}}
.card h2 {{ margin: 0 0 8px; font-size: 1.15rem; line-height: 1.35; }}
.card h2 a {{ color: var(--text); }}
.card p {{ margin: 0 0 12px; color: var(--muted); font-size: 0.93rem; }}
.meta {{ font-size: 0.85rem; color: var(--muted); }}
article {{ padding: 32px 0 48px; }}
article h1 {{ font-size: 2.1rem; line-height: 1.25; margin: 8px 0 12px; }}
article h2 {{ margin-top: 32px; font-size: 1.45rem; }}
article h3 {{ margin-top: 24px; font-size: 1.18rem; }}
article img {{ max-width: 100%; border-radius: 10px; margin: 16px 0; }}
.disclosure {{
  background: var(--surface);
  border-left: 4px solid var(--accent);
  padding: 12px 16px;
  border-radius: 6px;
  font-size: 0.9rem;
  color: var(--muted);
  margin: 20px 0 28px;
}}
blockquote {{
  margin: 20px 0;
  padding: 12px 18px;
  border-left: 4px solid var(--accent);
  background: var(--surface);
  color: var(--muted);
}}
.table-wrap {{ overflow-x: auto; margin: 20px 0; }}
table {{ width: 100%; border-collapse: collapse; font-size: 0.95rem; }}
th, td {{ border: 1px solid var(--border); padding: 10px 12px; text-align: left; }}
th {{ background: var(--surface); font-weight: 700; }}
code {{ background: var(--surface); padding: 2px 6px; border-radius: 4px; font-size: 0.9em; }}
pre {{ background: #0f172a; color: #f8fafc; padding: 16px; border-radius: 8px; overflow-x: auto; }}
pre code {{ background: transparent; padding: 0; color: inherit; }}
footer {{
  border-top: 1px solid var(--border);
  padding: 28px 0 40px;
  color: var(--muted);
  font-size: 0.9rem;
}}
.footer-inner {{
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
}}
.footer-links {{ display: flex; gap: 16px; flex-wrap: wrap; }}
.footer-links a {{ color: var(--muted); }}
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
  <link rel="alternate" type="application/rss+xml" title="{site_name} RSS" href="{base_path}/rss.xml" />
  <link rel="stylesheet" href="{base_path}/style.css" />
</head>
<body>
  <header>
    <div class="container nav-inner">
      <a class="brand" href="{home_href}">{site_name}</a>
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
    <div class="container footer-inner">
      <span>&copy; {year} {site_name}. All rights reserved.</span>
      <div class="footer-links">
        <a href="{base_path}/about.html">About</a>
        <a href="{base_path}/contact.html">Contact</a>
        <a href="{base_path}/privacy-policy.html">Privacy Policy</a>
        <a href="{base_path}/affiliate-disclosure.html">Affiliate Disclosure</a>
        <a href="{base_path}/sitemap.xml">Sitemap</a>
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
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "posts").mkdir(parents=True, exist_ok=True)

    # Write CSS
    (OUT_DIR / "style.css").write_text(build_css(cfg.get("accent_color", "#2563eb")), encoding="utf-8")

    # Build posts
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
            content_html = md_to_html(body, base_path)
            url_path = f"/posts/{slug}.html"

            article_html = f"""<article>
  <span class="badge">{html.escape(category)}</span>
  <h1>{html.escape(title)}</h1>
  <div class="meta">Published on {html.escape(date_str)} &bull; {read_mins} min read &bull; By {html.escape(cfg.get('author', 'Editorial Team'))}</div>
  <div class="disclosure">{html.escape(cfg.get('affiliate_notice', ''))}</div>
  {content_html}
</article>"""

            full_html = render_layout(
                cfg,
                title=f"{title} | {cfg['site_name']}",
                description=desc,
                canonical=f"{base_url}{url_path}",
                body_html=article_html,
                og_type="article",
                base_path=base_path,
            )
            (OUT_DIR / "posts" / f"{slug}.html").write_text(full_html, encoding="utf-8")
            posts.append(
                {
                    "title": title,
                    "date": date_str,
                    "description": desc,
                    "category": category,
                    "read_mins": read_mins,
                    "url": url_path,
                }
            )

    posts.sort(key=lambda p: p["date"], reverse=True)

    # Build index.html
    cards = []
    for p in posts:
        cards.append(
            f"""<article class="card">
  <div>
    <span class="badge">{html.escape(p['category'])}</span>
    <h2><a href="{base_path}{p['url']}">{html.escape(p['title'])}</a></h2>
    <p>{html.escape(p['description'])}</p>
  </div>
  <div class="meta">{html.escape(p['date'])} &bull; {p['read_mins']} min read</div>
</article>"""
        )

    index_body = f"""<section class="hero">
  <h1>{html.escape(cfg['tagline'])}</h1>
  <p>{html.escape(cfg['description'])}</p>
</section>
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
            body_html = f"<article><h1>{html.escape(title)}</h1>{md_to_html(body, base_path)}</article>"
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
