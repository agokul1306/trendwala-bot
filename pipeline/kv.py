"""Read/write the Worker's Cloudflare KV store from GitHub Actions (shared approval state)."""
import os
import requests

API = "https://api.cloudflare.com/client/v4/accounts/{acct}/storage/kv/namespaces"
_ns = None


def _base():
    global _ns
    acct, tok = os.environ["CF_ACCOUNT_ID"], os.environ["CF_API_TOKEN"]
    h = {"Authorization": f"Bearer {tok}"}
    if _ns is None:
        r = requests.get(API.format(acct=acct), headers=h, params={"per_page": 100}, timeout=30).json()
        _ns = next(n["id"] for n in r["result"] if n["title"] == "trendwala")
    return f"{API.format(acct=acct)}/{_ns}/values", h


def get(key):
    url, h = _base()
    r = requests.get(f"{url}/{key}", headers=h, timeout=30)
    return r.text if r.status_code == 200 else None


def put(key, value, ttl=60 * 60 * 24 * 30):
    url, h = _base()
    requests.put(f"{url}/{key}", headers=h, params={"expiration_ttl": ttl}, data=value.encode(), timeout=30)
