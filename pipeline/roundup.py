"""Nightly "Tamil Nadu Today: Top 5" carousel.

Picks the day's best Tamil Nadu stories (by real Instagram reach, else by radar score), makes
a cover slide, one slide per story (v4 design with a "#1"... rank tag) and a closing slide,
then publishes them as one Instagram carousel. Carousels get saved and shared more than single
posts, and Instagram shows them again to people who skipped the first slide.

  python pipeline/roundup.py build     # make slides + caption -> docs/roundup/<date>/
  python pipeline/roundup.py publish   # post the carousel (after the slides are pushed)
"""
import os, sys, json, re, subprocess, tempfile, datetime as dt
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import render_v4, imagegen, telegram
from render import W, H, X0, X1, IND, INK, SAFF, MAG, VIO, CREAM, QUIET, HEAD, tw, wrap, esc, icon

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
N = int(os.environ.get("ROUNDUP_SIZE", "5"))
GRAPH = "https://graph.facebook.com/v23.0"


def load(p, d):
    try: return json.load(open(p))
    except Exception: return d


def plain(h):
    return re.sub(r"[\[\]]", "", h or "").strip()


def pick(today):
    hist = [h for h in load(os.path.join(ROOT, "state", "history.json"), []) if h["created"][:10] == today]
    reach = {p.get("card_id"): p.get("reach", 0) for p in load(os.path.join(ROOT, "state", "dashboard.json"), {}).get("posts", [])}
    items = []
    for h in hist:
        m = load(os.path.join(ROOT, "docs", "pending", h["id"] + ".json"), None)
        if not m or not m.get("card"): continue
        items.append({**m, "reach": reach.get(h["id"], 0)})
    tn = [m for m in items if m.get("category") == "Tamil Nadu"]
    rest = [m for m in items if m.get("category") != "Tamil Nadu"]
    key = lambda m: (m["reach"], m.get("score") or 0)
    chosen = sorted(tn, key=key, reverse=True)[:N]
    if len(chosen) < N:                                   # fill with the day's best other stories
        chosen += sorted(rest, key=key, reverse=True)[:N - len(chosen)]
    return chosen


def svg_png(svg, out):
    with tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False) as f:
        f.write(svg); path = f.name
    subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), path, "-o", out], check=True)
    os.unlink(path)


DEFS = f'''<defs>
 <linearGradient id="tile" x1="0.05" y1="0" x2="0.95" y2="1"><stop offset="0" stop-color="{SAFF}"/><stop offset="0.6" stop-color="{MAG}"/><stop offset="1" stop-color="{VIO}"/></linearGradient>
 <linearGradient id="bar" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{SAFF}"/><stop offset="0.55" stop-color="{MAG}"/><stop offset="1" stop-color="{VIO}"/></linearGradient>
 <radialGradient id="glow" cx="0.85" cy="0.1" r="0.9"><stop offset="0" stop-color="{MAG}" stop-opacity="0.45"/><stop offset="1" stop-color="{IND}" stop-opacity="0"/></radialGradient>
</defs>'''


def cover(stories, date_label, out):
    rows, y = [], 640
    for i, m in enumerate(stories, 1):
        lines = wrap(plain(m["card"]["headline"]), "Inter-Bold.otf", 40, X1 - X0 - 100)[:2]
        rows.append(f'<text x="{X0}" y="{y + 46}" font-family="Anton" font-size="66" fill="{SAFF}">{i}</text>')
        for j, l in enumerate(lines):
            rows.append(f'<text x="{X0 + 90}" y="{y + 42 + 50 * j}" font-family="Inter" font-weight="700" '
                        f'font-size="40" fill="#FFFFFF">{esc(l)}</text>')
        y += 50 * len(lines) + 56
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
{DEFS}
<rect width="{W}" height="{H}" fill="{IND}"/><rect width="{W}" height="{H}" fill="url(#glow)"/>
{icon(X0, 64, 0.6)}
<text x="{X0 + 78}" y="108" font-family="Unbounded" font-weight="900" font-size="34" letter-spacing="-1" fill="#FFFFFF">trendwala</text>
<text x="{X0}" y="300" font-family="Anton" font-size="150" fill="#FFFFFF">TAMIL NADU</text>
<rect x="{X0 - 10}" y="330" width="{tw('TODAY: TOP ' + str(len(stories)), HEAD, 150) + 26:.0f}" height="160" rx="8" fill="{SAFF}"/>
<text x="{X0 + 3}" y="470" font-family="Anton" font-size="150" fill="{IND}">TODAY: TOP {len(stories)}</text>
<text x="{X0}" y="562" font-family="Inter" font-weight="600" font-size="32" fill="{CREAM}" fill-opacity="0.85">{esc(date_label)}  |  The stories everyone is talking about</text>
{"".join(rows)}
<text x="{X1}" y="{H - 60}" text-anchor="end" font-family="Inter" font-weight="800" font-size="30" fill="{SAFF}">Swipe for the full stories ➜</text>
<rect y="{H - 8}" width="{W}" height="8" fill="url(#bar)"/>
</svg>'''
    svg_png(svg, out)


def closing(out, line1="WHICH STORY HIT YOU", line2="THE MOST?", ask="Comment the number, 1 to 5"):
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
{DEFS}
<rect width="{W}" height="{H}" fill="{IND}"/><rect width="{W}" height="{H}" fill="url(#glow)"/>
{icon(W / 2 - 75, 330, 1.5)}
<text x="{W / 2}" y="640" text-anchor="middle" font-family="Anton" font-size="104" fill="#FFFFFF">{esc(line1)}</text>
<text x="{W / 2}" y="760" text-anchor="middle" font-family="Anton" font-size="104" fill="{SAFF}">{esc(line2)}</text>
<text x="{W / 2}" y="850" text-anchor="middle" font-family="Inter" font-weight="600" font-size="36" fill="{CREAM}">{esc(ask)}</text>
<rect x="{W / 2 - 330}" y="960" width="660" height="110" rx="55" fill="url(#bar)"/>
<text x="{W / 2}" y="1032" text-anchor="middle" font-family="Unbounded" font-weight="800" font-size="40" fill="#FFFFFF">Follow @trendwala_in</text>
<text x="{W / 2}" y="1140" text-anchor="middle" font-family="Inter" font-weight="500" font-size="30" fill="{QUIET}">Tamil Nadu and India news, fast and fact-checked. Every night: Top 5.</text>
<rect y="{H - 8}" width="{W}" height="8" fill="url(#bar)"/>
</svg>'''
    svg_png(svg, out)


