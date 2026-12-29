"""Trendwala card v4, "hook" layout (1080 x 1350), built for the scroll-stop.

  photo fills the top two thirds, kept bright (no heavy dark fade)
  brand mark + date (left), BREAKING + category tags (right)
  one stat badge on the photo, only when the number is not already in the headline
  headline: huge Anton capitals, the key phrase on a saffron marker block
  one short context line
  footer: "Full story in caption", sources, @trendwala_in, brand bar

Same call as render.render(); score and poster cards still use the v3 layouts.
"""
import os, subprocess, tempfile
import render as v3
from render import W, H, X0, X1, IND, INK, SAFF, MAG, VIO, CREAM, QUIET, CAT, HEAD, tw, wrap, esc, icon, cover

PHOTO_H = 900


def marker_line(line, x, y, size):
    """One headline line; [highlight] parts sit on a saffron block in dark ink."""
    segs, buf, on = [], "", False
    for ch in line:
        if ch == "[":
            if buf: segs.append((buf, False))
            buf, on = "", True
        elif ch == "]":
            segs.append((buf, True)); buf, on = "", False
        else:
            buf += ch
    if buf: segs.append((buf, on))
    rects, texts, cx = [], [], x
    for t, hl in segs:
        w = tw(t, HEAD, size)
        if hl and t.strip():
            lead = tw(t[:len(t) - len(t.lstrip())], HEAD, size)
            core = tw(t.strip(), HEAD, size)
            rects.append(f'<rect x="{cx + lead - 12:.0f}" y="{y - size * 0.99:.0f}" width="{core + 24:.0f}" '
                         f'height="{size * 1.10:.0f}" rx="6" fill="{SAFF}"/>')
        texts.append(f'<tspan fill="{IND if hl else "#FFFFFF"}">{esc(t)}</tspan>')
        cx += w
    return "".join(rects) + f'<text x="{x}" y="{y:.0f}" font-family="Anton" font-size="{size}" xml:space="preserve">{"".join(texts)}</text>'


def context_lines(text, size=33):
    """At most two lines; never stop mid-sentence: drop whole sentences, else end with an ellipsis."""
    lines = wrap(text, "Inter-Medium.otf", size, X1 - X0)
    if len(lines) <= 2: return lines
    first = text.split(". ")[0].rstrip(".") + "."
    if len(wrap(first, "Inter-Medium.otf", size, X1 - X0)) <= 2:
        return wrap(first, "Inter-Medium.otf", size, X1 - X0)
    words = " ".join(lines[:2]).split()
    while words and tw(" ".join(words[len(lines[0].split()):]) + "…", "Inter-Medium.otf", size) > X1 - X0:
        words.pop()
    return wrap(" ".join(words).rstrip(",;:") + "…", "Inter-Medium.otf", size, X1 - X0)[:2]


def fit_headline(text, max_lines=3):
    for size in (132, 120, 110, 100, 92, 84):
        lines = wrap(text.upper(), HEAD, size, X1 - X0 - 24)
        if len(lines) <= max_lines:
            return lines, size
    return lines[:max_lines], size


