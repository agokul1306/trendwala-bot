"""Performance tracker and growth review for @trendwala_in.

Runs every 3 hours (silent, refreshes the dashboard) and nightly at 23:07 IST (REPORT=1: also sends
the growth review to Telegram).

1. Pulls Instagram insights for every post (reach, views, likes, comments, shares, saves) and account
   totals (followers, reach, views, profile visits).
2. Matches posts to our cards: category, format (Reel or post), template, hour, breaking or not.
3. Learns what works -> state/learning.json (read by the radar and the writer):
     category_weight (radar boost), best formats / hours / topics, top and weak headlines, notes,
     next_steps (3 concrete actions, written by the AI editor from the numbers)
4. Writes state/dashboard.json (served by the Worker's /dashboard page) and keeps daily history.
"""
import datetime as dt, glob, json, os, statistics, sys

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import telegram

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
STORE = os.path.join(ROOT, "state", "analytics.json")
LEARN = os.path.join(ROOT, "state", "learning.json")
DASH = os.path.join(ROOT, "state", "dashboard.json")
COMP = os.path.join(ROOT, "state", "competition.json")
REVIEWS = os.path.join(ROOT, "state", "reviews.json")
HIST = os.path.join(ROOT, "state", "history.json")
GRAPH = "https://graph.facebook.com/v23.0"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
MEDIA_METRICS = ["reach", "views", "likes", "comments", "shares", "saved", "total_interactions"]
MIN_N = 3     # trust a group (category, hour, format) only after this many posts


def g(path, **params):
    params["access_token"] = os.environ["IG_TOKEN"]
    return requests.get(f"{GRAPH}/{path}", params=params, timeout=60).json()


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
    out["media_count"] = info.get("media_count")
    for m in ["reach", "views", "profile_views", "accounts_engaged", "total_interactions"]:
        j = g(f"{ig}/insights", metric=m, period="day", metric_type="total_value")
        if "data" in j and j["data"]:
            out[m] = j["data"][0].get("total_value", {}).get("value")
    return out


def load_cards():
    cards = {}
    for p in glob.glob(os.path.join(ROOT, "docs", "pending", "*.json")):
        m = json.load(open(p))
        cards[(m.get("caption") or "")[:80]] = m
    return cards


def value(p):
    """One score per post: reach, boosted by shares and saves (what Instagram rewards most for news)."""
    r = p.get("reach") or 0
    return r * (1 + 3 * ((p.get("shares") or 0) + (p.get("saved") or 0)) / max(1, r))


def group(posts, key):
    out = {}
    for p in posts:
        k = key(p)
        if k is not None:
            out.setdefault(k, []).append(p)
    rows = []
    for k, ps in out.items():
        rows.append({"name": k, "posts": len(ps), "avg_reach": round(statistics.mean((p.get("reach") or 0) for p in ps)),
                     "avg_value": round(statistics.mean(value(p) for p in ps)),
                     "shares": sum(p.get("shares") or 0 for p in ps), "saves": sum(p.get("saved") or 0 for p in ps)})
    return sorted(rows, key=lambda r: -r["avg_value"])


def next_steps(summary):
    """Three concrete actions from the numbers, written by the AI editor; plain fallback if it is down."""
    try:
        import writer
        prompt = ("You are the growth strategist for @trendwala_in, an Instagram news page focused on Tamil Nadu, "
                  "then sports, cinema, tech, politics, events and viral stories. It posts automatically as Reels "
                  "with voiceover. From the stats below, give exactly 3 specific, practical next steps for the "
                  "next 24 hours (what to post more or less of, when, which format, what to try). Each step is one full "
                  "sentence of 70-150 characters that says what to do AND why, e.g. 'Post 2 extra Tamil Nadu politics "
                  "Reels between 7 and 10 PM: that window and topic got the most shares this week.' If reach is near "
                  "zero, the page is not being discovered yet: focus on discovery (hashtags, Reels consistency, local "
                  "Chennai/Tamil Nadu stories, collaborations) rather than comparing tiny numbers. "
                  "Return JSON {\"steps\": [str, str, str]}.\n\n"
                  + json.dumps(summary, ensure_ascii=False)[:6000])
        steps = [str(x).strip() for x in (writer._call_json(prompt).get("steps") or [])]
        if len(steps) >= 3 and all(len(x) >= 40 for x in steps[:3]):
            return [x[:220] for x in steps[:3]]
        print(f"[analytics] next steps too thin, using fallback: {steps}")
    except Exception as e:
        print(f"[analytics] next steps fallback: {e}")
    steps = []
    if (summary.get("avg_reach_7d") or 0) < 20:
        steps.append("Reach is near zero, so the page isn't being discovered yet: keep 6-10 Reels a day going for a full week.")
        steps.append("Share today's best Reel to your own Story and WhatsApp groups; early views help Instagram test it wider.")
    if summary.get("best_category"):
        steps.append(f"Post more {summary['best_category']} stories: they have the best response so far.")
    if summary.get("best_hours"):
        steps.append(f"Your strongest posting window so far is {summary['best_hours']} IST; make sure big stories land there.")
    steps.append("Keep Tamil Nadu stories first in line: local news gets shared more inside local networks.")
    return steps[:3]


