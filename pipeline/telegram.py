"""Send a finished card to the admin on Telegram with Approve / Reject buttons."""
import json, os
import requests

def _api(method, **kw):
    r = requests.post(f"https://api.telegram.org/bot{os.environ['TG_BOT_TOKEN']}/{method}", timeout=60, **kw)
    r.raise_for_status()
    return r.json()

def send_for_approval(post_id, png_path, caption, meta):
    chat = os.environ["TG_ADMIN_CHAT_ID"]
    flag = "⚠️ SENSITIVE: check carefully\n" if meta.get("sensitive") else ""
    if meta.get("needs_review"):
        probs = "; ".join((meta.get("verify") or {}).get("problems") or [])[:400]
        flag = (f"🛑 FACT-CHECK FLAGGED: {probs}\nTap Approve to post as is, Reject to drop. No reply in "
                f"{os.environ.get('HOLD_MINUTES', '5')} min = I fix it, re-check it and post the corrected version.\n") + flag
    tag = "⚡ BREAKING" if meta.get("breaking") else "🆕"
    why = ("\nWhy now: " + "; ".join(meta.get("signals") or [])[:300]) if meta.get("signals") else ""
    head = f"{flag}{tag} {meta['category']} · score {meta.get('score','?')}\n{meta['title']}{why}\n\n"
    buttons = {"inline_keyboard": [[
        {"text": "✅ Approve & post", "callback_data": f"ok:{post_id}"},
        {"text": "❌ Reject", "callback_data": f"no:{post_id}"}]]}
    with open(png_path, "rb") as f:
        _api("sendPhoto", data={"chat_id": chat, "caption": (head + caption)[:1024],
                                "reply_markup": json.dumps(buttons)},
             files={"photo": f})
    checks = "\n".join(f"• {c['fact']} ({', '.join(c['outlets'])})" for c in meta.get("facts_checked", []))
    if checks:
        _api("sendMessage", data={"chat_id": chat, "text": f"Fact check for {post_id}:\n{checks}"[:4000]})

def notify(text):
    _api("sendMessage", data={"chat_id": os.environ["TG_ADMIN_CHAT_ID"], "text": text[:4000]})


def download_photo(file_id):
    """Fetch a photo the admin sent to the bot (largest size)."""
    tok = os.environ["TG_BOT_TOKEN"]
    info = requests.get(f"https://api.telegram.org/bot{tok}/getFile", params={"file_id": file_id}, timeout=30).json()
    path = info["result"]["file_path"]
    r = requests.get(f"https://api.telegram.org/file/bot{tok}/{path}", timeout=60)
    r.raise_for_status()
    return r.content
