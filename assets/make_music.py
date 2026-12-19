"""Compose Trendwala's own royalty-free background loops (no samples, no copyright).

  python assets/make_music.py   ->  assets/music/{energetic,news,upbeat}.m4a  (16 s each)

Each track: four-on-the-floor or half-time drums, sub bass, plucked chords and a soft pad,
mixed and lightly compressed. Generated from maths only, so the page owns them outright.
"""
import os, subprocess, wave
import numpy as np

SR = 44100
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "music")


def env(n, a=0.005, d=0.2, s=0.0, r=0.05):
    t = np.arange(n) / SR
    e = np.where(t < a, t / a, np.exp(-(t - a) / max(d, 1e-3)) * (1 - s) + s)
    tail = int(r * SR)
    if tail and n > tail:
        e[-tail:] *= np.linspace(1, 0, tail)
    return e


def kick(n=int(0.35 * SR)):
    t = np.arange(n) / SR
    f = 50 + 110 * np.exp(-t * 28)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * env(n, 0.001, 0.18)


def snare(n=int(0.25 * SR)):
    rng = np.random.default_rng(1)
    t = np.arange(n) / SR
    noise = lowpass(rng.standard_normal(n), 4500)
    return (0.5 * noise * env(n, 0.001, 0.07) + 0.6 * np.sin(2 * np.pi * 185 * t) * env(n, 0.001, 0.06))


def hat(n=int(0.06 * SR), open_=False):
    rng = np.random.default_rng(2)
    x = rng.standard_normal(n if not open_ else int(0.2 * SR))
    x = np.diff(np.concatenate([[0], x]))           # crude high-pass
    return lowpass(x, 9000) * env(len(x), 0.001, 0.02 if not open_ else 0.09) * 0.10


def tone(freq, n, kind="saw"):
    t = np.arange(n) / SR
    if kind == "sine":
        return np.sin(2 * np.pi * freq * t)
    if kind == "square":
        return np.sign(np.sin(2 * np.pi * freq * t)) * 0.6
    ph = (freq * t) % 1.0
    return 2 * ph - 1


def lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.zeros_like(x); prev = 0.0
    for i in range(len(x)):        # one-pole filter; fine for short clips
        prev = (1 - a) * x[i] + a * prev; y[i] = prev
    return y


def midi(m): return 440 * 2 ** ((m - 69) / 12)


def place(buf, sound, at, gain=1.0):
    i = int(at * SR)
    j = min(len(buf), i + len(sound))
    if i < len(buf): buf[i:j] += sound[: j - i] * gain


def track(bpm, chords, style, seconds=16):
    n = int(seconds * SR)
    drums, bass, keys, pad = (np.zeros(n) for _ in range(4))
    beat = 60 / bpm
    bars = int(seconds / (4 * beat)) + 1
    for b in range(bars):
        root, quality = chords[b % len(chords)]
        notes = [root, root + (3 if quality == "m" else 4), root + 7, root + 12]
        t0 = b * 4 * beat
        for q in range(4):
            t = t0 + q * beat
            if style == "news":                      # half-time pulse
                if q in (0, 2): place(drums, kick(), t, 0.9)
                if q == 2: place(drums, snare(), t, 0.5)
            else:
                place(drums, kick(), t, 1.0)
                if q in (1, 3): place(drums, snare(), t, 0.55)
            for e in range(2):
                place(drums, hat(open_=(style == "upbeat" and e == 1)), t + e * beat / 2, 0.8)
            # bass: root on beats, octave bounce for energetic
            bn = int(beat * SR * 0.9)
            m = root - 24 + (12 if style == "energetic" and q % 2 else 0)
            place(bass, tone(midi(m), bn, "sine") * env(bn, 0.005, 0.35, 0.4), t, 0.55)
            # plucked chord stabs
            if style != "news" or q == 0:
                kn = int(beat * SR * (0.45 if style != "news" else 1.8))
                stab = sum(tone(midi(x), kn, "saw") for x in notes[:3]) / 3
                place(keys, stab * env(kn, 0.003, 0.12 if style != "news" else 0.6), t + (beat / 2 if style == "upbeat" else 0), 0.22)
        pn = int(4 * beat * SR)
        chord_pad = sum(tone(midi(x), pn, "saw") for x in notes) / 4
        place(pad, chord_pad * env(pn, 0.4, 3.0, 0.7, 0.3), t0, 0.12)
    keys = lowpass(keys, 2400 if style != "news" else 1500)
    pad = lowpass(pad, 900)
    mix = drums * 0.7 + bass * 1.1 + keys * 1.2 + pad * 1.3
    mix = np.tanh(mix * 1.1) / np.tanh(1.1)            # gentle saturation / glue
    fade = int(0.6 * SR)
    mix[:int(0.02 * SR)] *= np.linspace(0, 1, int(0.02 * SR))
    mix[-fade:] *= np.linspace(1, 0, fade)
    return (mix / np.max(np.abs(mix)) * 0.7).astype(np.float32)


def write(name, x):
    os.makedirs(OUT, exist_ok=True)
    wav = os.path.join(OUT, name + ".wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-ac", "2", "-c:a", "aac", "-b:a", "160k",
                    os.path.join(OUT, name + ".m4a")], check=True)
    os.remove(wav)


if __name__ == "__main__":
    # chord progressions as (midi root, quality)
    write("energetic", track(124, [(57, "m"), (53, ""), (48, ""), (55, "")], "energetic"))   # Am F C G
    write("news", track(92, [(50, "m"), (46, ""), (53, ""), (48, "")], "news"))              # Dm Bb F C
    write("upbeat", track(112, [(48, ""), (55, ""), (57, "m"), (53, "")], "upbeat"))         # C G Am F
    print("written to", OUT)
