"""Render a Trendwala news card (1080 x 1350 PNG), editorial layout v3.

Layout, top to bottom:
  full-bleed image that fades into deep indigo
  brand mark + date (left) · BREAKING tag + category tag (right)
  headline: Anton, uppercase, tight leading, key phrase in saffron
  one or two lines of context
  stat strip: big number + what it means (only when the story has a number)
  Trendwala take: brand icon + one sharp line
  footer: sources · image credit · @trendwala_in, then a thin brand bar

Card data (dict):
  category, date, sticker_label, sticker_value, headline ([brackets] = highlight),
  context, take, sources
"""
import base64, html, io, os, subprocess, tempfile
from PIL import Image, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "..", "fonts")

IND, INK, SAFF, MAG, VIO, CREAM, QUIET = "#140F35", "#0B0820", "#FFA41B", "#FF2E7E", "#7B3BFF", "#FFF6E8", "#C9C3F0"
W, H = 1080, 1350
X0, X1 = 64, 1016
CAT = {   # tag colour, text colour on tag
    "Tamil Nadu": ("#FF4F3A", "#FFFFFF"), "Politics": ("#E8E8F2", IND),
    "Sports": (SAFF, IND), "Cricket": (SAFF, IND),
    "Cinema": (MAG, "#FFFFFF"), "Entertainment": (MAG, "#FFFFFF"),
    "Tech": ("#2F80FF", "#FFFFFF"), "Business": (VIO, "#FFFFFF"),
    "Events": ("#18B7A0", "#FFFFFF"), "Viral": ("#FFE14D", IND), "Trends": ("#FFE14D", IND),
    "India": ("#FF8A1B", IND), "World": ("#18B7A0", "#FFFFFF"),
}
HEAD = "Anton-Regular.ttf"

_fc = {}
def font(name, size):
    if (name, size) not in _fc:
        _fc[(name, size)] = ImageFont.truetype(os.path.join(FONTS, name), size)
    return _fc[(name, size)]

def tw(s, name, size, spacing=0):
    return font(name, size).getlength(s) + spacing * max(0, len(s) - 1)

def plain(s): return s.replace("[", "").replace("]", "")

def wrap(text, name, size, width, spacing=0):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if tw(plain(t), name, size, spacing) <= width or not cur:
            cur = t
        else:
            lines.append(cur); cur = w
    if cur: lines.append(cur)
    out, open_ = [], False             # keep [highlight] valid across line breaks
    for l in lines:
        if open_: l = "[" + l
        open_ = l.count("[") > l.count("]")
        if open_: l += "]"
        out.append(l)
    return out

def esc(s): return html.escape(s, quote=False)

def rich(line, base=CREAM, hl=SAFF):
    out, buf, on = [], "", False
    for ch in line:
        if ch == "[":
            if buf: out.append((buf, on))
            buf, on = "", True
        elif ch == "]":
            out.append((buf, True)); buf, on = "", False
        else:
            buf += ch
    if buf: out.append((buf, on))
    return "".join(f'<tspan fill="{hl if h else base}">{esc(t)}</tspan>' for t, h in out)

def trim_bars(im, thresh=18):
    """Remove near-black letterbox bars that image models sometimes add."""
    g = im.convert("L"); w, h = g.size
    row = lambda y: max(g.crop((0, y, w, y + 1)).getdata()) < thresh
    col = lambda x: max(g.crop((x, 0, x + 1, h)).getdata()) < thresh
    t = 0
    while t < h // 4 and row(t): t += 1
    b = h
    while b > h * 3 // 4 and row(b - 1): b -= 1
    l = 0
    while l < w // 4 and col(l): l += 1
    r = w
    while r > w * 3 // 4 and col(r - 1): r -= 1
    return im.crop((l, t, r, b)) if (t or l or b < h or r < w) else im

