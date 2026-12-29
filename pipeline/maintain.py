"""List recent Instagram media, or delete given media ids (used only on the owner's instruction)."""
import os, sys, json, requests
G = "https://graph.facebook.com/v23.0"
tok, ig = os.environ.get("IG_TOKEN", ""), os.environ.get("IG_USER_ID", "")
action, ids = os.environ.get("ACTION", "list"), [i for i in os.environ.get("IDS", "").replace(",", " ").split() if i]
if action == "list":
    r = requests.get(f"{G}/{ig}/media", params={"fields": "id,caption,timestamp,media_product_type,permalink",
                                                 "limit": 50, "access_token": tok}, timeout=30).json()
    for m in r.get("data", []):
        print("MEDIA", m["timestamp"], m["id"], m.get("media_product_type"), m.get("permalink"),
              (m.get("caption") or "")[:60].replace("\n", " "))
    if "error" in r: print(r)
elif action == "delete":
    for i in ids:
        r = requests.delete(f"{G}/{i}", params={"access_token": tok}, timeout=30)
        print("DELETE", i, r.status_code, r.text[:200])
elif action == "evidence":
    sys.path.insert(0, os.path.dirname(__file__)); import trends
    for e in trends.evidence(os.environ.get("IDS", "")):
        print("EV", e["source"], "|", e["title"][:70], "|", "ARTICLE %d chars" % len(e.get("article", "")) if e.get("article") else "")
elif action == "groqtest":
    sys.path.insert(0, os.path.dirname(__file__)); import writer
    print("GROQ key present:", bool(os.environ.get("GROQ_API_KEY")))
    try:
        ms = requests.get("https://api.groq.com/openai/v1/models", timeout=30,
                          headers={"Authorization": f"Bearer {os.environ.get('GROQ_API_KEY','')}"}).json()
        print("GROQ models:", sorted(m["id"] for m in ms.get("data", [])))
    except Exception as e: print("GROQ models error:", e)
    try: print("GROQ reply:", writer._groq('Return JSON {"ok": true}')[:200], "| skipped:", writer._GROQ_SKIP)
    except Exception as e: print("GROQ error:", str(e)[:300])
elif action == "bg":
    # make background images for design samples: IDS = pending card ids
    sys.path.insert(0, os.path.dirname(__file__)); import imagegen
    root = os.path.join(os.path.dirname(__file__), "..")
    os.makedirs(os.path.join(root, "docs", "samples"), exist_ok=True)
    for i in ids:
        m = json.load(open(os.path.join(root, "docs", "pending", i + ".json")))
        img = imagegen.generate(m["card"]["image_prompt"])
        open(os.path.join(root, "docs", "samples", i + "-bg.png"), "wb").write(img)
        print("BG", i, len(img))
