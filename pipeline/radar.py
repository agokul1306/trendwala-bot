"""Viral radar: runs every 15 minutes, spots stories that are blowing up right now,
and makes a card for the strongest one straight away.

Signals (all free, no AI calls unless something breaks out):
  - Google Trends India: search traffic tier (20K+, 50K+, 100K+ ...) and how fast it is rising
  - Google News: how many outlets are covering the same story, and how fresh it is
  - Cross-signal: a story that is both searched and widely covered scores higher
  - Learning: categories our audience responds to get a boost (state/learning.json)

Guards: no repeats of a story covered in the last 48h, at least MIN_GAP_MIN between posts,
at most MAX_PER_DAY cards a day, nothing between QUIET_START and QUIET_END (IST).
If nothing has broken out for QUIET_DAY_HOURS during the day, the bar is lowered a little
so the page never goes silent.

Writes GITHUB_OUTPUT `topic=...` when a card should be made, and keeps its memory in
state/radar.json (kept between runs with the Actions cache).
"""
import datetime as dt, html, json, math, os, re, sys, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trends

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
STATE = os.path.join(ROOT, "state", "radar.json")
HIST = os.path.join(ROOT, "state", "history.json")
LEARN = os.path.join(ROOT, "state", "learning.json")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

THRESHOLD = int(os.environ.get("BREAKING_SCORE", "85"))
QUIET_DAY_THRESHOLD = int(os.environ.get("QUIET_DAY_SCORE", "70"))
QUIET_DAY_HOURS = float(os.environ.get("QUIET_DAY_HOURS", "4"))
MIN_GAP_MIN = int(os.environ.get("MIN_GAP_MIN", "100"))
PRIORITY_BOOST = int(os.environ.get("TN_BOOST", "30"))    # Tamil Nadu is the page's main focus
MAX_PER_DAY = int(os.environ.get("MAX_PER_DAY", "6"))
# Keep slots for the evening peak (best reach 6 PM - midnight): before 6 PM use at most this many
DAYTIME_CAP = int(os.environ.get("DAYTIME_CAP", "3"))
QUIET_START, QUIET_END = int(os.environ.get("QUIET_START", "0")), int(os.environ.get("QUIET_END", "7"))

STOP = set(("the a an of to in on for and or is are was were be by with at from as after over into new "
            "india indian says said will its it this that than vs live today news latest update").split())


def load(path, default):
    try:
        with open(path) as f: return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def words(s):
    return {w for w in re.findall(r"[a-z0-9₹]+", s.lower()) if len(w) > 2 and w not in STOP}


def similar(a, b):
    A, B = words(a), words(b)
    return bool(A and B) and len(A & B) / min(len(A), len(B)) >= 0.5


def traffic_num(t):
    m = re.search(r"([\d,.]+)\s*([KkMm]?)", t or "")
    if not m: return 0
    n = float(m.group(1).replace(",", ""))
    return int(n * {"k": 1e3, "m": 1e6}.get(m.group(2).lower(), 1))


def traffic_points(n):
    for lim, pts in ((1_000_000, 95), (500_000, 90), (200_000, 80), (100_000, 70),
                     (50_000, 58), (20_000, 45), (10_000, 35), (5_000, 25)):
        if n >= lim: return pts
    return 10


def age_hours(published, now):
    try:
        from email.utils import parsedate_to_datetime
        return (now - parsedate_to_datetime(published).astimezone(IST)).total_seconds() / 3600
    except Exception:
        return 6.0


def cluster_size(entry):
    """Google News items list related coverage from other outlets in their description."""
    desc = html.unescape(entry.get("summary", "") or "")
    return max(1, desc.count("<li>"))


