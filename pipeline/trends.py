"""Collect trending candidates and per-story evidence from free RSS feeds."""
import html, re, urllib.parse
import feedparser, requests

UA = {"User-Agent": "Mozilla/5.0 (TrendwalaBot; +https://instagram.com/trendwala_in)"}
GN = "hl=en-IN&gl=IN&ceid=IN:en"
def _search(q):
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(q + ' when:1d')}&{GN}"

GN_TA = "hl=ta&gl=IN&ceid=IN:ta"   # Google News, Tamil edition
def _search_ta(q):
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(q + ' when:1d')}&{GN_TA}"

FEEDS = {
    "google_trends_in": "https://trends.google.com/trending/rss?geo=IN",
    "tamil_nadu": _search("Tamil Nadu"),
    "chennai": _search("Chennai"),
    "tn_hindu": "https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss",
    "tn_tamil": _search_ta("தமிழ்நாடு"),
    "chennai_tamil": _search_ta("சென்னை"),
    "tn_districts": _search("Madurai OR Coimbatore OR Trichy OR Salem OR Tirunelveli OR Erode OR Vellore OR Tiruppur OR Thoothukudi"),
    "tn_politics": _search("DMK OR AIADMK OR TVK OR Stalin OR Udhayanidhi OR Palaniswami OR Annamalai OR Seeman"),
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

def _gn_evidence(query, max_items=15):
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


def _bing_evidence(query, max_items=10):
    """Bing News: a second, independent news index with direct article links."""
    try:
        d = _get("https://www.bing.com/news/search?" + urllib.parse.urlencode(
            {"q": query, "format": "rss", "cc": "IN", "qft": 'interval="8"'}))
    except Exception as e:
        print(f"[evidence] Bing unavailable: {e}"); return []
    items = []
    for e in d.entries[:max_items]:
        src = (e.get("news_source") or e.get("source", {}).get("title") or "").strip()
        link = e.get("link", "")
        m = re.search(r"[?&]url=([^&]+)", link)
        if m: link = urllib.parse.unquote(m.group(1))
        if not src:
            src = urllib.parse.urlparse(link).netloc.replace("www.", "")
        items.append({"source": src, "title": _clean(e.get("title", "")), "published": e.get("published", ""),
                      "snippet": _clean(e.get("summary", ""))[:400], "url": link})
    return items


def _article_text(url, limit=1500):
    """Main text of a news article, so the writer reads the full report, not just the headline."""
    try:
        import trafilatura
        r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0 (Trendwala news bot)"})
        if r.status_code != 200: return ""
        return (trafilatura.extract(r.text, include_comments=False) or "")[:limit]
    except Exception:
        return ""


def evidence(query, max_items=18, full_articles=4):
    """Coverage of one story from many outlets (Google News + Bing News, last 2 days),
    newest first, with the full text of a few articles from different outlets."""
    items, seen = [], set()
    for e in _gn_evidence(query) + _bing_evidence(query):
        key = (e["source"].lower(), e["title"].lower()[:60])
        if not e["source"] or key in seen: continue
        seen.add(key); items.append(e)
    def ts(e):
        try:
            import email.utils
            return email.utils.parsedate_to_datetime(e.get("published", "")).timestamp()
        except Exception:
            return 0
    import time
    fresh_after = time.time() - 48 * 3600
    items = [e for e in items if ts(e) >= fresh_after]          # only the last 2 days, undated items dropped
    items.sort(key=ts, reverse=True)
    per, kept = {}, []
    for e in items:                                                # max 3 reports per outlet, so no one outlet dominates
        per[e["source"]] = per.get(e["source"], 0) + 1
        if per[e["source"]] <= 3: kept.append(e)
    items = kept[:max_items]
    read = set()
    for e in items:
        if len(read) >= full_articles: break
        if e.get("url") and e["source"] not in read:
            text = _article_text(e["url"])
            if len(text) > 300:
                e["article"] = text; read.add(e["source"])
    print(f"[evidence] {len(items)} reports from {len({e['source'] for e in items})} outlets, "
          f"{len(read)} full articles read")
    return items
