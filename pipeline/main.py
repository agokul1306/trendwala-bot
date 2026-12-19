"""Trendwala pipeline.

  python pipeline/main.py generate   find trends (or TOPIC env), write, illustrate and render cards
  python pipeline/main.py notify     send newly generated cards to Telegram (run after git push)
"""
import datetime as dt, hashlib, json, os, sys, traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trends, writer, imagegen, render, reel, voice, telegram

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
HIST = os.path.join(ROOT, "state", "history.json")
NEW = os.path.join(ROOT, "state", "new_this_run.json")
CARDS, PENDING = os.path.join(ROOT, "docs", "cards"), os.path.join(ROOT, "docs", "pending")
REELS = os.path.join(ROOT, "docs", "reels")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
POSTS_PER_RUN = int(os.environ.get("POSTS_PER_RUN", "1"))

LIMITS = {"headline": 70, "context": 170, "take": 110}

def load(path, default):
    try:
        with open(path) as f: return json.load(f)
    except FileNotFoundError:
        return default

def save(path, obj):
    with open(path, "w") as f: json.dump(obj, f, ensure_ascii=False, indent=1)

def valid(card, manual=False):
    for k, n in LIMITS.items():
        if not card.get(k) or len(card[k].replace("[", "").replace("]", "")) > n:
            return f"{k} missing or longer than {n}"
    if len(card.get("sticker_label", "")) > 24 or len(card.get("sticker_value", "")) > 8:
        return "sticker too long"
    if not manual and len({s.strip() for s in card.get("sources", "").split(",") if s.strip()}) < 2:
        return "fewer than two sources"
    return None

def recent_history(now, days=7):
    hist = load(HIST, [])
    cutoff = (now - dt.timedelta(days=days)).isoformat()
    return [h for h in hist if h["created"] >= cutoff]

def make_card(p, now, hist):
    """Research, write, illustrate and render one story. Returns the card id, or None if skipped."""
    ev = trends.evidence(p["search_query"])
    outlets = {e["source"] for e in ev}
    if p.get("manual"):                    # you sent this story yourself: your note counts as a source
        ev.append({"source": "Trendwala team", "title": p["title"], "snippet": p["title"]})
    elif len(outlets) < 2:
        print(f"[skip] {p['title']}: only {len(outlets)} outlet(s)"); return None
    card = writer.write(p, ev, now.strftime("%d %b %Y"))
    if "skip" in card:
        print(f"[skip] {p['title']}: {card['skip']}"); return None
    card["category"] = p.get("category") or card.get("category") or "Trends"
    err = valid(card, manual=bool(p.get("manual")))
    if err:
        print(f"[skip] {p['title']}: {err}"); return None
    check = writer.verify(card, ev)                     # second, independent fact-check
    print(f"[verify] {'OK' if check['ok'] else 'PROBLEMS'} by {check.get('by')}: {check.get('problems')}")
    photo = telegram.download_photo(os.environ["PHOTO_FILE_ID"]) if os.environ.get("PHOTO_FILE_ID") else None
    img = photo or imagegen.generate(card["image_prompt"])
    credit = "Trendwala" if photo else "AI illustration"
    pid = now.strftime("%Y%m%d-%H%M") + "-" + hashlib.md5(p["title"].encode()).hexdigest()[:6]
    png = os.path.join(CARDS, pid + ".png")
    focus = (0.5, float(card.get("focus_y", 0.4)) if not photo else 0.35)
    brk = bool(p.get("breaking"))
    render.render(card, img, png, focus=focus, breaking=brk, credit=credit)
    reel_path = None
    try:                                   # the Reel is the main format for reach; the card is the fallback
        os.makedirs(REELS, exist_ok=True)
        bg, fg = png + ".bg.png", png + ".fg.png"
        render.render(card, img, bg, focus=focus, breaking=brk, credit=credit, part="bg")
        render.render(card, img, fg, focus=focus, breaking=brk, credit=credit, part="fg")
        vo = png + ".vo.mp3"
        secs = voice.speak(card.get("voiceover", ""), vo)
        reel_path = reel.make_reel(bg, fg, os.path.join(REELS, pid + ".mp4"), card, breaking=brk,
                                   voice_mp3=vo if secs else None, voice_secs=secs)
        for f in (bg, fg, vo):
            if os.path.exists(f): os.remove(f)
    except Exception as e:
        print(f"[reel] failed, card only: {e}")
    sensitive = bool(p.get("sensitive") or card.get("sensitive"))
    meta = {"id": pid, "title": p["title"], "category": card["category"], "score": p.get("score"),
            "sensitive": sensitive, "breaking": bool(p.get("breaking")), "signals": p.get("signals"),
            "caption": card["caption"], "image": f"docs/cards/{pid}.png", "card": card,
            "reel": f"docs/reels/{pid}.mp4" if reel_path else None, "own_photo": bool(photo),
            "verify": check, "needs_review": not check["ok"],
            "facts_checked": card.get("facts_checked", []), "created": now.isoformat()}
    save(os.path.join(PENDING, pid + ".json"), meta)
    hist.append({"id": pid, "title": p["title"], "query": p["search_query"], "created": now.isoformat()})
    print(f"[made] {pid} {p['title']}")
    return pid