def caption(stories, date_label):
    lines = [f"🔥 Tamil Nadu today in {len(stories)} stories ({date_label}). Swipe ➜", ""]
    for i, m in enumerate(stories, 1):
        lines.append(f"{i}. {plain(m['card']['headline'])}")
    lines += ["", "Which one surprised you the most? Comment the number 👇", "",
              "Sources: " + ", ".join(sorted({s.strip() for m in stories for s in m['card'].get('sources', '').split(',') if s.strip()})[:6]),
              "", "#tamilnadu #chennai #tamilnews #tamilnadunews #chennainews #todaynews #newsupdate #trendwala #top5"]
    return "\n".join(lines)


def build():
    now = dt.datetime.now(IST)
    if os.environ.get("ROUNDUP_DATE"):                 # test a past day: build only, never publish
        now = dt.datetime.fromisoformat(os.environ["ROUNDUP_DATE"] + "T20:00:00+05:30")
    today = now.strftime("%Y-%m-%d")
    stories = pick(today)
    import writer
    for m in stories:                                  # clean up any "[Label] ..." headlines
        m["card"] = writer.fix_label_headline(dict(m["card"]))
    if len(stories) < 3:
        print(f"[roundup] only {len(stories)} stories today; skipping"); return
    out_dir = os.path.join(ROOT, "docs", "roundup", today)
    os.makedirs(out_dir, exist_ok=True)
    date_label = now.strftime("%d %b %Y").lstrip("0")
    slides = [os.path.join(out_dir, "00-cover.png")]
    cover(stories, date_label, slides[0])
    for i, m in enumerate(stories, 1):
        img = imagegen.generate(m["card"]["image_prompt"])
        path = os.path.join(out_dir, f"{i:02d}.png")
        card = dict(m["card"], template="standard")
        render_v4.render(card, img, path, focus=tuple(m.get("focus", (0.5, 0.4))), rank=f"#{i} of {len(stories)}",
                         credit=m.get("credit", "AI illustration"),
                         footer_cue="Swipe for the next story ➜" if i < len(stories) else "One more ➜")
        slides.append(path)
    slides.append(os.path.join(out_dir, "99-follow.png"))
    closing(slides[-1])
    meta = {"date": today, "slides": [os.path.relpath(s, ROOT) for s in slides],
            "caption": caption(stories, date_label), "stories": [m["id"] for m in stories]}
    json.dump(meta, open(os.path.join(out_dir, "roundup.json"), "w"), ensure_ascii=False, indent=1)
    print(f"[roundup] built {len(slides)} slides for {today}: " + " | ".join(plain(m['card']['headline']) for m in stories))


def publish():
    import publish as pub, kv
    today = dt.datetime.now(IST).strftime("%Y-%m-%d")
    meta = load(os.path.join(ROOT, "docs", "roundup", today, "roundup.json"), None)
    if not meta:
        print("[roundup] nothing to publish"); return
    key = f"posted:roundup-{today}"
    if kv.get(key):
        print("[roundup] already posted today"); return
    tok, ig = os.environ["IG_TOKEN"], os.environ["IG_USER_ID"]
    kids = []
    for rel in meta["slides"]:
        r = requests.post(f"{GRAPH}/{ig}/media", timeout=60, data={
            "image_url": pub._url(rel), "is_carousel_item": "true", "access_token": tok})
        if r.status_code >= 400: raise RuntimeError(r.text[:300])
        kids.append(r.json()["id"])
    for k in kids: pub._wait(k, tok, tries=15, pause=3)
    r = requests.post(f"{GRAPH}/{ig}/media", timeout=60, data={
        "media_type": "CAROUSEL", "children": ",".join(kids), "caption": meta["caption"], "access_token": tok})
    if r.status_code >= 400: raise RuntimeError(r.text[:300])
    cid = r.json()["id"]
    pub._wait(cid, tok, tries=20, pause=3)
    link = pub._finish(ig, cid, tok)
    kv.put(key, link)
    print(f"[roundup] posted {link}")
    try: telegram.notify(f"🗞 Tonight's Tamil Nadu Top {len(meta['stories'])} carousel is live: {link}\n"
                         f"Share it to your Story and WhatsApp groups in the first 30 min for best reach.")
    except Exception: pass


if __name__ == "__main__":
    {"build": build, "publish": publish}[sys.argv[1]]()
