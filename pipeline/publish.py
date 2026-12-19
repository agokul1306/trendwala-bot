"""Publish a card to Instagram directly (used only when AUTO_POST allows it)."""
import os, time
import requests

GRAPH = "https://graph.facebook.com/v23.0"


def _raw_base():
    repo = os.environ.get("GITHUB_REPOSITORY", "agokul1306/trendwala-bot")
    return f"https://raw.githubusercontent.com/{repo}/main"


def publish(meta):
    tok, ig = os.environ["IG_TOKEN"], os.environ["IG_USER_ID"]
    url = f"{_raw_base()}/{meta['image']}"
    for _ in range(20):                     # wait until GitHub serves the freshly pushed image
        if requests.head(url, timeout=20).status_code == 200: break
        time.sleep(3)
    r = requests.post(f"{GRAPH}/{ig}/media", timeout=60, data={
        "image_url": url, "caption": meta["caption"], "access_token": tok})
    r.raise_for_status()
    cid = r.json()["id"]
    for _ in range(15):
        s = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code", "access_token": tok}, timeout=30).json()
        if s.get("status_code") == "FINISHED": break
        if s.get("status_code") == "ERROR": raise RuntimeError("Instagram could not process the image")
        time.sleep(3)
    r = requests.post(f"{GRAPH}/{ig}/media_publish", data={"creation_id": cid, "access_token": tok}, timeout=60)
    r.raise_for_status()
    mid = r.json()["id"]
    link = requests.get(f"{GRAPH}/{mid}", params={"fields": "permalink", "access_token": tok}, timeout=30).json()
    return link.get("permalink", mid)
