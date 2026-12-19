"""Render a Trendwala news card (1080 x 1350 PNG) from card data and an image.

Card data (dict):
  category      "Cricket" | "Business" | "Trends" | "India" | "World" | "Tech" | "Entertainment" | "Sports"
  date          "16 Dec 2026"
  sticker_label short label above the number, e.g. "Record IPL bid"
  sticker_value very short, e.g. "₹28 Cr"
  headline      one string; wrap [square brackets] around the phrase to highlight
  context       one or two plain sentences
  take          the Trendwala take, one or two short sentences
  sources       "Outlook India, Gulf News, NewsBytes"
"""
import base64, html, io, os, subprocess, tempfile
from PIL import Image, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "..", "fonts")

IND, SAFF, MAG, VIO, CREAM, QUIET = "#140F35", "#FFA41B", "#FF2E7E", "#7B3BFF", "#FFF6E8", "#C2BCEF"
W, H = 1080, 1350
X0, X1 = 64, 1016  # left / right margins
CAT = {
    "Cricket": (SAFF, "#FF6A2B"), "Sports": (SAFF, "#FF6A2B"),
    "Business": (VIO, "#B05CFF"), "Tech": ("#2F80FF", "#7B3BFF"),
    "Trends": (MAG, "#FF7AB0"), "Entertainment": (MAG, "#FF7AB0"),
    "India": ("#FF8A1B", "#FFB84D"), "World": ("#18B7A0", "#2F80FF"),
}

_fcache = {}
def font(name, size):
    key = (name, size)
    if key not in _fcache:
        _fcache[key] = ImageFont.truetype(os.path.join(FONTS, name), size)
    return _fcache[key]

def text_w(s, fname, size, spacing=0):
    return font(fname, size).getlength(s) + spacing * max(0, len(s) - 1)

def wrap(text, fname, size, width, spacing=0):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if text_w(t.replace("[", "").replace("]", ""), fname, size, spacing) <= width or not cur:
            cur = t
        else:
            lines.append(cur); cur = w
    if cur: lines.append(cur)
    return balance_brackets(lines)

def balance_brackets(lines):
    """Keep [highlight] markers valid when a highlight spans a line break."""
    out, open_ = [], False
    for l in lines:
        if open_: l = "[" + l
        opens, closes = l.count("["), l.count("]")
        open_ = opens > closes
        if open_: l = l + "]"
        out.append(l)
    return out

def esc(s): return html.escape(s, quote=False)

def rich(line, base=CREAM):
    out, buf, hl = [], "", False
    for ch in line:
        if ch == "[":
            if buf: out.append((buf, hl))
            buf, hl = "", True
        elif ch == "]":
            out.append((buf, True)); buf, hl = "", False
        else:
            buf += ch
    if buf: out.append((buf, hl))
    return "".join(f'<tspan fill="{"url(#hl)" if h else base}">{esc(t)}</tspan>' for t, h in out)