def cover(img_bytes, box_h, fx=0.5, fy=0.4):
    im = trim_bars(Image.open(io.BytesIO(img_bytes)).convert("RGB"))
    sw, sh = im.size
    s = max(W / sw, box_h / sh)
    im = im.resize((round(sw * s), round(sh * s)), Image.LANCZOS)
    nw, nh = im.size
    l = max(0, min(nw - W, int(nw * fx - W / 2)))
    t = max(0, min(nh - box_h, int(nh * fy - box_h / 2)))
    im = im.crop((l, t, l + W, t + box_h))
    b = io.BytesIO(); im.save(b, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()

def icon(x, y, s):
    return f'''<g transform="translate({x},{y}) scale({s})">
<rect width="100" height="100" rx="27" fill="url(#tile)"/>
<polyline points="15,29 34,77 50,47 66,77 92,16" fill="none" stroke="#FFF" stroke-width="14" stroke-linejoin="miter" stroke-miterlimit="10"/>
<polygon points="102,4 78,13 98,32" fill="#FFF"/>
</g>'''

TEAM = {  # team colours for the scoreboard (fallback: brand colours)
    "india": "#1C4FD0", "sri lanka": "#0B2A6F", "australia": "#F6C700", "england": "#C8102E", "pakistan": "#0B6E3A",
    "south africa": "#007A4D", "new zealand": "#111111", "bangladesh": "#006A4E", "west indies": "#7B1E3A",
    "afghanistan": "#1554A3", "csk": "#FDB913", "chennai super kings": "#FDB913", "mi": "#004BA0",
    "mumbai indians": "#004BA0", "rcb": "#D11D27", "kkr": "#3A225D", "srh": "#F26522", "dc": "#17449B",
    "pbks": "#DD1F2D", "rr": "#EA1A85", "gt": "#1B2133", "lsg": "#0057E2", "chennaiyin": "#1F4FA0",
}


def team_colour(name, i):
    return TEAM.get((name or "").strip().lower(), [SAFF, MAG][i % 2])


def take_block(card, bottom):
    take = wrap(card["take"], "Inter-SemiBold.otf", 30, X1 - X0 - 70)[:2]
    h = 54 + 42 * len(take)
    top = bottom - h
    svg = (f'{icon(X0, top + 4, 0.44)}'
           f'<text x="{X0 + 62}" y="{top + 36}" font-family="Inter" font-weight="800" font-size="25" fill="{SAFF}">Trendwala take</text>'
           + "".join(f'<text x="{X0 + 62}" y="{top + 82 + 42 * i}" font-family="Inter" font-weight="600" font-size="30" '
                     f'fill="{CREAM}">{esc(l)}</text>' for i, l in enumerate(take)))
    return svg, top


def headline_block(text, bottom, sizes=(118, 106, 96, 86, 78, 70), max_lines=4, max_h=400):
    for size in sizes:
        head = wrap(text.upper(), HEAD, size, X1 - X0)
        if len(head) <= max_lines and size * 0.98 * len(head) <= max_h: break
    lh = round(size * 0.98)
    svg = "".join(f'<text x="{X0}" y="{bottom - lh * (len(head) - 1 - i):.0f}" font-family="Anton" font-size="{size}" '
                  f'letter-spacing="0.5">{rich(l)}</text>' for i, l in enumerate(head))
    return svg, bottom - lh * (len(head) - 1) - size * 0.82


def ctx_lines(text):
    return wrap(text, "Inter-Medium.otf", 31, X1 - X0)[:2]


def ctx_block(text, top):
    svg = "".join(f'<text x="{X0}" y="{top + 32 + 42 * i}" font-family="Inter" font-weight="500" font-size="31" '
                  f'fill="{CREAM}" fill-opacity="0.88">{esc(l)}</text>' for i, l in enumerate(ctx_lines(text)))
    return svg


# ---------- middle sections: each returns (svg, top_y_of_text_area) ----------

def mid_standard(card, bottom):
    sv = (card.get("sticker_value") or "").strip().replace("-", "–")
    parts, y = [], bottom
    if any(ch.isdigit() for ch in sv):
        sh = 112
        y -= sh
        nw = tw(sv, HEAD, 96) + 8
        parts.append(
            f'<rect x="{X0}" y="{y}" width="{X1 - X0}" height="{sh}" rx="20" fill="#FFFFFF" fill-opacity="0.06"/>'
            f'<rect x="{X0}" y="{y}" width="8" height="{sh}" rx="4" fill="{SAFF}"/>'
            f'<text x="{X0 + 34}" y="{y + 92}" font-family="Anton" font-size="96" fill="{SAFF}">{esc(sv)}</text>'
            f'<text x="{X0 + 34 + nw + 22}" y="{y + 66}" font-family="Inter" font-weight="700" font-size="30" '
            f'fill="{CREAM}">{esc(card.get("sticker_label", ""))}</text>')
        y -= 26
    y -= 42 * len(ctx_lines(card["context"]))
    parts.append(ctx_block(card["context"], y))
    h, top = headline_block(card["headline"], y - 34)
    parts.append(h)
    return "\n".join(parts), top


def mid_score(card, bottom):
    """Sports scoreboard: two teams, scores, result, top performers."""
    sc = card.get("score") or {}
    a, b = sc.get("team_a", ""), sc.get("team_b", "")
    if not (a and b): raise ValueError("no teams")
    sa, sb = sc.get("score_a", ""), sc.get("score_b", "")
    stars = list(sc.get("stars") or [])[:3]
    parts, y = [], bottom
    if stars:
        y -= 56
        x = X0
        for st in stars:
            w = tw(st, "Inter-Bold.otf", 27) + 44
            if x + w > X1: break
            parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="56" rx="28" fill="#FFFFFF" fill-opacity="0.1"/>'
                         f'<text x="{x + 22}" y="{y + 38}" font-family="Inter" font-weight="700" font-size="27" '
                         f'fill="{CREAM}">{esc(st)}</text>')
            x += w + 14
        y -= 24
    res = sc.get("result", "")
    if res:
        y -= 40
        parts.append(f'<text x="{X0}" y="{y + 32}" font-family="Inter" font-weight="800" font-size="32" fill="{SAFF}">{esc(res)}</text>')
        y -= 22
    ph = 230
    y -= ph
    mid = (X0 + X1) / 2
    parts.append(f'<rect x="{X0}" y="{y}" width="{X1 - X0}" height="{ph}" rx="26" fill="#0B0820" fill-opacity="0.72"/>')
    for i, (team, score) in enumerate(((a, sa), (b, sb))):
        x = X0 + 44 if i == 0 else X1 - 44
        anchor = "start" if i == 0 else "end"
        bar_x = X0 if i == 0 else X1 - 10
        parts.append(f'<rect x="{bar_x}" y="{y}" width="10" height="{ph}" rx="5" fill="{team_colour(team, i)}"/>')
        tsize = 40 if tw(team.upper(), HEAD, 40) < 360 else 30
        parts.append(f'<text x="{x}" y="{y + 66}" font-family="Anton" font-size="{tsize}" letter-spacing="1" '
                     f'text-anchor="{anchor}" fill="{CREAM}">{esc(team.upper())}</text>')
        ssize = 92 if tw(score, HEAD, 92) < 370 else 64
        parts.append(f'<text x="{x}" y="{y + 180}" font-family="Anton" font-size="{ssize}" text-anchor="{anchor}" '
                     f'fill="#FFFFFF">{esc(score)}</text>')
    parts.append(f'<circle cx="{mid}" cy="{y + ph / 2}" r="34" fill="{SAFF}"/>'
                 f'<text x="{mid}" y="{y + ph / 2 + 12}" text-anchor="middle" font-family="Anton" font-size="34" fill="{IND}">VS</text>')
    h, top = headline_block(card["headline"], y - 30, sizes=(96, 86, 78, 70, 62), max_lines=3, max_h=290)
    parts.append(h)
    return "\n".join(parts), top


