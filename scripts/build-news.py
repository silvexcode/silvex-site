#!/usr/bin/env python3
"""
silvex-site news aggregator (v2 — descriptions + notes).

Fetches RSS/Atom feeds from configured DeFi/Web3 security sources,
aggregates by date, generates static news pages at:
  - silvexcode/news/index.html  (EN)
  - ru/silvexcode/news/index.html  (RU)

Each item shows:
  - date + source + title (clickable to original)
  - short description from RSS <description>/<summary> (~200 chars)
  - optional silvexcode editorial note (loaded from notes.json)

No external dependencies — pure stdlib.

Usage:
  python3 scripts/build-news.py              # generate pages
  SILVEX_DEBUG=1 python3 scripts/build-news.py   # verbose

Environment vars (optional):
  SILVEX_TIMEOUT   — per-feed HTTP timeout in seconds (default 20)
  SILVEX_MAX_ITEMS — max items on the page (default 30)
  SILVEX_DEBUG     — set to 1 for verbose stderr logging

Notes config (optional):
  silvexcode/news/notes.json — flat dict of {title_substring: note_text}.
  When generated, items whose title contains any substring (case-insensitive)
  get the matching note rendered as silvexcode editorial commentary.
  See notes.json.example for format.
"""
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
import html as html_mod
import json
import os
import re
import socket
import sys

# ============================================================================
#  Sources — to add/remove just edit this list. Name shown in UI.
# ============================================================================
SOURCES = [
    ("rekt.news",     "https://rekt.news/rss/feed.xml"),                 # ✓ working
    ("OpenZeppelin",  "https://blog.openzeppelin.com/rss.xml"),           # ✓ working
    ("Quantstamp",    "https://quantstamp.com/blog/rss.xml"),             # ✓ working
    ("Trail of Bits", "https://blog.trailofbits.com/feed/"),              # fix: /feed/ вместо /feed.xml
    ("Halborn",       "https://www.halborn.com/blog/rss.xml"),            # candidate replacement for Hacken
    ("Immunefi",      "https://medium.com/feed/immunefi"),                # SSL issue — keep, retry may help
    ("Code4rena",     "https://code4rena.com/feed.xml"),                  # fix path attempt
]

# ============================================================================
#  Config
# ============================================================================
TIMEOUT     = int(os.environ.get("SILVEX_TIMEOUT", "20"))
MAX_ITEMS   = int(os.environ.get("SILVEX_MAX_ITEMS", "30"))
DEBUG       = bool(os.environ.get("SILVEX_DEBUG"))
DESC_LIMIT  = 220  # max characters of description to show
SITE_ROOT   = Path(__file__).resolve().parent.parent
USER_AGENT  = "silvex-news-bot/1.0 (+https://silvex.ai/)"

CONTENT_NS = "{http://purl.org/rss/1.0/modules/content/}"


def css_version():
    """Returns mtime-based version for CSS cache-busting."""
    css = SITE_ROOT / "shared" / "style.css"
    if css.exists():
        return str(int(css.stat().st_mtime))
    return "1"


def log(msg):
    print(f"  {msg}", file=sys.stderr)


def dlog(msg):
    if DEBUG:
        print(f"  [debug] {msg}", file=sys.stderr)


