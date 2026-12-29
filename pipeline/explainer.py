"""Explainer carousels: "EXPLAINED" (a big Tamil Nadu story in 5 simple slides) and
"TN IN NUMBERS" (one story told through its confirmed figures, with a bar chart).

  python pipeline/explainer.py explained   # build + publish
  python pipeline/explainer.py numbers

The story is the biggest Tamil Nadu story of the last 3 days that we have not explained yet.
Every fact and figure must come from at least two outlets, and a second model checks the slides.
"""
import os, sys, json, re, datetime as dt, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trends, writer, imagegen, render_v4, telegram
import roundup as ru
from render import W, H, X0, X1, IND, SAFF, MAG, VIO, CREAM, QUIET, HEAD, tw, wrap, esc, icon

ROOT = ru.ROOT
IST = ru.IST
DONE = os.path.join(ROOT, "state", "explained.json")


NOT_EXPLAINER = re.compile(r"drown|killed|dies|death|murder|arrest|escape|accident|crash|rape|suicide|"
                           r"custody|stabbed|gold|petrol|weather|fog|council|resolution|innuendo|remark|slams|petition", re.I)


def choose(kind):
    """Stories worth explaining: Tamil Nadu issues that keep coming back (we posted about them more
    than once this week), not one-off accidents or crimes."""
    now = dt.datetime.now(IST)
    cutoff = (now - dt.timedelta(days=7)).isoformat()
    done = ru.load(DONE, [])
    hist = [h for h in ru.load(os.path.join(ROOT, "state", "history.json"), []) if h["created"] >= cutoff]
    reach = {p.get("card_id"): p.get("reach", 0) for p in ru.load(os.path.join(ROOT, "state", "dashboard.json"), {}).get("posts", [])}
    best = []
    for h in hist:
        if h.get("category") != "Tamil Nadu" or NOT_EXPLAINER.search(h["title"]): continue
        repeats = sum(1 for o in hist if o is not h and writer_similar(h["title"], o["title"], 2))
        if any(writer_similar(h["title"], d, 2) for d in done): continue
        m = ru.load(os.path.join(ROOT, "docs", "pending", h["id"] + ".json"), None)
        if not m: continue
        nums = len(re.findall(r"\d", json.dumps(m.get("card", {}))))
        score = 100 * repeats + reach.get(h["id"], 0) + (m.get("score") or 0) + (min(nums, 20) * 3 if kind == "numbers" else 0)
        best.append((score, m))
    best.sort(key=lambda x: -x[0])
    cands = [m for _, m in best[:10]]
    if len(cands) <= 1: return cands
    want = ("an ISSUE that affects many people in Tamil Nadu (water, money, prices, jobs, schemes, a big "
            "policy or dispute) and that people want to understand" if kind == "explained" else
            "a story that is mostly about NUMBERS that matter to people (money, budgets, counts, shares)")
    q = ("Pick the stories that would make the best Instagram explainer carousel: " + want +
         ". Not film reviews, sports results, accidents or one politician's remark.\n" +
         "\n".join(f"{i}. {m['title']}" for i, m in enumerate(cands)) +
         '\nReturn JSON: {"picks": [index, ...]} best first, at most 3; [] if none fit.')
    try:
        picks = [i for i in (writer._call_json(q) or {}).get("picks", []) if isinstance(i, int) and 0 <= i < len(cands)]
        print("[explainer] editor picked: " + " | ".join(cands[i]["title"][:50] for i in picks))
        return [cands[i] for i in picks]
    except Exception as e:
        print(f"[explainer] pick failed ({e}); using the score order")
        return cands[:4]


def writer_similar(a, b, need=3):
    stop = {"tamil", "nadu", "chennai", "with", "from", "over", "after", "says", "govt", "government"}
    wa = set(re.findall(r"\w{4,}", a.lower())) - stop
    wb = set(re.findall(r"\w{4,}", b.lower())) - stop
    return len(wa & wb) >= need