def render(card, img_bytes, out_png, focus=(0.5, 0.4), breaking=False, credit="AI illustration", part="all",
           rank=None, footer_cue="Full story in caption ↓"):
    if rank is None and card.get("template") in ("score", "poster"):
        return v3.render(card, img_bytes, out_png, focus, breaking, credit, part)

    headline = card["headline"]
    if card.get("template") == "statement" and (card.get("statement") or {}).get("quote"):
        st = card["statement"]
        headline = f'"{st["quote"]}"'
        if not card.get("context") and st.get("who"):
            card = dict(card, context=f'{st["who"]}' + (f', {st["role"]}' if st.get("role") else ""))

    # ---- bottom-up layout ----
    foot = 1262
    ctx = context_lines(card.get("context", ""))
    ctx_top = foot - 64 - 46 * len(ctx)
    lines, size = fit_headline(headline)
    lh = round(size * (1.16 if "[" in headline else 1.0))
    head_base = ctx_top - 34                       # baseline of the last headline line
    head_top = head_base - lh * (len(lines) - 1) - size * 0.84
    head = "".join(marker_line(l, X0, head_base - lh * (len(lines) - 1 - i), size) for i, l in enumerate(lines))
    ctx_svg = "".join(f'<text x="{X0}" y="{ctx_top + 34 + 46 * i}" font-family="Inter" font-weight="500" font-size="33" '
                      f'fill="{CREAM}" fill-opacity="0.9">{esc(l)}</text>' for i, l in enumerate(ctx))

    # stat badge on the photo, only when it adds a number the headline does not show
    sv = (card.get("sticker_value") or "").strip().replace("-", "–")
    badge = ""
    if any(c.isdigit() for c in sv) and sv.replace("–", "-").replace(" ", "").lower() not in headline.replace(" ", "").lower() and len(sv) <= 9:
        label = (card.get("sticker_label") or "")[:22]
        bw = max(tw(sv, HEAD, 78), tw(label, "Inter-ExtraBold.otf", 22)) + 56
        by = min(head_top - 196, 560)
        badge = (f'<rect x="{X1 - bw:.0f}" y="{by:.0f}" width="{bw:.0f}" height="150" rx="22" fill="{SAFF}"/>'
                 f'<text x="{X1 - bw / 2:.0f}" y="{by + 88:.0f}" text-anchor="middle" font-family="Anton" font-size="78" '
                 f'fill="{IND}">{esc(sv)}</text>'
                 f'<text x="{X1 - bw / 2:.0f}" y="{by + 126:.0f}" text-anchor="middle" font-family="Inter" font-weight="800" '
                 f'font-size="22" fill="{IND}" fill-opacity="0.8">{esc(label.upper())}</text>')

    tag_bg, tag_fg = CAT.get(card["category"], (MAG, "#FFFFFF"))
    cat = card["category"]
    cat_w = int(tw(cat, "Inter-ExtraBold.otf", 25) + 40)
    tags = (f'<rect x="{X1 - cat_w}" y="58" width="{cat_w}" height="48" rx="24" fill="{tag_bg}"/>'
            f'<text x="{X1 - cat_w / 2}" y="91" text-anchor="middle" font-family="Inter" font-weight="800" font-size="25" '
            f'fill="{tag_fg}">{esc(cat)}</text>')
    if rank:
        rw = int(tw(rank, "Inter-ExtraBold.otf", 25) + 40)
        rx = X1 - cat_w - 12 - rw
        tags += (f'<rect x="{rx}" y="58" width="{rw}" height="48" rx="24" fill="{SAFF}"/>'
                 f'<text x="{rx + rw / 2}" y="91" text-anchor="middle" font-family="Inter" font-weight="800" '
                 f'font-size="25" fill="{IND}">{esc(rank)}</text>')
    elif breaking:
        bw = 196
        bx = X1 - cat_w - 12 - bw
        tags += (f'<rect x="{bx}" y="58" width="{bw}" height="48" rx="24" fill="#E11D2E"/>'
                 f'<circle cx="{bx + 28}" cy="82" r="8" fill="#FFFFFF"/>'
                 f'<text x="{bx + 46}" y="91" font-family="Inter" font-weight="800" font-size="25" fill="#FFFFFF">BREAKING</text>')

    fade_top = max(360, min(PHOTO_H - 330, head_top - 200))
    data = cover(img_bytes, PHOTO_H, focus[0], min(0.5, focus[1]))
    defs = f'''<defs>
 <linearGradient id="tile" x1="0.05" y1="0" x2="0.95" y2="1"><stop offset="0" stop-color="{SAFF}"/><stop offset="0.6" stop-color="{MAG}"/><stop offset="1" stop-color="{VIO}"/></linearGradient>
 <linearGradient id="bar" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{SAFF}"/><stop offset="0.55" stop-color="{MAG}"/><stop offset="1" stop-color="{VIO}"/></linearGradient>
 <linearGradient id="top" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{INK}" stop-opacity="0.7"/><stop offset="1" stop-color="{INK}" stop-opacity="0"/></linearGradient>
 <linearGradient id="fade" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="{IND}" stop-opacity="0"/><stop offset="0.55" stop-color="{IND}" stop-opacity="0.85"/>
  <stop offset="1" stop-color="{IND}" stop-opacity="1"/></linearGradient>
</defs>'''
    bg = f'''<rect width="{W}" height="{H}" fill="{IND}"/>
<image x="0" y="0" width="{W}" height="{PHOTO_H}" xlink:href="{data}"/>
<rect width="{W}" height="200" fill="url(#top)"/>
<rect y="{fade_top:.0f}" width="{W}" height="{PHOTO_H - fade_top + 2:.0f}" fill="url(#fade)"/>
<rect y="{H - 8}" width="{W}" height="8" fill="url(#bar)"/>'''
    fg = f'''{icon(X0, 56, 0.52)}
<text x="{X0 + 66}" y="94" font-family="Unbounded" font-weight="900" font-size="30" letter-spacing="-1" fill="#FFFFFF">trendwala</text>
<text x="{X0 + 66}" y="124" font-family="Inter" font-weight="600" font-size="20" fill="#FFFFFF" fill-opacity="0.8">{esc(card["date"])}</text>
{tags}
{badge}
{head}
{ctx_svg}
<text x="{X0}" y="{foot - 12}" font-family="Inter" font-weight="500" font-size="20" fill="{QUIET}">{esc("Source: " + card["sources"] + "   ·   Image: " + credit)}</text>
<text x="{X0}" y="{foot + 40}" font-family="Inter" font-weight="800" font-size="24" fill="{SAFF}">{esc(footer_cue)}</text>
<text x="{X1}" y="{foot + 40}" text-anchor="end" font-family="Unbounded" font-weight="800" font-size="23" fill="{CREAM}">@trendwala_in</text>'''
    body = {"all": bg + fg, "bg": bg, "fg": fg}[part]
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
{defs}
{body}
</svg>'''
    with tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False) as f:
        f.write(svg); path = f.name
    subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), path, "-o", out_png], check=True)
    os.unlink(path)
    return out_png