def cover(img_bytes, img_h, fx=0.5, fy=0.45):
    im = trim_bars(Image.open(io.BytesIO(img_bytes)).convert("RGB"))
    sw, sh = im.size
    s = max(W / sw, img_h / sh)
    im = im.resize((round(sw * s), round(sh * s)), Image.LANCZOS)
    nw, nh = im.size
    l = max(0, min(nw - W, int(nw * fx - W / 2)))
    t = max(0, min(nh - img_h, int(nh * fy - img_h / 2)))
    im = im.crop((l, t, l + W, t + img_h))
    b = io.BytesIO(); im.save(b, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()

def trim_bars(im, thresh=18):
    """Remove near-black letterbox bars that image models sometimes add."""
    g = im.convert("L")
    w, h = g.size
    def dark_row(y): return max(g.crop((0, y, w, y + 1)).getdata()) < thresh
    def dark_col(x): return max(g.crop((x, 0, x + 1, h)).getdata()) < thresh
    t = 0
    while t < h // 4 and dark_row(t): t += 1
    b = h
    while b > h * 3 // 4 and dark_row(b - 1): b -= 1
    l = 0
    while l < w // 4 and dark_col(l): l += 1
    r = w
    while r > w * 3 // 4 and dark_col(r - 1): r -= 1
    return im.crop((l, t, r, b)) if (t or l or b < h or r < w) else im

def icon(x, y, s):
    return f'''<g transform="translate({x},{y}) scale({s})">
<rect width="100" height="100" rx="27" fill="url(#tile)"/>
<polyline points="15,29 34,77 50,47 66,77 92,16" fill="none" stroke="#FFF" stroke-width="14" stroke-linejoin="miter" stroke-miterlimit="10"/>
<polygon points="102,4 78,13 98,32" fill="#FFF"/>
</g>'''

def layout(card):
    """Pick headline size and image height so everything fits. Returns a plan dict."""
    width = X1 - X0
    for hl_size in (62, 56, 50, 46):
        head = wrap(card["headline"], "unbounded-latin-900-normal.ttf", hl_size, width, -2)
        if len(head) <= 3: break
    ctx = wrap(card["context"], "Inter-Medium.otf", 32, width)[:3]
    take = wrap(card["take"], "Inter-SemiBold.otf", 32, 860)[:3]
    ctx_h = 44 * len(ctx)
    bubble_h = 92 + 44 * len(take)
    # bottom section height below the image: gap + context + gap + bubble + tail + footer space
    below = 78 + ctx_h + 22 + bubble_h + 30
    img_h = min(860, 1240 - below)
    if img_h < 640:
        raise ValueError(f"card text too long (image would be {img_h}px)")
    return dict(hl_size=hl_size, head=head, ctx=ctx, take=take, img_h=img_h, bubble_h=bubble_h)

def render(card, img_bytes, out_png, focus=(0.5, 0.45)):
    p = layout(card)
    img_h, hl_size = p["img_h"], p["hl_size"]
    c1, c2 = CAT.get(card["category"], (MAG, "#FF7AB0"))
    data = cover(img_bytes, img_h, *focus)

    hl_lh = int(hl_size * 1.2)
    hy = img_h - 40 - hl_lh * (len(p["head"]) - 1)
    head = "".join(
        f'<text x="{X0}" y="{hy + i*hl_lh}" font-family="Unbounded" font-weight="900" font-size="{hl_size}" letter-spacing="-2">{rich(l)}</text>'
        for i, l in enumerate(p["head"]))
    head_top = hy - hl_size

    cy = img_h + 78
    ctx = "".join(f'<text x="{X0}" y="{cy + i*44}" font-family="Inter" font-weight="500" font-size="32" fill="{QUIET}">{esc(l)}</text>'
                  for i, l in enumerate(p["ctx"]))
    by = cy + 44 * len(p["ctx"]) + 22
    bh = p["bubble_h"]
    bubble = f'''<path d="M64 {by+24} q0 -24 24 -24 h864 q24 0 24 24 v{bh-48} q0 24 -24 24 h-800 l-42 30 l6 -30 h-28 q-24 0 -24 -24 z" fill="#FFFFFF" fill-opacity="0.07" stroke="url(#hg)" stroke-width="2.5"/>
{icon(92, by+24, 0.42)}
<text x="150" y="{by+56}" font-family="Unbounded" font-weight="800" font-size="25" fill="url(#hg)">Trendwala take</text>
''' + "".join(f'<text x="92" y="{by+108+i*44}" font-family="Inter" font-weight="600" font-size="32" fill="{CREAM}">{esc(l)}</text>'
              for i, l in enumerate(p["take"]))

    # sticker: sits above the headline, right aligned
    sv = (card.get("sticker_value") or "").strip().replace("-", "–")  # display font's hyphen is tiny
    show_sticker = any(ch.isdigit() for ch in sv)
    sv_w = int(max(300, text_w(sv, "unbounded-latin-900-normal.ttf", 72, -3) + 60,
                   text_w(card["sticker_label"], "Inter-Bold.otf", 24) + 60))
    st_y = max(190, head_top - 190)
    sticker = f'''<g transform="translate({X1-sv_w},{st_y}) rotate(-4 {sv_w/2} 70)">
<rect x="6" y="10" width="{sv_w}" height="150" rx="28" fill="#000" fill-opacity="0.35"/>
<rect width="{sv_w}" height="150" rx="28" fill="url(#st)"/>
<text x="28" y="44" font-family="Inter" font-weight="700" font-size="24" fill="{IND}" fill-opacity="0.8">{esc(card["sticker_label"])}</text>
<text x="26" y="122" font-family="Unbounded" font-weight="900" font-size="72" letter-spacing="-3" fill="{IND}">{esc(sv)}</text>
</g>'''

    cat = card["category"]
    chip_w = int(text_w(cat, "Inter-ExtraBold.otf", 26) + 44)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" xml:space="preserve" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
 <linearGradient id="hg" gradientUnits="userSpaceOnUse" x1="{X0}" y1="0" x2="{X1}" y2="0"><stop offset="0" stop-color="{SAFF}"/><stop offset="1" stop-color="{MAG}"/></linearGradient>
 <linearGradient id="hl" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFB23F"/><stop offset="1" stop-color="#FF5A3C"/></linearGradient>
 <linearGradient id="st" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient>
 <linearGradient id="tile" x1="0.05" y1="0" x2="0.95" y2="1"><stop offset="0" stop-color="{SAFF}"/><stop offset="0.6" stop-color="{MAG}"/><stop offset="1" stop-color="{VIO}"/></linearGradient>
 <linearGradient id="topfade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0B0820" stop-opacity="0.85"/><stop offset="1" stop-color="#0B0820" stop-opacity="0"/></linearGradient>
 <linearGradient id="botfade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{IND}" stop-opacity="0"/><stop offset="0.55" stop-color="{IND}" stop-opacity="0.82"/><stop offset="1" stop-color="{IND}" stop-opacity="1"/></linearGradient>
</defs>
<rect width="{W}" height="{H}" fill="{IND}"/>
<image x="0" y="0" width="{W}" height="{img_h}" xlink:href="{data}"/>
<rect width="{W}" height="260" fill="url(#topfade)"/>
<rect y="{img_h-430}" width="{W}" height="432" fill="url(#botfade)"/>
{icon(X0, 56, 0.58)}
<text x="134" y="99" font-family="Unbounded" font-weight="900" font-size="32" letter-spacing="-1" fill="#FFFFFF">trendwala</text>
<rect x="{X1-chip_w}" y="60" width="{chip_w}" height="50" rx="25" fill="{c1}"/>
<text x="{X1-chip_w/2}" y="95" text-anchor="middle" font-family="Inter" font-weight="800" font-size="26" fill="{IND}">{esc(cat)}</text>
<rect x="{X1-150}" y="122" width="150" height="36" rx="18" fill="#0B0820" fill-opacity="0.6"/>
<text x="{X1-75}" y="147" text-anchor="middle" font-family="Inter" font-weight="600" font-size="22" fill="#FFFFFF" fill-opacity="0.85">{esc(card["date"])}</text>
{sticker if show_sticker else ""}
{head}
<rect x="{X0}" y="{img_h+12}" width="96" height="6" rx="3" fill="url(#hg)"/>
{ctx}
{bubble}
<line x1="{X0}" y1="1248" x2="{X1}" y2="1248" stroke="#FFFFFF" stroke-opacity="0.1" stroke-width="2"/>
<text x="{X0}" y="1296" font-family="Inter" font-weight="500" font-size="22" fill="{QUIET}" fill-opacity="0.85">{esc("Source: " + card["sources"])}</text>
<text x="{X0}" y="1326" font-family="Inter" font-weight="500" font-size="19" fill="{QUIET}" fill-opacity="0.55">Image: AI illustration</text>
<text x="{X1}" y="1308" text-anchor="end" font-family="Unbounded" font-weight="800" font-size="24" fill="{CREAM}">@trendwala_in</text>
</svg>'''
    with tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False) as f:
        f.write(svg); svg_path = f.name
    subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), svg_path, "-o", out_png], check=True)
    os.unlink(svg_path)
    return out_png
