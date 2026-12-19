"""Publish to Instagram directly: the Reel first (best reach), the card image if the Reel fails.

Files are served from the public repo through jsDelivr, pinned to the exact commit, so
Instagram always gets the right file with the right content type.
"""
import os, subprocess, time
import requests

GRAPH = "https://graph.facebook.com/v23.0"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def _url(rel):
    repo = os.environ.get("GITHUB_REPOSITORY", "agokul1306/trendwala-bot")
    sha = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip() or "main"
    url = f"https://cdn.jsdelivr.net/gh/{repo}@{sha}/{rel}"
    for _ in range(20):                      # wait until the CDN can serve the new file
        try:
            if requests.head(url, timeout=20, allow_redirects=True).status_code == 200: return url
        except requests.RequestException:
            pass
        time.sleep(3)
    return f"https://raw.githubusercontent.com/{repo}/{sha}/{rel}"


def _wait(cid, tok, tries=40, pause=5):
    for _ in range(tries):
        s = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code,status", "access_token": tok}, timeout=30).json()
        if s.get("status_code") == "FINISHED": return
        if s.get("status_code") == "ERROR": raise RuntimeError(f"Instagram could not process the media: {s.get('status')}")
        time.sleep(pause)
    raise RuntimeError("Instagram took too long to process the media")


def _finish(ig, cid, tok):
    r = requests.post(f"{GRAPH}/{ig}/media_publish", data={"creation_id": cid, "access_token": tok}, timeout=60)
    r.raise_for_status()
    mid = r.json()["id"]
    j = requests.get(f"{GRAPH}/{mid}", params={"fields": "permalink", "access_token": tok}, timeout=30).json()
    return j.get("permalink", mid)


def publish_reel(meta, tok, ig):
    r = requests.post(f"{GRAPH}/{ig}/media", timeout=60, data={
        "media_type": "REELS", "video_url": _url(meta["reel"]), "caption": meta["caption"],
        "share_to_feed": "true", "cover_url": _url(meta["image"]), "access_token": tok})
    if r.status_code >= 400: raise RuntimeError(r.text[:300])
    cid = r.json()["id"]
    _wait(cid, tok)
    return _finish(ig, cid, tok)


def publish_image(meta, tok, ig):
    r = requests.post(f"{GRAPH}/{ig}/media", timeout=60, data={
        "image_url": _url(meta["image"]), "caption": meta["caption"], "access_token": tok})
    if r.status_code >= 400: raise RuntimeError(r.text[:300])
    cid = r.json()["id"]
    _wait(cid, tok, tries=15, pause=3)
    return _finish(ig, cid, tok)


def publish(meta):
    """Returns (permalink, "Reel" | "post")."""
    tok, ig = os.environ["IG_TOKEN"], os.environ["IG_USER_ID"]
    if meta.get("reel") and os.environ.get("POST_FORMAT", "reel") == "reel":
        try:
            return publish_reel(meta, tok, ig), "Reel"
        except Exception as e:
            print(f"[publish] Reel failed ({e}); posting the card image instead")
    return publish_image(meta, tok, ig), "post"
