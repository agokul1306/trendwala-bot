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
CACHE = os.path.join(ROOT, ".cache")
HOLD_MINUTES = float(os.environ.get("HOLD_MINUTES", "5"))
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
    if not manual:
        facts = card.get("facts_checked") or []
        if not facts:
            return "no fact-check list"
        for f in facts:
            if len({o.strip().lower() for o in f.get("outlets", []) if o.strip()}) < 2:
                return f"fact confirmed by only one outlet: {f.get('fact', '')[:60]}"
    return None

def recent_history(now, days=7):
    hist = load(HIST, [])
    cutoff = (now - dt.timedelta(days=days)).isoformat()
    return [h for h in hist if h["created"] >= cutoff]

import render_v4
CARD_STYLE = os.environ.get("CARD_STYLE", "v4")   # v4 = "hook" layout; v3 = previous editorial layout
def _render(*a, **k):
    return (render_v4 if CARD_STYLE == "v4" else render).render(*a, **k)

def build_media(pid, card, img, focus, brk, credit):
    """Render the card PNG and the Reel. Returns the Reel path (or None if the Reel failed)."""
    png = os.path.join(CARDS, pid + ".png")
    _render(card, img, png, focus=focus, breaking=brk, credit=credit)
    try:                                   # the Reel is the main format for reach; the card is the fallback
        os.makedirs(REELS, exist_ok=True)
        bg, fg, vo = png + ".bg.png", png + ".fg.png", png + ".vo.mp3"
        _render(card, img, bg, focus=focus, breaking=brk, credit=credit, part="bg")
        _render(card, img, fg, focus=focus, breaking=brk, credit=credit, part="fg")
        # Voiceover is off by default (music only); set VOICEOVER=on to bring it back
        secs = voice.speak(card.get("voiceover", ""), vo) if os.environ.get("VOICEOVER", "off") == "on" else 0.0
        out = reel.make_reel(bg, fg, os.path.join(REELS, pid + ".mp4"), card, breaking=brk,
                             voice_mp3=vo if secs else None, voice_secs=secs)
        for f in (bg, fg, vo):
            if os.path.exists(f): os.remove(f)
        return out
    except Exception as e:
        print(f"[reel] failed, card only: {e}")
        return None

MIN_OUTLETS = int(os.environ.get("MIN_OUTLETS", "3"))
MIN_OUTLETS_TN = int(os.environ.get("MIN_OUTLETS_TN", "2"))  # local TN news is covered by fewer outlets; each fact still needs 2   # a story must be covered by this many outlets
SKIPPED = os.path.join(ROOT, "state", "skipped.json")

def remember_skip(p, now):
    """Remember a story the editor turned down so the radar does not pick it again for a day."""
    cutoff = (now - dt.timedelta(hours=24)).isoformat()
    sk = [x for x in load(SKIPPED, []) if x["created"] >= cutoff]
    sk.append({"title": p.get("title", ""), "query": p.get("search_query", ""), "created": now.isoformat()})
    save(SKIPPED, sk)

def make_card(p, now, hist):
    """Research, write, illustrate and render one story. Returns the card id, or None if skipped."""
    ev = trends.evidence(p["search_query"])
    outlets = {e["source"] for e in ev}
    if p.get("manual"):                    # you sent this story yourself: your note counts as a source
        ev.append({"source": "Trendwala team", "title": p["title"], "snippet": p["title"]})
    elif len(outlets) < (MIN_OUTLETS_TN if (p.get("category") == "Tamil Nadu") else MIN_OUTLETS):
        print(f"[skip] {p['title']}: only {len(outlets)} outlet(s), need {MIN_OUTLETS_TN if p.get('category') == 'Tamil Nadu' else MIN_OUTLETS}"); remember_skip(p, now); return None
    card = writer.write(p, ev, now.strftime("%d %b %Y"))
    if "skip" in card:
        print(f"[skip] {p['title']}: {card['skip']}"); remember_skip(p, now); return None
    card["category"] = p.get("category") or card.get("category") or "Trends"
    card = writer.fix_label_headline(card)
    err = valid(card, manual=bool(p.get("manual")))
    if err:
        print(f"[skip] {p['title']}: {err}"); remember_skip(p, now); return None
    check = writer.verify(card, ev)                     # second, independent fact-check
    if not check["ok"] and any("unavailable" in str(x) for x in check.get("problems", [])):
        check = writer.verify(card, ev)                 # checker hiccup: try once more
    print(f"[verify] {'OK' if check['ok'] else 'PROBLEMS'} by {check.get('by')}: {check.get('problems')}")
    photo = telegram.download_photo(os.environ["PHOTO_FILE_ID"]) if os.environ.get("PHOTO_FILE_ID") else None
    img = photo or imagegen.generate(card["image_prompt"])
    os.makedirs(CACHE, exist_ok=True)
    credit = "Trendwala" if photo else "AI illustration"
    pid = now.strftime("%Y%m%d-%H%M") + "-" + hashlib.md5(p["title"].encode()).hexdigest()[:6]
    open(os.path.join(CACHE, pid + ".img"), "wb").write(img)
    png = os.path.join(CARDS, pid + ".png")
    focus = (0.5, float(card.get("focus_y", 0.4)) if not photo else 0.35)
    brk = bool(p.get("breaking"))
    reel_path = build_media(pid, card, img, focus, brk, credit)
    sensitive = bool(p.get("sensitive") or card.get("sensitive"))
    meta = {"id": pid, "title": p["title"], "category": card["category"], "score": p.get("score"),
            "sensitive": sensitive, "breaking": bool(p.get("breaking")), "signals": p.get("signals"),
            "caption": card["caption"], "image": f"docs/cards/{pid}.png", "card": card,
            "reel": f"docs/reels/{pid}.mp4" if reel_path else None, "own_photo": bool(photo),
            "verify": check, "needs_review": not check["ok"], "evidence": ev, "credit": credit,
            "focus": list(focus),
            "facts_checked": card.get("facts_checked", []), "created": now.isoformat()}
    save(os.path.join(PENDING, pid + ".json"), meta)
    hist.append({"id": pid, "title": p["title"], "query": p["search_query"], "category": card["category"], "created": now.isoformat()})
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
    save(NEW, made)   # only this run's cards: never re-send older ones
    cleanup()
    if not made:
        print("[main] nothing made this run")
    return made

