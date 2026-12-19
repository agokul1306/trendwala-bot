"""Collect trending candidates and per-story evidence from free RSS feeds."""
import html, re, urllib.parse
import feedparser, requests

UA = {"User-Agent": "Mozilla/5.0 (TrendwalaBot; +https://instagram.com/trendwala_in)"}
GN = "hl=en-IN&gl=IN&ceid=IN:en"
def _search(q):
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(q + ' when:1d')}&{GN}"

FEEDS = {
    "google_trends_in": "https://trends.google.com/trending/rss?geo=IN",
    "tamil_nadu": _search("Tamil Nadu"),
    "chennai": _search("Chennai"),
    "tn_hindu": "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
    "kollywood": _search("Tamil cinema OR Kollywood"),
    "viral": _search("viral video India"),
    "india_top": f"https://news.google.com/rss?{GN}",
    "world": f"https://news.google.com/rss/headlines/section/topic/WORLD?{GN}",
    "business": f"https://news.google.com/rss/headlines/section/topic/BUSINESS?{GN}",
    "sports": f"https://news.google.com/rss/headlines/section/topic/SPORTS?{GN}",
    "entertainment": f"https://news.google.com/rss/headlines/section/topic/ENTERTAINMENT?{GN}",
    "tech": f"https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?{GN}",
}

def _get(url):
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    return feedparser.parse(r.content)

def _clean(s):
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    return re.sub(r"\s+", " ", s).strip()

def _split_source(title, entry):
    src = getattr(entry, "source", {}) or {}
    name = src.get("title") if isinstance(src, dict) else None
    if not name and " - " in title:
        title, name = title.rsplit(" - ", 1)
    elif name and title.endswith(" - " + name):
        title = title[: -len(name) - 3]
    return title.strip(), (name or "").strip()

def candidates(per_feed=12):
    out = []
    for feed, url in FEEDS.items():
        try:
            d = _get(url)
        except Exception as e:
            print(f"[trends] {feed} failed: {e}")
            continue
        for e in d.entries[:per_feed]:
            title, src = _split_source(e.get("title", ""), e)
            item = {"feed": feed, "title": title, "source": src,
                    "published": e.get("published", "")}
            if feed == "google_trends_in":
                item["traffic"] = e.get("ht_approx_traffic", "")
                item["related_news"] = _clean(e.get("ht_news_item_title", ""))
            out.append(item)
    return out

def evidence(query, max_items=15):
    """Headlines and snippets from different outlets about one story (last 2 days)."""
    q = urllib.parse.quote(f"{query} when:2d")
    d = _get(f"https://news.google.com/rss/search?q={q}&{GN}")
    items, seen = [], set()
    for e in d.entries[: max_items * 2]:
        title, src = _split_source(e.get("title", ""), e)
        if not src or (src, title) in seen:
            continue
        seen.add((src, title))
        items.append({"source": src, "title": title, "published": e.get("published", ""),
                      "snippet": _clean(e.get("summary", ""))[:400]})
        if len(items) >= max_items:
            break
    return items
