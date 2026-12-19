"""Free illustrations from Cloudflare Workers AI (10,000 free neurons/day)."""
import base64, os
import requests

MODEL = os.environ.get("CF_IMAGE_MODEL", "@cf/black-forest-labs/flux-1-schnell")
STYLE = (", professional press photograph, photorealistic, 35mm lens, shallow depth of field, natural "
         "dramatic light, rich colour, high detail, no readable text, no logos, no watermark, no close-up faces")

def generate(prompt):
    acct, token = os.environ["CF_ACCOUNT_ID"], os.environ["CF_API_TOKEN"]
    r = requests.post(
        f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{MODEL}",
        headers={"Authorization": f"Bearer {token}"},
        json={"prompt": prompt + STYLE, "steps": 8}, timeout=120)
    r.raise_for_status()
    if r.headers.get("content-type", "").startswith("image/"):
        return r.content
    return base64.b64decode(r.json()["result"]["image"])