def git_push(msg):
    import subprocess
    run = lambda *c: subprocess.run(["git", "-C", ROOT, *c], check=False, capture_output=True, text=True)
    run("add", "-A", "docs", "state/history.json")
    run("commit", "-m", msg)
    run("pull", "-q", "--rebase")
    return run("push").returncode == 0


def hold_then_release(meta):
    """A flagged card waits HOLD_MINUTES for your tap. With no tap: fix it, re-check it, then post it
    (or drop it if it still can't be confirmed). Your Approve/Reject always wins."""
    import time, kv, publish
    pid = meta["id"]
    deadline = time.time() + HOLD_MINUTES * 60
    while time.time() < deadline:
        if kv.get(f"done:{pid}"):
            print(f"[hold] {pid}: you decided in Telegram"); return
        time.sleep(15)
    kv.put(f"done:{pid}", "posting", ttl=900)             # stop a late button tap from double-posting
    problems = (meta.get("verify") or {}).get("problems") or []
    card, ev = meta["card"], meta.get("evidence", [])
    only_unavailable = problems and all("unavailable" in str(x) for x in problems)
    if only_unavailable:
        check = writer.verify(card, ev)
        if not check["ok"] and not all("unavailable" in str(x) for x in check.get("problems", [])):
            problems = check["problems"]; only_unavailable = False
    if not only_unavailable:
        fixed = writer.fix(card, ev, problems)
        if "skip" in fixed:
            kv.put(f"done:{pid}", "dropped")
            telegram.notify(f"🗑 Dropped (no reply in {HOLD_MINUTES:g} min, couldn't be confirmed): {meta['title']}\n{fixed['skip']}")
            return
        check = writer.verify(fixed, ev)
        if not check["ok"]:
            kv.put(f"done:{pid}", "dropped")
            telegram.notify(f"🗑 Dropped (still unconfirmed after a fix): {meta['title']}\n" + "; ".join(check["problems"])[:500])
            return
        img = open(os.path.join(CACHE, pid + ".img"), "rb").read()
        reel_path = build_media(pid, fixed, img, tuple(meta.get("focus", (0.5, 0.4))), meta.get("breaking", False),
                                meta.get("credit", "AI illustration"))
        meta.update(card=fixed, caption=fixed.get("caption", meta["caption"]), verify=check, needs_review=False,
                    reel=f"docs/reels/{pid}.mp4" if reel_path else None)
        save(os.path.join(PENDING, pid + ".json"), meta)
        git_push(f"fixed card {pid}")
    link, kind = publish.publish(meta)
    kv.put(f"done:{pid}", "posted")
    telegram.notify(f"⏱ No reply in {HOLD_MINUTES:g} min, so I posted the "
                    f"{'checked' if only_unavailable else 'corrected'} version ({kind}): {meta['title']}\n{link}")


def already_posted(pid):
    try:
        import kv
        return bool(kv.get("posted:" + pid)) or (kv.get("done:" + pid) or "") in ("posted", "posting")
    except Exception as e:
        print(f"[notify] posted check failed ({e}); treating as posted to be safe")
        return True

def mark_posted(pid, link):
    try:
        import kv
        kv.put("posted:" + pid, link or "1")
    except Exception as e:
        print(f"[notify] could not record {pid} as posted: {e}")

def notify():
    """Post new cards (auto-post), or hold flagged ones for HOLD_MINUTES and then release them."""
    import publish
    auto = os.environ.get("AUTO_POST", "off").lower()
    held = []
    for pid in load(NEW, []):
        meta = load(os.path.join(PENDING, pid + ".json"), None)
        if not meta:
            continue
        if already_posted(pid):
            print(f"[notify] {pid} was already posted; skipping")
            continue
        can_auto = not meta.get("needs_review") and (
            auto == "all" or (auto == "safe" and not meta.get("sensitive") and len(meta.get("facts_checked", [])) >= 1))
        if can_auto:
            try:
                link, kind = publish.publish(meta)
                mark_posted(pid, link)
                telegram.notify(f"⚡ Auto-posted ({kind}): {meta['title']}\n{link}")
                continue
            except Exception as e:
                telegram.notify(f"Auto-post failed for {pid} ({e}); sending for approval instead.")
        telegram.send_for_approval(pid, os.path.join(ROOT, meta["image"]), meta["caption"], meta)
        if meta.get("needs_review") and auto != "off":
            held.append(meta)
    save(NEW, [])
    for meta in held:
        try:
            hold_then_release(meta)
        except Exception as e:
            telegram.notify(f"Could not release {meta['id']}: {e}")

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