def collect(now, memory):
    """Score every candidate story. Returns list of dicts sorted best first."""
    import feedparser, requests
    found = {}

    def add(key_title, query, pts, signal, cat_hint=None):
        k = None
        for t in found:
            if similar(t, key_title):
                k = t; break
        if k is None:
            found[key_title] = {"title": key_title, "search_query": query, "score": 0,
                                "signals": [], "cat_hint": cat_hint}
            k = key_title
        f = found[k]
        f["signals"].append(signal)
        f.setdefault("parts", []).append(pts)
        if cat_hint and not f.get("cat_hint"): f["cat_hint"] = cat_hint

    # 1. Google Trends India: search spikes
    try:
        r = requests.get(trends.FEEDS["google_trends_in"], headers=trends.UA, timeout=20)
        d = feedparser.parse(r.content)
        for e in d.entries[:25]:
            term = e.get("title", "").strip()
            n = traffic_num(e.get("ht_approx_traffic", ""))
            pts = traffic_points(n)
            prev = memory.get("trend_traffic", {}).get(term.lower(), 0)
            rising = n > prev > 0
            if rising: pts += 10
            if prev == 0: pts += 5                       # newly trending
            news = trends._clean(e.get("ht_news_item_title", ""))
            label = news or term
            memory.setdefault("trend_traffic", {})[term.lower()] = n
            add(label, term, pts, f"Google Trends {e.get('ht_approx_traffic','')} searches"
                + (" (rising)" if rising else ""))
    except Exception as ex:
        print(f"[radar] trends failed: {ex}")

    # 2. Google News sections: how widely covered and how fresh
    section_cat = {"tamil_nadu": "Tamil Nadu", "chennai": "Tamil Nadu", "tn_hindu": "Tamil Nadu",
                   "tn_tamil": "Tamil Nadu", "chennai_tamil": "Tamil Nadu", "tn_districts": "Tamil Nadu",
                   "tn_politics": "Tamil Nadu",
                   "india_top": None, "kollywood": "Cinema", "entertainment": "Cinema", "sports": "Sports",
                   "tech": "Tech", "business": "Business", "viral": "Viral", "world": "World"}
    for feed, cat in section_cat.items():
        try:
            r = requests.get(trends.FEEDS[feed], headers=trends.UA, timeout=20)
            d = feedparser.parse(r.content)
        except Exception as ex:
            print(f"[radar] {feed} failed: {ex}"); continue
        for e in d.entries[:12]:
            title, src = trends._split_source(e.get("title", ""), e)
            n_out = cluster_size(e)
            age = age_hours(e.get("published", ""), now)
            if age > 12: continue
            pts = {1: 20, 2: 30, 3: 42, 4: 52}.get(n_out, 60)
            if age < 1: pts += 15
            elif age < 3: pts += 8
            if feed == "india_top": pts += 5            # top of India front page
            ecat = cat
            if cat == "Tamil Nadu" or TN_RE.search(title.lower()):
                pts += PRIORITY_BOOST; ecat = ecat or "Tamil Nadu"
            if feed == "tn_hindu" and n_out == 1: pts += 15   # single-outlet feed: judge by freshness
            add(title, " ".join(list(words(title))[:6]) or title, pts,
                f"Google News {feed}: {n_out}+ outlets, {age:.1f}h old", ecat)

    # combine: best single signal + bonus for being confirmed by several signals
    out = []
    for f in found.values():
        parts = sorted(f["parts"], reverse=True)
        score = parts[0] + min(20, 10 * (len(parts) - 1))
        out.append({**f, "score": score})
    out.sort(key=lambda x: -x["score"])
    return out


TN_RE = re.compile(r"tamil nadu|\btn\b|chennai|madurai|coimbatore|trichy|tiruchi|salem|tirunelveli|erode|vellore|"
                   r"tiruppur|tirupur|thoothukudi|tuticorin|kanyakumari|nilgiris|ooty|kanchipuram|chengalpattu|"
                   r"tambaram|hosur|cuddalore|thanjavur|karur|dindigul|puducherry|kollywood|stalin|udhayanidhi|"
                   r"palaniswami|\beps\b|annamalai|seeman|\bntk\b|kanimozhi|vijay|\btvk\b|\bdmk\b|aiadmk|"
                   r"தமிழ|சென்னை|மதுரை|கோவை|திருச்சி")
# Routine news that got almost no reach on our page: party meetings, leaders trading barbs,
# petitions, daily prices, weather alerts. Heavily down-weighted; only truly huge ones get through.
ROUTINE_RE = re.compile(r"gold (rate|price)|silver (rate|price)|petrol|diesel price|vegetable price|"
                        r"weather|fog|cold wave|cold snap|rain alert|\bcouncil\b|resolution|general body|"
                        r"\bslams\b|hits out|lashes out|responds to|reacts to|retorts|petition|memorandum|"
                        r"condemns|demands|urges|appointed|appointment|meeting|meets")