def mid_poster(card, bottom):
    """Cinema: big figure (box office, rating, release date), film title, context."""
    po = card.get("poster") or {}
    fig, label, title = po.get("figure", ""), po.get("label", ""), po.get("title", "")
    if not fig: raise ValueError("no figure")
    parts, y = [], bottom
    y -= 42 * len(ctx_lines(card["context"]))
    parts.append(ctx_block(card["context"], y))
    y -= 30
    fsize = 150 if tw(fig, HEAD, 150) < X1 - X0 else 110
    parts.append(f'<text x="{X0}" y="{y}" font-family="Anton" font-size="{fsize}" fill="{SAFF}">{esc(fig)}</text>')
    parts.append(f'<text x="{X0 + 4}" y="{y - fsize * 0.86 - 14:.0f}" font-family="Inter" font-weight="800" font-size="28" '
                 f'letter-spacing="3" fill="{MAG}">{esc(label.upper())}</text>')
    y -= fsize * 0.86 + 66
    h, top = headline_block(card["headline"], y, sizes=(96, 86, 78, 70, 62), max_lines=3, max_h=300)
    parts.append(h)
    if title:
        parts.append(f'<text x="{X0}" y="{top - 22:.0f}" font-family="Inter" font-weight="800" font-size="30" '
                     f'letter-spacing="2" fill="{CREAM}" fill-opacity="0.85">{esc(title.upper())}</text>')
        top -= 56
    return "\n".join(parts), top