def cleanup(days=10):
    """Delete Reel videos older than `days` (already posted; keeps the repo small)."""
    cutoff = (dt.datetime.now(IST) - dt.timedelta(days=days)).strftime("%Y%m%d")
    for f in os.listdir(REELS) if os.path.isdir(REELS) else []:
        if f[:8].isdigit() and f[:8] < cutoff:
            os.remove(os.path.join(REELS, f))

def generate(topic=None):
    """Make cards. With a topic, make one card about it; otherwise let the editor pick."""
    now = dt.datetime.now(IST)
    hist = recent_history(now)
    if topic:
        if topic.startswith("{"):            # full payload from the radar
            picks = [json.loads(topic)]
        else:                                # a plain topic typed by hand
            picks = [{"title": topic, "search_query": " ".join(topic.split()[:8]), "category": None,
                      "score": None, "manual": True}]
    else:
        cands = trends.candidates()
        print(f"[main] {len(cands)} candidates")
        picks = writer.pick(cands, [h["title"] for h in hist], n=POSTS_PER_RUN + 2)
        picks.sort(key=lambda p: -p.get("score", 0))
    made = []
    for p in picks:
        if len(made) >= POSTS_PER_RUN: break
        try:
            pid = make_card(p, now, hist)
            if pid: made.append(pid)
        except Exception:
            print(f"[error] {p.get('title')}"); traceback.print_exc()
    save(HIST, hist)
    save(NEW, load(NEW, []) + made)
    cleanup()
    if not made:
        print("[main] nothing made this run")
    return made

def notify():
    """Send new cards to Telegram, or post them straight away when auto-post allows it."""
    import publish
    auto = os.environ.get("AUTO_POST", "off").lower()
    for pid in load(NEW, []):
        meta = load(os.path.join(PENDING, pid + ".json"), None)
        if not meta:
            continue
        can_auto = not meta.get("needs_review") and (
            auto == "all" or (auto == "safe" and not meta.get("sensitive") and len(meta.get("facts_checked", [])) >= 1))
        if can_auto:
            try:
                link, kind = publish.publish(meta)
                telegram.notify(f"⚡ Auto-posted ({kind}): {meta['title']}\n{link}")
                continue
            except Exception as e:
                telegram.notify(f"Auto-post failed for {pid} ({e}); sending for approval instead.")
        telegram.send_for_approval(pid, os.path.join(ROOT, meta["image"]), meta["caption"], meta)
    save(NEW, [])

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "generate"
    topic = os.environ.get("TOPIC", "").strip() or None
    try:
        if cmd == "generate": generate(topic)
        else: {"notify": notify}[cmd]()
    except Exception as e:
        if os.environ.get("TG_BOT_TOKEN"):
            telegram.notify(f"Trendwala pipeline error in '{cmd}': {e}")
        raise
