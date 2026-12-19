"""Trendwala pipeline.

  python pipeline/main.py generate   find trends, write, illustrate and render cards
  python pipeline/main.py notify     send newly generated cards to Telegram (run after git push)
"""
import datetime as dt, hashlib, json, os, sys, traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trends, writer, imagegen, render, telegram

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
HIST = os.path.join(ROOT, "state", "history.json")
NEW = os.path.join(ROOT, "state", "new_this_run.json")
CARDS, PENDING = os.path.join(ROOT, "docs", "cards"), os.path.join(ROOT, "docs", "pending")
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

def valid(card):
    for k, n in LIMITS.items():
        if not card.get(k) or len(card[k].replace("[", "").replace("]", "")) > n:
            return f"{k} missing or longer than {n}"
    if len(card.get("sticker_label", "")) > 24 or len(card.get("sticker_value", "")) > 8:
        return "sticker too long"
    if len({s.strip() for s in card.get("sources", "").split(",") if s.strip()}) < 2:
        return "fewer than two sources"
    return None

def generate():
    now = dt.datetime.now(IST)
    hist = load(HIST, [])
    cutoff = (now - dt.timedelta(days=7)).isoformat()
    hist = [h for h in hist if h["created"] >= cutoff]
    recent = [h["title"] for h in hist]

    cands = trends.candidates()
    print(f"[main] {len(cands)} candidates")
    picks = writer.pick(cands, recent, n=POSTS_PER_RUN + 2)
    picks.sort(key=lambda p: -p.get("score", 0))

    made = []
    for p in picks:
        if len(made) >= POSTS_PER_RUN: break
        try:
            ev = trends.evidence(p["search_query"])
            outlets = {e["source"] for e in ev}
            if len(outlets) < 2:
                print(f"[skip] {p['title']}: only {len(outlets)} outlet(s)"); continue
            card = writer.write(p, ev, now.strftime("%d %b %Y"))
            if "skip" in card:
                print(f"[skip] {p['title']}: {card['skip']}"); continue
            card["category"] = p["category"]
            err = valid(card)
            if err:
                print(f"[skip] {p['title']}: {err}"); continue
            img = imagegen.generate(card["image_prompt"])
            pid = now.strftime("%Y%m%d-%H%M") + "-" + hashlib.md5(p["title"].encode()).hexdigest()[:6]
            png = os.path.join(CARDS, pid + ".png")
            render.render(card, img, png, focus=(0.5, float(card.get("focus_y", 0.45))))
            meta = {"id": pid, "title": p["title"], "category": p["category"], "score": p.get("score"),
                    "sensitive": p.get("sensitive", False), "caption": card["caption"],
                    "image": f"docs/cards/{pid}.png", "card": card,
                    "facts_checked": card.get("facts_checked", []), "created": now.isoformat()}
            save(os.path.join(PENDING, pid + ".json"), meta)
            hist.append({"id": pid, "title": p["title"], "created": now.isoformat()})
            made.append(pid)
            print(f"[made] {pid} {p['title']}")
        except Exception:
            print(f"[error] {p.get('title')}"); traceback.print_exc()

    save(HIST, hist)
    save(NEW, made)
    if not made:
        print("[main] nothing made this run")

def notify():
    for pid in load(NEW, []):
        meta = load(os.path.join(PENDING, pid + ".json"), None)
        if meta:
            telegram.send_for_approval(pid, os.path.join(ROOT, meta["image"]), meta["caption"], meta)
    save(NEW, [])

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "generate"
    try:
        {"generate": generate, "notify": notify}[cmd]()
    except Exception as e:
        if os.environ.get("TG_BOT_TOKEN"):
            telegram.notify(f"Trendwala pipeline error in '{cmd}': {e}")
        raise