PROMPT = """You write an Instagram carousel for Trendwala, a Tamil Nadu news page for young readers.
{task}
Story: {title}
Today: {today}

EVIDENCE (reports from different outlets, newest first; "article" = full text):
{evidence}

RULES
- Simple English a 16-year-old understands. No jargon. Short sentences.
- Every fact and number must be confirmed by at least TWO different outlets in the evidence.
  If you cannot fill the slides with confirmed facts, return {{"skip": "reason"}}.
- Neutral: no political side-taking, no opinions about parties or leaders, no invented quotes.
- title: max 34 characters, the topic in plain words (e.g. "The Mekedatu dam row").
- cover_hook: max 60 characters, why the reader should swipe (e.g. "Why TN and Karnataka are fighting over it").
- slides: {n} slides, each {{"heading": max 32 characters, "body": max 170 characters}}.
{chart_rule}
- caption: line 1 a hook under 90 characters with 1 emoji; then a 2-3 line summary; then ONE easy
  question people answer in a word ("Good move? YES or NO 👇"); then "Sources: ..."; then 8-10 hashtags
  including #trendwala #tamilnadu.
- image_prompt: a realistic press-photo style scene of the place or subject, no faces, no text, no flags.
- sources: 2-4 outlet names.
- facts_checked: [{{"fact": str, "outlets": [str, str]}}] for every fact and figure you used.

Return JSON only:
{{"title": str, "cover_hook": str, "slides": [{{"heading": str, "body": str}}], "chart": {{}},
"caption": str, "image_prompt": str, "sources": str, "facts_checked": [...]}}"""

TASKS = {
    "explained": ("Explain this story in {n} slides: 1 what happened, 2 the background, 3 who is involved "
                  "and what each side wants, 4 what it means for people in Tamil Nadu, 5 what happens next.", 5),
    "numbers": ("Tell this story through its numbers (\"TN in numbers\"): each slide is built around one "
                "confirmed figure: what it is, and what it means for ordinary people.", 4),
}
CHART_RULE = {
    "explained": '- chart: {} (leave empty) unless the story has 3-5 directly comparable confirmed figures.',
    "numbers": ('- chart: REQUIRED if the evidence has 3-5 directly comparable confirmed figures (same unit): '
                '{"title": max 40 chars, "unit": e.g. "₹ crore" or "%", "bars": [{"label": max 18 chars, '
                '"value": number}]}. Otherwise {}.'),
}


def write(kind, m):
    ev = trends.evidence(" ".join(re.findall(r"\w+", m["title"]))[:120])
    if len({e["source"] for e in ev}) < 2:
        print(f"[explainer] not enough outlets for {m['title']}"); return None, ev
    task, n = TASKS[kind]
    out = writer._call_json(PROMPT.format(task=task.format(n=n), title=m["title"], today=dt.datetime.now(IST).strftime("%d %b %Y"),
                                          evidence=json.dumps(ev, ensure_ascii=False)[:24000], n=n,
                                          chart_rule=CHART_RULE[kind]))
    return out, ev


def check(x, ev):
    facts = x.get("facts_checked") or []
    if not facts or any(len({o.strip().lower() for o in f.get("outlets", [])}) < 2 for f in facts):
        return False, ["a fact has fewer than two outlets"]
    card = {"headline": x["title"], "context": " ".join(f"{s['heading']}: {s['body']}" for s in x["slides"]) +
            (" Chart: " + json.dumps(x.get("chart"), ensure_ascii=False) if x.get("chart") else ""),
            "sources": x.get("sources", ""), "date": ""}
    r = writer.verify(card, ev)
    return r["ok"], r.get("problems", [])


def cover_slide(x, kind, img, out):
    label = "EXPLAINED" if kind == "explained" else "TN IN NUMBERS"
    card = {"headline": x["title"], "context": x["cover_hook"], "category": "Tamil Nadu",
            "date": dt.datetime.now(IST).strftime("%d %b %Y").lstrip("0"), "sources": x.get("sources", ""),
            "template": "standard", "sticker_value": ""}
    if " " in x["title"]:
        w = x["title"].split()
        card["headline"] = " ".join(w[:-2] + [f"[{' '.join(w[-2:])}]"]) if len(w) > 2 else f"[{x['title']}]"
    render_v4.render(card, img, out, rank=label, footer_cue="Swipe to understand ➜")


