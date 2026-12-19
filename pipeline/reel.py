"""Turn a rendered card into a 9-second 9:16 Reel with motion and music.

  frame 1080x1920:
    blurred, darkened photo fills the frame
    the card (1080x1350) sits in the middle: photo slowly zooms in (Ken Burns),
    text layer fades and slides up into place at 0.3-0.9 s
    top band: BREAKING / story tag, bottom band: follow call-to-action
  audio: one of Trendwala's own tracks (assets/music), picked by mood, faded out at the end
"""
import html, os, subprocess, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MUSIC = os.path.join(HERE, "..", "assets", "music")
W, H, CARD_H, TOP = 1080, 1920, 1350, 285
DUR = float(os.environ.get("REEL_SECONDS", "9"))

MOOD_BY_CAT = {"Sports": "energetic", "Cricket": "energetic", "Cinema": "upbeat", "Entertainment": "upbeat",
               "Viral": "upbeat", "Tech": "upbeat", "Events": "upbeat", "Trends": "upbeat"}


def pick_track(card, breaking):
    mood = card.get("mood") or ("energetic" if breaking else MOOD_BY_CAT.get(card.get("category"), "news"))
    path = os.path.join(MUSIC, f"{mood}.m4a")
    return path if os.path.exists(path) else os.path.join(MUSIC, "news.m4a")


def bands_png(path, breaking, category):
    top = "BREAKING NEWS" if breaking else (f"{category.upper()} UPDATE" if category else "TODAY'S BIG STORY")
    colour = "#E11D2E" if breaking else "#FFA41B"
    tw = 26 * len(top) + 90
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#FFA41B"/><stop offset="0.55" stop-color="#FF2E7E"/><stop offset="1" stop-color="#7B3BFF"/></linearGradient></defs>
<rect x="{(W - tw) / 2}" y="150" width="{tw}" height="76" rx="14" fill="{colour}"/>
<circle cx="{(W - tw) / 2 + 40}" cy="188" r="11" fill="#FFFFFF"/>
<text x="{W / 2 + 18}" y="203" text-anchor="middle" font-family="Anton" font-size="46" letter-spacing="2" fill="#FFFFFF">{html.escape(top)}</text>
<text x="{W / 2}" y="{TOP + CARD_H + 120}" text-anchor="middle" font-family="Inter" font-weight="700" font-size="40" fill="#FFF6E8">Follow <tspan font-family="Unbounded" font-weight="800" fill="#FFA41B">@trendwala_in</tspan></text>
<text x="{W / 2}" y="{TOP + CARD_H + 172}" text-anchor="middle" font-family="Inter" font-weight="500" font-size="30" fill="#C9C3F0">Tamil Nadu and India news, fast and fact-checked</text>
<rect y="{H - 10}" width="{W}" height="10" fill="url(#g)"/>
</svg>'''
    with tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False) as f:
        f.write(svg); s = f.name
    subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), s, "-o", path], check=True)
    os.unlink(s)


def make_reel(bg_png, fg_png, out_mp4, card, breaking=False, voice_mp3=None, voice_secs=0.0):
    """With a voiceover, the Reel runs as long as the voice plus a beat (9-20 s) and the music ducks under it."""
    dur = max(DUR, min(20.0, voice_secs + 1.8)) if voice_secs else DUR
    bands = out_mp4 + ".bands.png"
    bands_png(bands, breaking, card.get("category", ""))
    track = pick_track(card, breaking)
    frames = int(dur * 30)
    fx = (
        f"[0:v]scale=-1:{H},crop={W}:{H},boxblur=28:2,eq=brightness=-0.22:saturation=1.15,setsar=1[blur];"
        f"[1:v]scale={W * 2}:-1,zoompan=z='min(1+0.0003*on,1.08)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        f":d={frames}:s={W}x{CARD_H}:fps=30,setsar=1[zoom];"
        f"[2:v]format=rgba,fade=in:st=0.3:d=0.6:alpha=1[fg];"
        f"[blur][zoom]overlay=0:{TOP}[a];"
        f"[a][fg]overlay=0:'{TOP}+max(0,24*(1-(t-0.3)/0.6))':eval=frame[b];"
        f"[b][3:v]overlay=0:0,format=yuv420p[v];"
    )
    if voice_secs:
        fx += (f"[4:a]atrim=0:{dur},afade=t=in:st=0:d=0.3,afade=t=out:st={dur - 1.2}:d=1.2,volume=0.22[mus];"
               f"[5:a]adelay=450|450,volume=1.5[vo];"
               f"[mus][vo]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[aud]")
    else:
        fx += f"[4:a]atrim=0:{dur},afade=t=in:st=0:d=0.3,afade=t=out:st={dur - 1.2}:d=1.2,volume=0.9[aud]"
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-loop", "1", "-t", str(dur), "-i", bg_png,
           "-loop", "1", "-t", str(dur), "-i", bg_png,
           "-loop", "1", "-t", str(dur), "-i", fg_png,
           "-loop", "1", "-t", str(dur), "-i", bands,
           "-stream_loop", "-1", "-i", track] + (["-i", voice_mp3] if voice_secs else []) + [
           "-filter_complex", fx, "-map", "[v]", "-map", "[aud]",
           "-t", str(dur), "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4]
    subprocess.run(cmd, check=True)
    os.remove(bands)
    return out_mp4