def review_posts(posts, avg_reach, comp):
    """Review each of our posts once, about a day after it went out: numbers vs our average, plus an
    editor's verdict on hook, topic, timing and caption, measured against what works for competitors."""
    done = json.load(open(REVIEWS)) if os.path.exists(REVIEWS) else {}
    due = [p for p in posts if 20 <= p["age_h"] <= 72 and p["media_id"] not in done][:8]
    if not due:
        return done, []
    import writer
    new = []
    for p in due:
        facts = {k: p.get(k) for k in ("headline", "category", "format", "template", "hour", "breaking", "reach",
                                       "views", "likes", "comments", "shares", "saved")}
        prompt = ("You review one Instagram post for @trendwala_in, a new Tamil Nadu-first news page. Our average reach "
                  f"per post is {avg_reach}. Competitor lessons: {json.dumps(comp.get('lessons', []), ensure_ascii=False)}. "
                  "Give a verdict (one of: strong, ok, weak), one short line on what worked, and one concrete "
                  "change for next time (hook, topic, timing, caption or format). Each line under 130 characters. "
                  "Return JSON {\"verdict\": str, \"worked\": str, \"change\": str}.\n\nPOST:\n"
                  + json.dumps(facts, ensure_ascii=False))
        try:
            r = writer._call_json(prompt)
            rec = {"verdict": str(r.get("verdict", "ok"))[:10], "worked": str(r.get("worked", ""))[:160],
                   "change": str(r.get("change", ""))[:160], "reach": p.get("reach"), "headline": p.get("headline"),
                   "reviewed": dt.datetime.now(IST).isoformat()}
        except Exception as e:
            print(f"[review] {p['media_id']}: {e}"); continue
        done[p["media_id"]] = rec
        new.append(rec)
    json.dump(done, open(REVIEWS, "w"), ensure_ascii=False, indent=1)
    return done, new


def learn(posts):
    scored = [p for p in posts if p.get("reach") is not None]
    L = {"updated": dt.datetime.now(IST).isoformat(), "posts_analysed": len(scored)}
    if not scored:
        L["notes"] = ["Not enough data yet."]
        return L
    avg = statistics.mean(value(p) for p in scored) or 1
    cats = group(scored, lambda p: p.get("category") or "Other")
    L["category_rank"] = [f"{c['name']} ({c['posts']} posts)" for c in cats]
    L["category_weight"] = {c["name"]: round(max(0.8, min(1.3, c["avg_value"] / avg)), 2)
                            for c in cats if c["posts"] >= MIN_N and avg > 0}
    hours = group(scored, lambda p: f"{p['hour'] // 3 * 3:02d}-{p['hour'] // 3 * 3 + 3:02d}" if p.get("hour") is not None else None)
    formats = group(scored, lambda p: p.get("format"))
    templates = group(scored, lambda p: p.get("template"))
    L["best_hours_ist"] = [h["name"] for h in hours if h["posts"] >= 2][:3]
    L["formats"], L["templates"], L["categories"], L["hours"] = formats, templates, cats, hours
    ranked = sorted([p for p in scored if p.get("headline")], key=lambda p: -value(p))
    L["top_headlines"] = [p["headline"] for p in ranked[:5]]
    L["weak_headlines"] = [p["headline"] for p in ranked[-3:]] if len(ranked) >= 6 else []
    notes = []
    fm = {f["name"]: f for f in formats}
    if "Reel" in fm and "Post" in fm and fm["Reel"]["posts"] >= MIN_N and fm["Post"]["posts"] >= MIN_N:
        ratio = fm["Reel"]["avg_reach"] / max(1, fm["Post"]["avg_reach"])
        notes.append(f"Reels reach {ratio:.1f}x what image posts reach.")
    br = [value(p) for p in scored if p.get("breaking")]
    nb = [value(p) for p in scored if not p.get("breaking")]
    if len(br) >= MIN_N and len(nb) >= MIN_N:
        notes.append(f"Breaking posts get {statistics.mean(br) / max(1, statistics.mean(nb)):.1f}x the response of others.")
    L["notes"] = notes or (["Still collecting data: insights become useful after about 15-20 posts."] if len(scored) < 15 else [])
    return L