def text_slide(i, total, s, out, kind):
    lines = wrap(s["body"], "Inter-Medium.otf", 50, X1 - X0)[:5]
    head = wrap(s["heading"].upper(), HEAD, 96, X1 - X0)[:2]
    body = "".join(f'<text x="{X0}" y="{870 + 70 * j}" font-family="Inter" font-weight="500" font-size="50" '
                   f'fill="{CREAM}">{esc(l)}</text>' for j, l in enumerate(lines))
    heads = "".join(f'<text x="{X0}" y="{690 + 104 * j - 104 * (len(head) - 1)}" font-family="Anton" font-size="96" '
                    f'fill="#FFFFFF">{esc(l)}</text>' for j, l in enumerate(head))
    tag = "EXPLAINED" if kind == "explained" else "TN IN NUMBERS"
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
{ru.DEFS}
<rect width="{W}" height="{H}" fill="{IND}"/><rect width="{W}" height="{H}" fill="url(#glow)"/>
{icon(X0, 64, 0.52)}
<text x="{X0 + 66}" y="102" font-family="Unbounded" font-weight="900" font-size="30" letter-spacing="-1" fill="#FFFFFF">trendwala</text>
<text x="{X1}" y="100" text-anchor="end" font-family="Inter" font-weight="800" font-size="26" fill="{SAFF}">{tag}</text>
<text x="{X0 - 6}" y="500" font-family="Anton" font-size="190" fill="{SAFF}">{i}</text>
<text x="{X0 + tw(str(i), HEAD, 190) + 14:.0f}" y="500" font-family="Inter" font-weight="700" font-size="34" fill="{QUIET}">/ {total}</text>
{heads}
<rect x="{X0}" y="760" width="120" height="8" rx="4" fill="url(#bar)"/>
{body}
<text x="{X0}" y="{H - 60}" font-family="Inter" font-weight="800" font-size="26" fill="{SAFF}">{"Swipe ➜" if i < total else "One more ➜"}</text>
<text x="{X1}" y="{H - 60}" text-anchor="end" font-family="Unbounded" font-weight="800" font-size="23" fill="{CREAM}">@trendwala_in</text>
<rect y="{H - 8}" width="{W}" height="8" fill="url(#bar)"/>
</svg>'''
    ru.svg_png(svg, out)


def chart_slide(chart, sources, out):
    bars = [b for b in chart.get("bars", []) if isinstance(b.get("value"), (int, float))][:5]
    if len(bars) < 3: return False
    top = max(b["value"] for b in bars) or 1
    rows, y = [], 470
    for b in bars:
        w = max(8, (X1 - X0 - 260) * b["value"] / top)
        val = f'{b["value"]:,.2f}'.rstrip("0").rstrip(".")
        rows.append(f'<text x="{X0}" y="{y - 14}" font-family="Inter" font-weight="700" font-size="32" fill="{CREAM}">{esc(b["label"][:18])}</text>'
                    f'<rect x="{X0}" y="{y}" width="{w:.0f}" height="64" rx="10" fill="{SAFF}"/>'
                    f'<text x="{X0 + w + 18:.0f}" y="{y + 47}" font-family="Anton" font-size="52" fill="#FFFFFF">{esc(val)}</text>')
        y += 150
    title = wrap(chart.get("title", "").upper(), HEAD, 84, X1 - X0)[:2]
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
{ru.DEFS}
<rect width="{W}" height="{H}" fill="{IND}"/><rect width="{W}" height="{H}" fill="url(#glow)"/>
{icon(X0, 64, 0.52)}
<text x="{X0 + 66}" y="102" font-family="Unbounded" font-weight="900" font-size="30" letter-spacing="-1" fill="#FFFFFF">trendwala</text>
<text x="{X1}" y="100" text-anchor="end" font-family="Inter" font-weight="800" font-size="26" fill="{SAFF}">TN IN NUMBERS</text>
{"".join(f'<text x="{X0}" y="{230 + 92 * j}" font-family="Anton" font-size="84" fill="#FFFFFF">{esc(l)}</text>' for j, l in enumerate(title))}
<text x="{X0}" y="{250 + 92 * len(title)}" font-family="Inter" font-weight="600" font-size="28" fill="{QUIET}">In {esc(chart.get("unit", ""))}</text>
{"".join(rows)}
<text x="{X0}" y="{H - 60}" font-family="Inter" font-weight="500" font-size="22" fill="{QUIET}">{esc("Source: " + sources)}</text>
<rect y="{H - 8}" width="{W}" height="8" fill="url(#bar)"/>
</svg>'''
    ru.svg_png(svg, out)
    return True