def mid_statement(card, bottom):
    """Politics: one big key point (a summary, never a made-up quote), who it is about, context."""
    st = card.get("statement") or {}
    who, point = st.get("who", ""), st.get("point", "")
    if not point: raise ValueError("no point")
    parts, y = [], bottom
    y -= 42 * len(ctx_lines(card["context"]))
    parts.append(ctx_block(card["context"], y))
    y -= 40
    ps = 54
    lines = wrap(point, "Inter-ExtraBold.otf", ps, X1 - X0 - 40)
    if len(lines) > 3:
        ps = 46
        lines = wrap(point, "Inter-ExtraBold.otf", ps, X1 - X0 - 40)[:4]
    lh = ps * 1.22
    blk = lh * len(lines) + 24
    y -= blk
    parts.append(f'<rect x="{X0}" y="{y:.0f}" width="8" height="{blk:.0f}" rx="4" fill="{SAFF}"/>')
    for i, l in enumerate(lines):
        parts.append(f'<text x="{X0 + 34}" y="{y + ps + i * lh:.0f}" font-family="Inter" font-weight="800" '
                     f'font-size="{ps}">{rich(l, base="#FFFFFF")}</text>')
    if who:
        y -= 26
        parts.append(f'<text x="{X0}" y="{y:.0f}" font-family="Inter" font-weight="800" font-size="28" letter-spacing="2" '
                     f'fill="{SAFF}">{esc(who.upper())}</text>')
        y -= 44
    h, top = headline_block(card["headline"], y - 6, sizes=(86, 78, 70, 62), max_lines=2, max_h=170)
    parts.append(h)
    return "\n".join(parts), top


MIDDLES = {"standard": mid_standard, "score": mid_score, "poster": mid_poster, "statement": mid_statement}