# ============================================================================
#  Helpers
# ============================================================================
def strip_html(text):
    """Remove HTML tags + entities + normalize whitespace."""
    if not text:
        return ""
    text = re.sub(r'<!\[CDATA\[(.*?)\]\]>', r'\1', text, flags=re.DOTALL)
    text = re.sub(r'<(script|style)[^>]*>.*?</\1>', '', text,
                  flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html_mod.unescape(text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def truncate(text, max_chars=DESC_LIMIT):
    """Trim to max_chars at word boundary."""
    if not text or len(text) <= max_chars:
        return text
    cut = text[:max_chars].rsplit(' ', 1)[0]
    return cut.rstrip(',.;:!?-') + '…'


def parse_date(raw):
    """Parse RFC 822 / ISO 8601 / dc:date to UTC datetime."""
    if not raw:
        return None
    raw = raw.strip()
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, IndexError):
        pass
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass
    return None


# ============================================================================
#  Fetch + parse
# ============================================================================
def fetch_feed(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.read()
    except (urllib.error.URLError, socket.timeout, ConnectionError) as e:
        log(f"[skip] {url} — {e}")
        return None


def extract_description(raw_text, title):
    """Clean + truncate description, drop if duplicate of title."""
    desc = truncate(strip_html(raw_text or ""))
    if not desc:
        return ""
    desc_l = desc.strip().lower()
    title_l = title.strip().lower()
    if desc_l == title_l or desc_l.startswith(title_l):
        return ""
    return desc


def parse_feed(xml_bytes, source_name):
    items = []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        log(f"[parse-err] {source_name} — {e}")
        return items

    tag = root.tag.split("}")[-1]
    dlog(f"{source_name}: root={tag}")

    if tag == "rss":
        channel = root.find("channel")
        if channel is None:
            return items
        for it in channel.findall("item"):
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            pubdate = (
                it.findtext("pubDate")
                or it.findtext("{http://purl.org/dc/elements/1.1/}date")
                or ""
            )
            date = parse_date(pubdate)
            raw_desc = (
                it.findtext("description")
                or it.findtext(f"{CONTENT_NS}encoded")
                or ""
            )
            description = extract_description(raw_desc, title)
            if title and link and date:
                items.append({
                    "title": title, "link": link, "date": date,
                    "source": source_name, "description": description,
                })

    elif tag == "feed":
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("a:entry", ns):
            title = (entry.findtext("a:title", default="", namespaces=ns) or "").strip()
            link = ""
            for link_el in entry.findall("a:link", ns):
                rel = link_el.get("rel", "alternate")
                if rel == "alternate":
                    link = link_el.get("href", "")
                    break
            if not link:
                link_el = entry.find("a:link", ns)
                if link_el is not None:
                    link = link_el.get("href", "")
            pubdate = (
                entry.findtext("a:published", namespaces=ns)
                or entry.findtext("a:updated", namespaces=ns)
                or ""
            )
            date = parse_date(pubdate)
            raw_desc = (
                entry.findtext("a:summary", default="", namespaces=ns)
                or entry.findtext("a:content", default="", namespaces=ns)
                or ""
            )
            description = extract_description(raw_desc, title)
            if title and link and date:
                items.append({
                    "title": title, "link": link, "date": date,
                    "source": source_name, "description": description,
                })

    elif tag == "RDF":
        ns = {
            "rss": "http://purl.org/rss/1.0/",
            "dc":  "http://purl.org/dc/elements/1.1/",
        }
        for it in root.findall("rss:item", ns):
            title = (it.findtext("rss:title", namespaces=ns) or "").strip()
            link = (it.findtext("rss:link", namespaces=ns) or "").strip()
            pubdate = it.findtext("dc:date", namespaces=ns) or ""
            date = parse_date(pubdate)
            raw_desc = it.findtext("rss:description", namespaces=ns) or ""
            description = extract_description(raw_desc, title)
            if title and link and date:
                items.append({
                    "title": title, "link": link, "date": date,
                    "source": source_name, "description": description,
                })

    else:
        log(f"[unknown-format] {source_name}: root={tag}")

    return items


def collect_all():
    all_items = []
    for name, url in SOURCES:
        log(f"fetch {name} ...")
        xml = fetch_feed(url)
        if xml is None:
            continue
        items = parse_feed(xml, name)
        log(f"  {name}: {len(items)} items")
        all_items.extend(items)
    return all_items


# ============================================================================
#  Notes (silvexcode editorial commentary)
# ============================================================================
def load_notes():
    """Load notes.json — flat dict {title_substring: note_text}."""
    notes_path = SITE_ROOT / "silvexcode" / "news" / "notes.json"
    if not notes_path.exists():
        log("notes.json: not found (no editorial notes will be added)")
        return {}
    try:
        with open(notes_path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            log(f"[warn] notes.json must be a dict at top level")
            return {}
        log(f"notes.json: loaded {len(data)} note rules")
        return data
    except (json.JSONDecodeError, OSError) as e:
        log(f"[warn] notes.json error: {e}")
        return {}


def attach_notes(items, notes):
    """For each item, attach matching note (case-insensitive substring on title)."""
    for item in items:
        item["note"] = ""
    if not notes:
        return items
    for item in items:
        title_l = item["title"].lower()
        for substring, note_text in notes.items():
            if substring.lower() in title_l:
                item["note"] = note_text
                break
    return items


# ============================================================================
#  Render HTML
# ============================================================================
TEMPLATE = """<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{page_title}</title>
<meta name="description" content="{page_desc}">
<link rel="canonical" href="{canonical}">

<meta property="og:type" content="website">
<meta property="og:url" content="{canonical}">
<meta property="og:title" content="{og_title}">
<meta property="og:description" content="{og_desc}">
<meta property="og:image" content="https://silvex.ai/shared/assets/og-silvexcode.png">

<link rel="icon" type="image/png" sizes="32x32" href="/shared/assets/favicon-32.png">
<link rel="icon" type="image/png" sizes="192x192" href="/shared/assets/favicon-192.png">
<link rel="apple-touch-icon" href="/shared/assets/apple-touch-icon.png">

<link rel="alternate" hreflang="en" href="https://silvex.ai/silvexcode/news/">
<link rel="alternate" hreflang="ru" href="https://silvex.ai/ru/silvexcode/news/">

<link rel="stylesheet" href="/shared/style.css?v={css_v}">
</head>
<body>

<main>

  <nav class="topbar" aria-label="Page navigation">
    <a class="back-link" href="{back_url}">{back_link}</a>
    <span class="lang-switcher">
      <span class="active" aria-current="page">{lang_active}</span>
      <span class="sep">·</span>
      <a href="{lang_other_url}" hreflang="{lang_other_code}">{lang_other}</a>
    </span>
  </nav>

  <header class="news-hero">
    <h1 class="label">{h1_label}</h1>
    <p class="news-lead">{lead}</p>
    <p class="news-intro">{intro}</p>
    <p class="news-updated"><span class="news-updated-label">{updated_label}:</span> <time datetime="{now_iso}">{now_human}</time> &middot; {item_count_label}: {item_count}</p>
  </header>

  <section class="news-list">
{list_html}
  </section>

  <footer class="news-footer">
    <p>{footer_text}</p>
  </footer>

</main>

</body>
</html>
"""


def render_item(item, note_label):
    date_str = item["date"].strftime("%Y-%m-%d")
    desc_html = ""
    if item.get("description"):
        desc_html = f'<p class="news-desc">{html_mod.escape(item["description"])}</p>'
    note_html = ""
    if item.get("note"):
        note_html = (
            '<p class="news-note">'
            f'<span class="news-note-label">{note_label}</span>'
            f'{html_mod.escape(item["note"])}'
            '</p>'
        )
    return (
        f'    <a class="news-row" href="{html_mod.escape(item["link"])}" '
        'target="_blank" rel="noopener noreferrer">\n'
        f'      <span class="news-date">{date_str}</span>\n'
        f'      <span class="news-source">{html_mod.escape(item["source"])}</span>\n'
        '      <div class="news-content">\n'
        f'        <div class="news-title">{html_mod.escape(item["title"])}</div>\n'
        f'        {desc_html}\n'
        f'        {note_html}\n'
        '      </div>\n'
        '      <span class="news-arrow">→</span>\n'
        '    </a>'
    )


def render_page(items, lang):
    if lang == "en":
        L = {
            "page_title":       "News — silvexcode",
            "page_desc":        "Latest in DeFi & Web3 security — curated industry news with editorial commentary from silvexcode.",
            "h1_label":         "NEWS",
            "lead":             "Latest in DeFi &amp; Web3 security",
            "intro":            'Curated from public RSS feeds across security-focused publications. Items marked <span class="news-intro-mark">silvexcode note</span> include editorial commentary.',
            "updated_label":    "Updated",
            "item_count_label": "items",
            "back_link":        "← back to silvexcode",
            "back_url":         "/silvexcode/",
            "lang_active":      "EN",
            "lang_other":       "RU",
            "lang_other_code":  "ru",
            "lang_other_url":   "/ru/silvexcode/news/",
            "footer_text":      "Auto-curated. Click → opens source. Editorial notes are silvexcode commentary.",
            "no_items":         "No items yet — feeds may be temporarily unreachable.",
            "note_label":       "silvexcode note: ",
            "og_title":         "Industry news — silvexcode",
            "og_desc":          "Curated DeFi & Web3 security news with editorial commentary.",
            "canonical":        "https://silvex.ai/silvexcode/news/",
        }
    else:
        L = {
            "page_title":       "Новости — silvexcode",
            "page_desc":        "Свежее в безопасности DeFi и Web3 — курированные новости отрасли с редакционными комментариями от silvexcode.",
            "h1_label":         "НОВОСТИ",
            "lead":             "Свежее в безопасности DeFi &amp; Web3",
            "intro":            'Курация из публичных RSS-каналов security-публикаций. Записи с пометкой <span class="news-intro-mark">silvexcode note</span> содержат редакционные комментарии.',
            "updated_label":    "Обновлено",
            "item_count_label": "записей",
            "back_link":        "← обратно в silvexcode",
            "back_url":         "/ru/silvexcode/",
            "lang_active":      "RU",
            "lang_other":       "EN",
            "lang_other_code":  "en",
            "lang_other_url":   "/silvexcode/news/",
            "footer_text":      "Автокурация. Клик → откроет источник. Заметки — комментарии от silvexcode.",
            "no_items":         "Пока пусто — каналы могут быть временно недоступны.",
            "note_label":       "silvexcode note: ",
            "og_title":         "Новости отрасли — silvexcode",
            "og_desc":          "Курированные новости DeFi & Web3 безопасности с редакционными комментариями.",
            "canonical":        "https://silvex.ai/ru/silvexcode/news/",
        }

    now = datetime.now(timezone.utc)
    now_human = now.strftime("%Y-%m-%d %H:%M UTC")
    now_iso = now.isoformat()

    rendered_items = items[:MAX_ITEMS]
    if rendered_items:
        list_html = "\n".join(render_item(it, L["note_label"]) for it in rendered_items)
    else:
        list_html = f'    <p class="news-empty">{L["no_items"]}</p>'

    return TEMPLATE.format(
        lang=lang,
        list_html=list_html,
        now_iso=now_iso,
        now_human=now_human,
        item_count=len(rendered_items),
        css_v=css_version(),
        **L,
    )


# ============================================================================
#  Main
# ============================================================================
def main():
    log(f"silvex-site news builder v2 — root={SITE_ROOT}")
    items = collect_all()
    items.sort(key=lambda x: x["date"], reverse=True)
    log(f"collected items: {len(items)} (rendering top {MAX_ITEMS})")

    notes = load_notes()
    items = attach_notes(items, notes)
    matched = sum(1 for it in items[:MAX_ITEMS] if it.get("note"))
    if notes:
        log(f"notes matched: {matched}/{min(len(items), MAX_ITEMS)} items got commentary")

    en_path = SITE_ROOT / "silvexcode" / "news" / "index.html"
    ru_path = SITE_ROOT / "ru" / "silvexcode" / "news" / "index.html"
    en_path.parent.mkdir(parents=True, exist_ok=True)
    ru_path.parent.mkdir(parents=True, exist_ok=True)

    en_path.write_text(render_page(items, lang="en"), encoding="utf-8")
    ru_path.write_text(render_page(items, lang="ru"), encoding="utf-8")

    log(f"wrote: {en_path}")
    log(f"wrote: {ru_path}")
    log("done.")


if __name__ == "__main__":
    main()
