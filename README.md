# Trendwala bot

Zero-cost automation for @trendwala_in: trends in, branded news cards out, approved on Telegram, posted to Instagram.

```
GitHub Actions (4x a day)                         Cloudflare Worker (free)
  Google Trends + Google News RSS                   Telegram "Approve" tap
  -> Gemini picks + fact-checks + writes            -> Instagram Graph API: create + publish
  -> Cloudflare FLUX illustration                   -> button turns into "Posted: open"
  -> render.py makes the 1080x1350 card             Weekly: refreshes the Instagram token
  -> commit to repo -> Telegram card with buttons
```

Nothing is ever posted without your tap on Approve.

## Files

| Path | What it does |
|---|---|
| `pipeline/trends.py` | Pulls Google Trends India and Google News sections; gathers headlines from many outlets per story |
| `pipeline/writer.py` | Gemini picks stories, checks every fact against 2+ outlets, writes card + caption + image prompt |
| `pipeline/imagegen.py` | Free FLUX image from Cloudflare Workers AI |
| `pipeline/render.py` | The Trendwala template; wraps and fits text automatically |
| `pipeline/telegram.py` | Sends the card to you with Approve / Reject buttons |
| `pipeline/main.py` | Runs it all (`generate`, then `notify`) |
| `worker/` | Cloudflare Worker that publishes on Approve |
| `.github/workflows/generate.yml` | Schedule: 07:37, 11:37, 15:37, 19:37 IST |
| `state/history.json` | Stories covered in the last 7 days (dedup) |

## Setup (about 45 minutes, all free, no card)

### 1. Telegram bot
1. In Telegram, open **@BotFather**, send `/newbot`, name it `Trendwala Desk`, username e.g. `trendwala_desk_bot`.
2. Copy the **bot token**.
3. Send any message to your new bot, then open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `"chat":{"id": ...}`. That is your **admin chat id**.

### 2. Gemini API key
Google AI Studio (aistudio.google.com) -> Get API key -> Create key. Free tier, no card.

### 3. Cloudflare
1. Sign up at dash.cloudflare.com (free plan).
2. Copy your **Account ID** (right side of the dashboard home).
3. My Profile -> API Tokens -> Create token -> template **Workers AI** -> create. Copy the **API token**.

### 4. GitHub repo
1. Create a **public** repo named `trendwala-bot` and upload these files.
   (Public keeps Actions unlimited and lets Instagram fetch the card image. Keys stay secret in Settings.)
2. Settings -> Secrets and variables -> Actions -> add:
   `GEMINI_API_KEY`, `CF_ACCOUNT_ID`, `CF_API_TOKEN`, `TG_BOT_TOKEN`, `TG_ADMIN_CHAT_ID`
3. Actions tab -> "Generate Trendwala cards" -> **Run workflow**. A card should arrive on Telegram in 2-4 minutes.

### 5. Instagram API (for one-tap posting)
1. developers.facebook.com -> My Apps -> Create app -> use case **Manage messaging & content on Instagram**.
2. Instagram -> API setup with Instagram login -> **Add account** -> log in as @trendwala_in.
3. **Generate token** -> copy the **access token** and the **Instagram user id** shown beside it.
   The app can stay in Development mode: it only posts to your own account.

### 6. Cloudflare Worker
On your computer (needs Node.js):
```
cd worker
npx wrangler login
npx wrangler kv namespace create KV        # paste the id into wrangler.toml
# edit RAW_BASE in wrangler.toml with your GitHub username
npx wrangler secret put TG_BOT_TOKEN
npx wrangler secret put TG_ADMIN_CHAT_ID
npx wrangler secret put TG_WEBHOOK_SECRET  # any long random string
npx wrangler secret put IG_TOKEN
npx wrangler secret put IG_USER_ID
npx wrangler deploy                        # prints https://trendwala-worker.<you>.workers.dev
```
Connect Telegram to the worker (open in a browser once):
```
https://api.telegram.org/bot<TOKEN>/setWebhook?url=https://trendwala-worker.<you>.workers.dev/telegram&secret_token=<TG_WEBHOOK_SECRET>
```

Done. Cards arrive four times a day; tap Approve and they go live.

## Settings you can change
- `POSTS_PER_RUN` (workflow input): cards per run, default 1.
- `GEMINI_MODEL` env: default `gemini-flash-latest`.
- `GEMINI_GROUNDING=0`: turn off Google Search checks if your key's free tier doesn't allow them (the writer falls back automatically).
- `CF_IMAGE_MODEL`: default `@cf/black-forest-labs/flux-1-schnell`.
- Schedule: edit the cron line in `generate.yml` (UTC; IST minus 5:30).

## Free-tier budget (approx.)
- GitHub Actions: free on public repos.
- Gemini: about 4-8 calls per run, well inside free limits at 4 runs a day.
- Cloudflare Workers AI: about 60-100 neurons per image vs 10,000 free per day.
- Cloudflare Worker + KV: a few requests a day vs 100,000 free.
- Instagram Graph API and Telegram: free.

## Safety rules built in
- Every fact needs 2+ outlets; disputed numbers are dropped; no invented quotes.
- Images are illustrations of the theme only: no real faces, logos or text, and every card says "Image: AI illustration".
- Political, religious, death, crime and disaster stories are flagged ⚠️ SENSITIVE in Telegram.
- Nothing posts without your Approve tap; double taps are blocked.