def main():
    ig = os.environ["IG_USER_ID"]
    now = dt.datetime.now(IST)
    report = os.environ.get("REPORT", "1") == "1"
    cards = load_cards()
    media = g(f"{ig}/media", fields="id,caption,timestamp,permalink,media_type,media_product_type", limit=60).get("data", [])

    posts = []
    for m in media:
        ts = dt.datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00")).astimezone(IST)
        if (now - ts).days > 30: continue
        c = cards.get((m.get("caption") or "")[:80])
        row = {"media_id": m["id"], "permalink": m.get("permalink"), "posted": ts.isoformat(), "hour": ts.hour,
               "age_h": round((now - ts).total_seconds() / 3600, 1),
               "format": "Reel" if m.get("media_product_type") == "REELS" else ("Carousel" if m.get("media_type") == "CAROUSEL_ALBUM" else "Post")}
        if c:
            row.update({"card_id": c["id"], "category": c.get("category"), "breaking": c.get("breaking", False),
                        "template": c["card"].get("template", "standard"),
                        "headline": c["card"]["headline"].replace("[", "").replace("]", "")})
        else:
            row["headline"] = (m.get("caption") or "post").split("\n")[0][:70]
        row.update(media_insights(m["id"]))
        posts.append(row)

    acct = account_stats(ig)
    store = json.load(open(STORE)) if os.path.exists(STORE) else {"days": []}
    today = now.strftime("%Y-%m-%d")
    store["days"] = [d for d in store["days"] if d["date"] != today] + [{"date": today, **acct}]
    store["days"] = store["days"][-90:]
    store["posts"] = posts
    json.dump(store, open(STORE, "w"), ensure_ascii=False, indent=1)

    L = learn([dict(p) for p in posts])
    days = store["days"]
    f_now = acct.get("followers")
    f_week = next((d.get("followers") for d in days if d["date"] <= (now - dt.timedelta(days=7)).strftime("%Y-%m-%d")), days[0].get("followers"))
    last24 = [p for p in posts if p["age_h"] <= 24]
    last7 = [p for p in posts if p["age_h"] <= 24 * 7]
    best = max(posts, key=value) if posts else None
    summary = {
        "followers": f_now, "followers_change_7d": (f_now - f_week) if isinstance(f_now, int) and isinstance(f_week, int) else None,
        "posts_24h": len(last24), "posts_7d": len(last7),
        "avg_reach_7d": round(statistics.mean((p.get("reach") or 0) for p in last7)) if last7 else 0,
        "best_category": (L.get("categories") or [{}])[0].get("name") if L.get("categories") else None,
        "best_hours": (L.get("best_hours_ist") or [None])[0],
        "formats": L.get("formats"), "categories": (L.get("categories") or [])[:6], "templates": L.get("templates"),
        "top_headlines": L.get("top_headlines"), "notes": L.get("notes"),
    }
    prev_L = json.load(open(LEARN)) if os.path.exists(LEARN) else {}
    if report:
        import competitors
        comp = competitors.run({"followers": f_now, "posts_7d": len(last7), "avg_reach_7d": summary["avg_reach_7d"],
                                "formats": L.get("formats"), "top_headlines": L.get("top_headlines")})
        json.dump(comp, open(COMP, "w"), ensure_ascii=False, indent=1)
    else:
        comp = json.load(open(COMP)) if os.path.exists(COMP) else {}
    summary["competitor_lessons"] = comp.get("lessons", [])
    L["competitor_lessons"] = comp.get("lessons", [])
    L["caption_style"] = comp.get("caption_style", "")
    reviews, new_reviews = review_posts(posts, summary["avg_reach_7d"], comp) if report else (
        json.load(open(REVIEWS)) if os.path.exists(REVIEWS) else {}, [])
    changes = [r["change"] for r in reviews.values() if r.get("change")][-6:]
    L["post_review_changes"] = changes
    if report or not prev_L:
        L["next_steps"] = next_steps(summary)
    else:                                   # keep the nightly next steps between silent refreshes
        L["next_steps"] = prev_L.get("next_steps", [])
    json.dump(L, open(LEARN, "w"), ensure_ascii=False, indent=1)

    hist = json.load(open(HIST)) if os.path.exists(HIST) else []
    dash = {
        "updated": now.isoformat(), "account": acct, "summary": summary, "days": days[-30:],
        "posts": [{**p, "review": reviews.get(p["media_id"])} for p in sorted(posts, key=lambda p: p["posted"], reverse=True)[:40]],
        "competition": {k: comp.get(k) for k in ("updated", "lessons", "caption_style")} | {
            "profiles": [{k: v for k, v in pr.items() if k != "top_posts"} | {"top_posts": (pr.get("top_posts") or [])[:3]}
                         for pr in comp.get("profiles", [])]},
        "best_post": best, "learning": L,
        "cards_made_today": sum(1 for h in hist if h["created"][:10] == today),
    }
    json.dump(dash, open(DASH, "w"), ensure_ascii=False, indent=1)

    if not report:
        print("[analytics] dashboard refreshed"); return
    ch = summary["followers_change_7d"]
    lines = [f"📈 Trendwala growth review, {now:%d %b}",
             f"Followers: {f_now}" + (f" ({ch:+d} this week)" if ch is not None else ""),
             f"Today: reach {acct.get('reach', 'n/a')}, views {acct.get('views', 'n/a')}, profile visits {acct.get('profile_views', 'n/a')}",
             f"Posts: {len(last24)} today, {len(last7)} this week, avg reach {summary['avg_reach_7d']}"]
    if L.get("formats"):
        lines.append("Best format: " + ", ".join(f"{f['name']} (avg reach {f['avg_reach']})" for f in L["formats"][:2]))
    if L.get("categories"):
        lines.append("Best topics: " + ", ".join(f"{c['name']} ({c['avg_reach']})" for c in L["categories"][:3]))
    if L.get("best_hours_ist"):
        lines.append("Best times (IST): " + ", ".join(L["best_hours_ist"]))
    if best:
        lines.append(f"Top post: {best.get('headline', '')[:60]} (reach {best.get('reach', 0)}, shares {best.get('shares', 0)})")
    lines += [f"💡 {n}" for n in L.get("notes", [])]
    for r in new_reviews[:5]:
        icon = {"strong": "🟢", "ok": "🟡", "weak": "🔴"}.get(r["verdict"].lower(), "🟡")
        lines.append(f"{icon} {r['headline'][:45]} (reach {r.get('reach', 0)}): {r['change']}")
    profs = [p for p in comp.get("profiles", []) if "error" not in p and p.get("followers")]
    if profs:
        lines.append("Competitors: " + "; ".join(f"@{p['username']} {p['followers']:,} followers, {p.get('posts_per_day', 0)}/day, "
                                                 f"avg {p.get('avg_engagement', 0):,} likes+comments" for p in profs[:3]))
    lines += [f"🔍 {x}" for x in comp.get("lessons", [])[:3]]
    lines.append("Next steps:")
    lines += [f"{i}. {s}" for i, s in enumerate(L["next_steps"], 1)]
    if os.environ.get("DASH_URL"):
        lines.append(f"Dashboard: {os.environ['DASH_URL']}")
    telegram.notify("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
