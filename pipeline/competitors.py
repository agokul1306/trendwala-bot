"""Competitor tracker (official Instagram Business Discovery API: public business/creator accounts only).

For each competitor: followers, posting rate, best posting hours, formats, caption style and their
top posts this week. The AI editor turns that into "what works for them that we can adapt", which
goes into the writer's prompt (via learning.json), the nightly review and the dashboard.

Competitor list: state/competitors.json, plus any added from Telegram ("compete add @name") stored
in the Worker's KV under "competitors".
"""
import datetime as dt, json, os, re, statistics

import requests

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
LIST = os.path.join(ROOT, "state", "competitors.json")
GRAPH = "https://graph.facebook.com/v23.0"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
TAMIL = re.compile("[\u0b80-\u0bff]")


def handles():
    base = json.load(open(LIST)) if os.path.exists(LIST) else []
    try:
        import kv
        extra = json.loads(kv.get("competitors") or "[]")
    except Exception:
        extra = []
    seen, out = set(), []
    for h in base + extra:
        h = h.strip().lstrip("@").lower()
        if h and h not in seen:
            seen.add(h); out.append(h)
    return out[:12]


def fetch(username):
    fields = (f"business_discovery.username({username}){{username,name,followers_count,media_count,"
              f"media.limit(30){{caption,like_count,comments_count,timestamp,media_type,media_product_type,permalink}}}}")
    j = requests.get(f"{GRAPH}/{os.environ['IG_USER_ID']}", timeout=60,
                     params={"fields": fields, "access_token": os.environ["IG_TOKEN"]}).json()
    if "error" in j:
        return {"username": username, "error": j["error"].get("message", "unavailable")[:160]}
    return j["business_discovery"]


def profile(bd):
    if "error" in bd:
        return bd
    now = dt.datetime.now(IST)
    media = (bd.get("media") or {}).get("data", [])
    rows = []
    for m in media:
        ts = dt.datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00")).astimezone(IST)
        cap = m.get("caption") or ""
        fmt = "Reel" if m.get("media_product_type") == "REELS" else ("Carousel" if m.get("media_type") == "CAROUSEL_ALBUM" else "Image")
        rows.append({"ts": ts, "hour": ts.hour, "format": fmt, "likes": m.get("like_count") or 0,
                     "comments": m.get("comments_count") or 0, "caption": cap[:220], "permalink": m.get("permalink"),
                     "cap_len": len(cap), "emoji": len(EMOJI.findall(cap)), "tamil": bool(TAMIL.search(cap)),
                     "hashtags": cap.count("#")})
    if not rows:
        return {"username": bd["username"], "followers": bd.get("followers_count"), "posts_seen": 0}
    span_days = max(1 / 24, (rows[0]["ts"] - rows[-1]["ts"]).total_seconds() / 86400)
    eng = [r["likes"] + r["comments"] for r in rows]
    fol = bd.get("followers_count") or 1
    week = [r for r in rows if (now - r["ts"]).days < 7]
    top = sorted(week or rows, key=lambda r: -(r["likes"] + r["comments"]))[:5]
    hours = {}
    for r in rows:
        hours.setdefault(r["hour"] // 3 * 3, []).append(r["likes"] + r["comments"])
    best_h = sorted(hours.items(), key=lambda kv: -statistics.mean(kv[1]))[:2]
    fmts = {}
    for r in rows:
        fmts.setdefault(r["format"], []).append(r["likes"] + r["comments"])
    return {
        "username": bd["username"], "name": bd.get("name"), "followers": bd.get("followers_count"),
        "posts_per_day": round(len(rows) / span_days, 1),
        "avg_engagement": round(statistics.mean(eng)), "eng_rate_pct": round(100 * statistics.mean(eng) / fol, 2),
        "formats": {k: {"posts": len(v), "avg": round(statistics.mean(v))} for k, v in fmts.items()},
        "best_hours_ist": [f"{h:02d}-{h + 3:02d}" for h, _ in best_h],
        "avg_caption_len": round(statistics.mean(r["cap_len"] for r in rows)),
        "emoji_per_post": round(statistics.mean(r["emoji"] for r in rows), 1),
        "hashtags_per_post": round(statistics.mean(r["hashtags"] for r in rows), 1),
        "tamil_share_pct": round(100 * sum(r["tamil"] for r in rows) / len(rows)),
        "top_posts": [{"caption": r["caption"], "likes": r["likes"], "comments": r["comments"], "format": r["format"],
                       "permalink": r["permalink"], "when": r["ts"].strftime("%d %b %H:%M")} for r in top],
    }


def insights(profiles, ours):
    """AI editor: what works for competitors that Trendwala can adapt (within our rules)."""
    import writer
    prompt = ("You are the growth strategist for @trendwala_in (Instagram news page: Tamil Nadu first, then sports, "
              "cinema, tech, politics, events, viral; posts automatically as Reels with voiceover and our own AI "
              "illustrations; we do NOT repost other people's photos or videos). Compare these competitor profiles "
              "with ours and give 4 specific lessons we can apply in our writing, timing, topics, captions and "
              "formats. Each one sentence, 70-160 characters, concrete. Also give 'caption_style': one sentence "
              "describing the caption style that works best for them. Return JSON "
              "{\"lessons\": [str, str, str, str], \"caption_style\": str}.\n\nCOMPETITORS:\n"
              + json.dumps([{k: v for k, v in p.items() if k != "name"} for p in profiles if "error" not in p],
                           ensure_ascii=False)[:9000]
              + "\n\nOURS:\n" + json.dumps(ours, ensure_ascii=False)[:2000])
    try:
        out = writer._call_json(prompt)
        lessons = [str(x)[:200] for x in (out.get("lessons") or [])][:4]
        return {"lessons": lessons, "caption_style": str(out.get("caption_style", ""))[:220]}
    except Exception as e:
        print(f"[competitors] insight failed: {e}")
        return {"lessons": [], "caption_style": ""}


def run(ours):
    profiles = [profile(fetch(h)) for h in handles()]
    for p in profiles:
        if "error" in p: print(f"[competitors] @{p['username']}: {p['error']}")
    ok = [p for p in profiles if "error" not in p and p.get("posts_seen", 1)]
    return {"updated": dt.datetime.now(IST).isoformat(), "profiles": profiles,
            **(insights(ok, ours) if ok else {"lessons": [], "caption_style": ""})}