def render(card, img_bytes, out_png, focus=(0.5, 0.4), breaking=False, credit="AI illustration", part="all"):
    """part: "all" = finished card, "bg" = photo + fades only, "fg" = text layer on transparent background.
    card["template"] picks the middle section: standard | score | poster | statement."""
    tag_bg, tag_fg = CAT.get(card["category"], (MAG, "#FFFFFF"))
    y = 1238                                    # footer divider
    take, take_top = take_block(card, y - 30)
    try:
        mid, top = MIDDLES.get(card.get("template", "standard"), mid_standard)(card, take_top - 30)
        if top < 300: raise ValueError("too tall")
    except (ValueError, KeyError, TypeError) as e:
        print(f"[render] template fallback to standard: {e}")
        mid, top = mid_standard(card, take_top - 30)
    if top < 300:
        raise ValueError(f"card text too long (starts at {top:.0f}px)")
    fade_from = max(140, top - 330)
    data = cover(img_bytes, H, focus[0], min(0.5, focus[1]))

    cat = card["category"]
    cat_w = int(tw(cat, "Inter-ExtraBold.otf", 25) + 40)
    tags = (f'<rect x="{X1 - cat_w}" y="58" width="{cat_w}" height="48" rx="10" fill="{tag_bg}"/>'
            f'<text x="{X1 - cat_w / 2}" y="91" text-anchor="middle" font-family="Inter" font-weight="800" font-size="25" '
            f'fill="{tag_fg}">{esc(cat)}</text>')
    if breaking:
        bw = 196
        bx = X1 - cat_w - 12 - bw
        tags += (f'<rect x="{bx}" y="58" width="{bw}" height="48" rx="10" fill="#E11D2E"/>'
                 f'<circle cx="{bx + 26}" cy="82" r="8" fill="#FFFFFF"/>'
                 f'<text x="{bx + 44}" y="91" font-family="Inter" font-weight="800" font-size="25" fill="#FFFFFF">BREAKING</text>')

    defs = f'''<defs>
 <linearGradient id="tile" x1="0.05" y1="0" x2="0.95" y2="1"><stop offset="0" stop-color="{SAFF}"/><stop offset="0.6" stop-color="{MAG}"/><stop offset="1" stop-color="{VIO}"/></linearGradient>
 <linearGradient id="bar" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{SAFF}"/><stop offset="0.55" stop-color="{MAG}"/><stop offset="1" stop-color="{VIO}"/></linearGradient>
 <linearGradient id="top" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{INK}" stop-opacity="0.8"/><stop offset="1" stop-color="{INK}" stop-opacity="0"/></linearGradient>
 <linearGradient id="fade" x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stop-color="{IND}" stop-opacity="0"/><stop offset="0.35" stop-color="{IND}" stop-opacity="0.75"/>
  <stop offset="0.6" stop-color="{IND}" stop-opacity="0.96"/><stop offset="1" stop-color="{IND}" stop-opacity="1"/></linearGradient>
</defs>'''
    bg = f'''<rect width="{W}" height="{H}" fill="{IND}"/>
<image x="0" y="0" width="{W}" height="{H}" xlink:href="{data}"/>
<rect width="{W}" height="230" fill="url(#top)"/>
<rect y="{fade_from:.0f}" width="{W}" height="{H - fade_from:.0f}" fill="url(#fade)"/>
<rect y="{H - 8}" width="{W}" height="8" fill="url(#bar)"/>'''
    fg = f'''{icon(X0, 56, 0.52)}
<text x="{X0 + 66}" y="94" font-family="Unbounded" font-weight="900" font-size="30" letter-spacing="-1" fill="#FFFFFF">trendwala</text>
<text x="{X0 + 66}" y="124" font-family="Inter" font-weight="600" font-size="20" fill="#FFFFFF" fill-opacity="0.75">{esc(card["date"])}</text>
{tags}
{mid}
{take}
<line x1="{X0}" y1="{y}" x2="{X1}" y2="{y}" stroke="#FFFFFF" stroke-opacity="0.12" stroke-width="2"/>
<text x="{X0}" y="{y + 44}" font-family="Inter" font-weight="500" font-size="21" fill="{QUIET}">{esc("Source: " + card["sources"])}</text>
<text x="{X0}" y="{y + 74}" font-family="Inter" font-weight="500" font-size="18" fill="{QUIET}" fill-opacity="0.6">{esc("Image: " + credit)}</text>
<text x="{X1}" y="{y + 58}" text-anchor="end" font-family="Unbounded" font-weight="800" font-size="23" fill="{CREAM}">@trendwala_in</text>'''
    body = {"all": bg + fg, "bg": bg, "fg": fg}[part]
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" xml:space="preserve" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
{defs}
{body}
</svg>'''
    with tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False) as f:
        f.write(svg); path = f.name
    subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), path, "-o", out_png], check=True)
    os.unlink(path)
    return out_png
