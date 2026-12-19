"""Nightly performance tracker for @trendwala_in.

1. Pulls Instagram insights for every post (reach, views, likes, comments, shares, saves)
   and account totals (followers, reach, profile activity).
2. Matches posts to our cards (category, posting hour, breaking or not, sticker, headline).
3. Learns what works and writes state/learning.json, which the radar and the writer read:
     - category_weight: boosts categories our audience responds to (radar score multiplier)
     - category_rank, top/weak headlines, notes: fed into the writer's prompt
4. Sends a short report to Telegram and keeps history in state/analytics.json.
"""
import datetime as dt, glob, json, os, statistics, sys

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import telegram

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
STORE = os.path.join(ROOT, "state", "analytics.json")
LEARN = os.path.join(ROOT, "state", "learning.json")
GRAPH = "https://graph.facebook.com/v23.0"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
MEDIA_METRICS = ["reach", "views", "likes", "comments", "shares", "saved", "total_interactions"]


def g(path, **params):
    params["access_token"] = os.environ["IG_TOKEN"]
    r = requests.get(f"{GRAPH}/{path}", params=params, timeout=60)
    return r.json()


def media_insights(mid):
    """Ask for all metrics; if Meta rejects one, drop it and ask again."""
    metrics = list(MEDIA_METRICS)
    for _ in range(len(MEDIA_METRICS)):
        j = g(f"{mid}/insights", metric=",".join(metrics))
        if "data" in j:
            return {d["name"]: (d.get("values") or [{}])[0].get("value", d.get("total_value", {}).get("value", 0))
                    for d in j["data"]}
        msg = json.dumps(j.get("error", {}))
        bad = [m for m in metrics if m in msg]
        if not bad: return {}
        metrics = [m for m in metrics if m not in bad]
    return {}


def account_stats(ig):
    out = {}
    info = g(ig, fields="followers_count,media_count")
    out["followers"] = info.get("followers_count")
    for m in ["reach", "views", "profile_views", "accounts_engaged", "total_interactions", "website_clicks"]:
        j = g(f"{ig}/insights", metric=m, period="day", metric_type="total_value")
        if "data" in j and j["data"]:
            out[m] = j["data"][0].get("total_value", {}).get("value")
    return out


def load_cards():
    cards = {}
    for p in glob.glob(os.path.join(ROOT, "docs", "pending", "*.json")):
        m = json.load(open(p))
        cards[m["caption"][:80]] = m
    return cards