HUMAN_RE = re.compile(r"drown|rescue|killed|dies|death|record|wins|won|viral|escape|arrest|crash|fire|"
                      r"box office|collection|first ever|historic|crore|lakh|students|children|family")
ROUTINE_PENALTY, HUMAN_BONUS = 30, 10

TN_EVERY = int(os.environ.get("TN_EVERY", "2"))   # if the last TN_EVERY posts were not TN, a TN story gets priority
TN_MARGIN = 15                                     # ...as long as it is within this many points of the bar


def category_boost(cat):
    L = load(LEARN, {})
    return L.get("category_weight", {}).get(cat or "", 1.0)


def main():
    now = dt.datetime.now(IST)
    memory = load(STATE, {})
    hist = load(HIST, [])
    cands = collect(now, memory)

    covered = [h for h in hist if h["created"] >= (now - dt.timedelta(hours=48)).isoformat()]
    # stories the editor turned down in the last 24h count as covered too
    covered += [x for x in load(os.path.join(ROOT, "state", "skipped.json"), [])
                if x["created"] >= (now - dt.timedelta(hours=24)).isoformat()]
    today = [h for h in hist if h["created"][:10] == now.strftime("%Y-%m-%d")]
    last_post = max((h["created"] for h in hist), default=None)
    mins_since = (now - dt.datetime.fromisoformat(last_post)).total_seconds() / 60 if last_post else 1e9

    for c in cands:
        c["score"] = round(c["score"] * category_boost(c.get("cat_hint")))
        t = c["title"].lower()
        if ROUTINE_RE.search(t): c["score"] -= ROUTINE_PENALTY; c["signals"].append("routine topic -30")
        if HUMAN_RE.search(t): c["score"] += HUMAN_BONUS; c["signals"].append("human/drama +10")
    cands.sort(key=lambda c: -c["score"])
    fresh = [c for c in cands if not any(similar(c["title"], h["title"]) or
                                          similar(c["search_query"], h.get("query", h["title"]))
                                          for h in covered)]

    bar = THRESHOLD
    if mins_since >= QUIET_DAY_HOURS * 60 and 9 <= now.hour < 22:
        bar = QUIET_DAY_THRESHOLD

    print(f"[radar] {now:%H:%M} IST | {len(cands)} stories, {len(fresh)} not covered | bar {bar} | "
          f"{len(today)} cards today | {mins_since:.0f} min since last")
    for c in fresh[:6]:
        print(f"  {c['score']:>3}  {c['title'][:80]}  <- {'; '.join(c['signals'][:3])}")

    memory["last_run"] = now.isoformat()
    memory["top"] = [{k: c[k] for k in ("title", "score", "signals")} for c in fresh[:10]]
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(memory, open(STATE, "w"), ensure_ascii=False, indent=1)

    reason = None
    if QUIET_START <= now.hour < QUIET_END: reason = "quiet hours"
    elif len(today) >= MAX_PER_DAY: reason = f"daily cap {MAX_PER_DAY} reached"
    elif now.hour < 18 and len(today) >= DAYTIME_CAP: reason = f"daytime cap {DAYTIME_CAP} reached, saving slots for the evening peak"
    elif mins_since < MIN_GAP_MIN: reason = f"last card {mins_since:.0f} min ago"
    elif not fresh or fresh[0]["score"] < bar: reason = "nothing above the bar"
    if reason:
        print(f"[radar] no card: {reason}"); return

    best = fresh[0]
    recent_cats = [h.get("category") for h in sorted(hist, key=lambda h: h["created"])[-TN_EVERY:]]
    if best.get("cat_hint") != "Tamil Nadu" and recent_cats and "Tamil Nadu" not in recent_cats:
        tn = [c for c in fresh if c.get("cat_hint") == "Tamil Nadu" and c["score"] >= bar - TN_MARGIN]
        if tn:
            print(f"[radar] Tamil Nadu first: picking '{tn[0]['title'][:60]}' over '{best['title'][:60]}'")
            best = tn[0]
    print(f"[radar] BREAKOUT {best['score']}: {best['title']}")
    out = os.environ.get("GITHUB_OUTPUT")
    payload = {"title": best["title"], "search_query": best["search_query"],
               "category": best.get("cat_hint"), "score": best["score"],
               "signals": best["signals"], "breaking": True}
    if out:
        with open(out, "a") as f:
            f.write(f"topic={json.dumps(payload, ensure_ascii=False)}\n")
    else:
        print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
