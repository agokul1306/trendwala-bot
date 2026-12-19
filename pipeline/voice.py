"""Indian-English voiceover for Reels (free Microsoft Edge neural voices via edge-tts).

edge-tts uses Edge's public read-aloud service. It is free but unofficial, so if it ever
stops working the Reel simply goes out with music only.
"""
import asyncio, os, subprocess

VOICE = os.environ.get("VOICE", "en-IN-PrabhatNeural")      # male; female: en-IN-NeerjaNeural
RATE = os.environ.get("VOICE_RATE", "+8%")


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout.strip()
    return float(out or 0)


def speak(text, out_mp3):
    """Write the voiceover to out_mp3. Returns its length in seconds, or 0 if it failed."""
    if not text or os.environ.get("VOICEOVER", "on") == "off":
        return 0.0
    try:
        import edge_tts
        asyncio.run(edge_tts.Communicate(text, VOICE, rate=RATE).save(out_mp3))
        return duration(out_mp3)
    except Exception as e:
        print(f"[voice] failed, music only: {e}")
        return 0.0