def learn(posts):
    """Turn per-post numbers into weights and notes. Needs a few posts before it says much."""
    scored = [p for p in posts if p.get("reach")]
    if not scored:
        return {"updated": dt.datetime.now(IST).isoformat(), "notes": ["Not enough data yet."]}
    for p in scored:
        inter = sum(p.get(k, 0) or 0 for k in ("likes", "comments", "shares", "saved"))
        p["eng_rate"] = inter / max(1, p["reach"])
        # shares and saves are what Instagram rewards most for news pages
        p["value"] = p["reach"] * (1 + 3 * ((p.get("shares", 0) or 0) + (p.get("saved", 0) or 0)) / max(1, p["reach"]))
    avg = statistics.mean(p["value"] for p in scored)

    by_cat = {}
    for p in scored:
        by_cat.setdefault(p.get("category") or "Other", []).append(p["value"])
    weight, rank = {}, []
    for cat, vals in sorted(by_cat.items(), key=lambda kv: -statistics.mean(kv[1])):
        rank.append(f"{cat} ({len(vals)} posts)")
        if len(vals) >= 3:          # only trust a category after 3 posts
            weight[cat] = round(max(0.8, min(1.3, statistics.mean(vals) / avg)), 2)

    by_hour = {}
    for p in scored:
        if p.get("hour") is not None:
            by_hour.setdefault(p["hour"] // 3 * 3, []).append(p["value"])
    best_slots = sorted(by_hour.items(), key=lambda kv: -statistics.mean(kv[1]))

    ranked = sorted([p for p in scored if p.get("headline")], key=lambda p: -p["value"])
    notes = []
    br = [p["value"] for p in scored if p.get("breaking")]
    nb = [p["value"] for p in scored if not p.get("breaking")]
    if len(br) >= 3 and len(nb) >= 3:
        diff = statistics.mean(br) / statistics.mean(nb)
        notes.append(f"Breaking posts get {diff:.1f}x the reach-value of planned ones.")
    st = [p["value"] for p in scored if p.get("sticker")]
    ns = [p["value"] for p in scored if p.get("sticker") is False]
    if len(st) >= 3 and len(ns) >= 3:
        notes.append("Cards with a number sticker do " + ("better" if statistics.mean(st) > statistics.mean(ns) else "worse")
                     + " than cards without one.")
    if best_slots and len(best_slots[0][1]) >= 2:
        h = best_slots[0][0]
        notes.append(f"Best posting window so far: {h:02d}:00-{h+3:02d}:00 IST.")

    return {
        "updated": dt.datetime.now(IST).isoformat(),
        "posts_analysed": len(scored),
        "category_weight": weight,
        "category_rank": [r for r in rank],
        "best_hours_ist": [f"{h:02d}-{h+3:02d}" for h, _ in best_slots[:3]],
        "top_headlines": [p["headline"] for p in ranked[:5]],
        "weak_headlines": [p["headline"] for p in ranked[-3:]] if len(ranked) >= 6 else [],
        "notes": notes,
    }


def main():
    ig = os.environ["IG_USER_ID"]
    now = dt.datetime.now(IST)
    cards = load_cards()
    media = g(f"{ig}/media", fields="id,caption,timestamp,permalink,media_type", limit=50).get("data", [])

    posts = []
    for m in media:
        ts = dt.datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00")).astimezone(IST)
        if (now - ts).days > 30: continue
        c = cards.get((m.get("caption") or "")[:80])
        row = {"media_id": m["id"], "permalink": m.get("permalink"), "posted": ts.isoformat(),
               "hour": ts.hour, "age_h": round((now - ts).total_seconds() / 3600, 1)}
        if c:
            row.update({"card_id": c["id"], "category": c.get("category"), "breaking": c.get("breaking", False),
                        "headline": c["card"]["headline"].replace("[", "").replace("]", ""),
                        "sticker": any(ch.isdigit() for ch in c["card"].get("sticker_value", ""))})
        row.update(media_insights(m["id"]))
        posts.append(row)

    acct = account_stats(ig)
    store = json.load(open(STORE)) if os.path.exists(STORE) else {"days": []}
    prev = store["days"][-1] if store["days"] else {}
    store["days"].append({"date": now.strftime("%Y-%m-%d"), **acct})
    store["days"] = store["days"][-90:]
    store["posts"] = posts
    json.dump(store, open(STORE, "w"), ensure_ascii=False, indent=1)

    L = learn([dict(p) for p in posts])
    json.dump(L, open(LEARN, "w"), ensure_ascii=False, indent=1)

    # --- Telegram report ---
    last24 = [p for p in posts if p["age_h"] <= 24]
    f_now, f_prev = acct.get("followers"), prev.get("followers")
    delta = f" ({f_now - f_prev:+d})" if isinstance(f_now, int) and isinstance(f_prev, int) else ""
    lines = [f"📊 Trendwala daily report, {now:%d %b}",
             f"Followers: {f_now}{delta}",
             f"Account reach today: {acct.get('reach', 'n/a')} · views: {acct.get('views', 'n/a')} · "
             f"profile visits: {acct.get('profile_views', 'n/a')}",
             f"Posts in last 24h: {len(last24)}"]
    for p in sorted(last24, key=lambda p: -(p.get("reach") or 0))[:5]:
        lines.append(f"• {(p.get('headline') or 'post')[:50]}: reach {p.get('reach', 0)}, "
                     f"shares {p.get('shares', 0)}, saves {p.get('saved', 0)}")
    if posts:
        best = max(posts, key=lambda p: p.get("reach") or 0)
        lines.append(f"Best post (30 days): {(best.get('headline') or 'post')[:50]}, reach {best.get('reach', 0)}")
    if L.get("category_weight"):
        lines.append("Boosting: " + ", ".join(f"{k} x{v}" for k, v in L["category_weight"].items()))
    lines += [f"💡 {n}" for n in L.get("notes", [])]
    telegram.notify("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