def build(kind):
    now = dt.datetime.now(IST)
    days = ru.load(os.path.join(ROOT, "state", "explained_days.json"), [])
    if now.strftime("%Y-%m-%d") in days and not os.environ.get("FORCE"):
        print("[explainer] already made one today"); return
    for m in choose(kind):
        x, ev = write(kind, m)
        if isinstance(x, list): x = next((i for i in x if isinstance(i, dict)), None)
        if not x or "skip" in x or not x.get("slides"):
            print(f"[explainer] skipped {m['title']}: {(x or {}).get('skip')}"); continue
        ok, problems = check(x, ev)
        if not ok:
            print(f"[explainer] failed the fact-check for {m['title']}: {problems}"); continue
        out_dir = os.path.join(ROOT, "docs", "explainers", now.strftime("%Y%m%d-%H%M") + "-" + kind)
        os.makedirs(out_dir, exist_ok=True)
        slides = [os.path.join(out_dir, "00-cover.png")]
        cover_slide(x, kind, imagegen.generate(x["image_prompt"]), slides[0])
        total = len(x["slides"])
        for i, s in enumerate(x["slides"], 1):
            p = os.path.join(out_dir, f"{i:02d}.png"); text_slide(i, total, s, p, kind); slides.append(p)
            if i == 1 and x.get("chart"):
                c = os.path.join(out_dir, "01b-chart.png")
                if chart_slide(x["chart"], x.get("sources", ""), c): slides.append(c)
        slides.append(os.path.join(out_dir, "99-follow.png"))
        ru.closing(slides[-1], "NOW YOU KNOW.", "WHAT DO YOU THINK?", "Tell us in the comments")
        meta = {"kind": kind, "title": x["title"], "story": m["title"], "slides": [os.path.relpath(s, ROOT) for s in slides],
                "caption": x["caption"], "facts_checked": x.get("facts_checked"), "dir": os.path.relpath(out_dir, ROOT)}
        json.dump(meta, open(os.path.join(out_dir, "carousel.json"), "w"), ensure_ascii=False, indent=1)
        days.append(now.strftime("%Y-%m-%d"))
        json.dump(days[-30:], open(os.path.join(ROOT, "state", "explained_days.json"), "w"))
        done = ru.load(DONE, []); done.append(m["title"]); json.dump(done[-60:], open(DONE, "w"), ensure_ascii=False, indent=1)
        print(f"[explainer] built {kind}: {x['title']} ({len(slides)} slides) -> {out_dir}")
        open(os.path.join(ROOT, "state", "explainer_ready.txt"), "w").write(os.path.relpath(out_dir, ROOT))
        return
    print("[explainer] no suitable story")


def publish():
    import publish as pub, kv, requests
    ready = os.path.join(ROOT, "state", "explainer_ready.txt")
    if not os.path.exists(ready): print("[explainer] nothing to publish"); return
    d = open(ready).read().strip()
    meta = ru.load(os.path.join(ROOT, d, "carousel.json"), None)
    if not meta or kv.get("posted:" + d): print("[explainer] nothing new"); return
    tok, ig = os.environ["IG_TOKEN"], os.environ["IG_USER_ID"]
    kids = []
    for rel in meta["slides"][:10]:
        r = requests.post(f"{ru.GRAPH}/{ig}/media", timeout=60, data={"image_url": pub._url(rel), "is_carousel_item": "true", "access_token": tok})
        if r.status_code >= 400: raise RuntimeError(r.text[:300])
        kids.append(r.json()["id"])
    for k in kids: pub._wait(k, tok, tries=15, pause=3)
    r = requests.post(f"{ru.GRAPH}/{ig}/media", timeout=60, data={"media_type": "CAROUSEL", "children": ",".join(kids),
                                                                 "caption": meta["caption"], "access_token": tok})
    if r.status_code >= 400: raise RuntimeError(r.text[:300])
    cid = r.json()["id"]; pub._wait(cid, tok, tries=20, pause=3)
    link = pub._finish(ig, cid, tok)
    kv.put("posted:" + d, link)
    print(f"[explainer] posted {link}")
    try: telegram.notify(f"📚 New {meta['kind'].upper()} carousel is live: {meta['title']}\n{link}")
    except Exception: pass


if __name__ == "__main__":
    if sys.argv[1] == "publish": publish()
    else: build(sys.argv[1])
