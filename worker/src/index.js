// Trendwala approval + publishing worker (Cloudflare Workers free plan).
// Telegram button tap -> Instagram Graph API publish. Weekly cron refreshes the Instagram token.

const igHost = (env) => env.IG_HOST || "https://graph.facebook.com";

async function tg(env, method, body) {
  const r = await fetch(`https://api.telegram.org/bot${env.TG_BOT_TOKEN}/${method}`, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
  });
  return r.json();
}

async function igToken(env) {
  return (await env.KV.get("ig_token")) || env.IG_TOKEN;
}

async function igPost(env, path, params) {
  const body = new URLSearchParams({ ...params, access_token: await igToken(env) });
  const r = await fetch(`${igHost(env)}/${env.IG_API_VERSION}/${path}`, { method: "POST", body });
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(`${path}: ${JSON.stringify(j.error || j)}`);
  return j;
}

async function igGet(env, path, fields) {
  const r = await fetch(`${igHost(env)}/${env.IG_API_VERSION}/${path}?fields=${fields}&access_token=${await igToken(env)}`);
  return r.json();
}

async function publish(env, id) {
  const meta = await (await fetch(`${env.RAW_BASE}/docs/pending/${id}.json`, { cf: { cacheTtl: 0 } })).json();
  const imageUrl = `${env.RAW_BASE}/${meta.image}`;
  const container = await igPost(env, `${env.IG_USER_ID}/media`, { image_url: imageUrl, caption: meta.caption });
  for (let i = 0; i < 10; i++) {  // wait until Instagram has fetched the image
    const s = await igGet(env, container.id, "status_code");
    if (s.status_code === "FINISHED") break;
    if (s.status_code === "ERROR") throw new Error("Instagram could not process the image");
    await new Promise((res) => setTimeout(res, 2000));
  }
  const media = await igPost(env, `${env.IG_USER_ID}/media_publish`, { creation_id: container.id });
  const info = await igGet(env, media.id, "permalink");
  return { media_id: media.id, permalink: info.permalink, title: meta.title };
}

async function handleCallback(env, cq) {
  const chat = cq.message.chat.id, msg = cq.message.message_id;
  if (String(cq.from.id) !== String(env.TG_ADMIN_CHAT_ID)) {
    return tg(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Not allowed" });
  }
  const [action, id] = cq.data.split(":");
  const done = await env.KV.get(`done:${id}`);
  if (done) {
    return tg(env, "answerCallbackQuery", { callback_query_id: cq.id, text: `Already ${done}` });
  }
  if (action === "no") {
    await env.KV.put(`done:${id}`, "rejected", { expirationTtl: 60 * 60 * 24 * 30 });
    await tg(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Rejected" });
    return tg(env, "editMessageReplyMarkup", { chat_id: chat, message_id: msg, reply_markup: { inline_keyboard: [[{ text: "❌ Rejected", callback_data: "x" }]] } });
  }
  if (action === "ok") {
    await env.KV.put(`done:${id}`, "posting", { expirationTtl: 600 });  // blocks double taps
    await tg(env, "answerCallbackQuery", { callback_query_id: cq.id, text: "Posting to Instagram…" });
    try {
      const res = await publish(env, id);
      await env.KV.put(`done:${id}`, "posted", { expirationTtl: 60 * 60 * 24 * 30 });
      await env.KV.put(`posted:${id}`, JSON.stringify({ ...res, at: new Date().toISOString() }));
      await tg(env, "editMessageReplyMarkup", { chat_id: chat, message_id: msg, reply_markup: { inline_keyboard: [[{ text: "✅ Posted: open", url: res.permalink }]] } });
    } catch (e) {
      await env.KV.delete(`done:${id}`);
      await tg(env, "sendMessage", { chat_id: chat, text: `Post failed for ${id}: ${e.message}` });
    }
  }
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (req.method === "POST" && url.pathname === "/telegram") {
      if (req.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.TG_WEBHOOK_SECRET) {
        return new Response("forbidden", { status: 403 });
      }
      const update = await req.json();
      if (update.callback_query) await handleCallback(env, update.callback_query);
      return new Response("ok");
    }
    return new Response("Trendwala worker is running");
  },

  // Instagram-login tokens last 60 days; refresh weekly. System-user tokens need no refresh.
  async scheduled(event, env) {
    if (event.cron !== env.TOKEN_REFRESH_CRON) {
      // Start the right GitHub workflow (GitHub's own cron is unreliable).
      const workflow = event.cron === "37 17 * * *" ? "analytics.yml" : "radar.yml";
      const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/${workflow}/dispatches`, {
        method: "POST",
        headers: { Authorization: `Bearer ${env.GH_DISPATCH_TOKEN}`, Accept: "application/vnd.github+json",
                   "User-Agent": "trendwala-worker", "content-type": "application/json" },
        body: JSON.stringify({ ref: "main" }),
      });
      if (r.status !== 204) {
        const last = Number(await env.KV.get("dispatch_alert") || 0);
        if (Date.now() - last > 3 * 3600 * 1000) {        // at most one alert every 3 hours
          await env.KV.put("dispatch_alert", String(Date.now()));
          await tg(env, "sendMessage", { chat_id: env.TG_ADMIN_CHAT_ID, text: `Could not start ${workflow}: ${r.status} ${await r.text()}` });
        }
      }
      return;
    }
    if (igHost(env).includes("graph.facebook.com")) return;  // system-user tokens never expire
    const r = await fetch(`${igHost(env)}/refresh_access_token?grant_type=ig_refresh_token&access_token=${await igToken(env)}`);
    const j = await r.json();
    if (j.access_token) {
      await env.KV.put("ig_token", j.access_token);
    } else {
      await tg(env, "sendMessage", { chat_id: env.TG_ADMIN_CHAT_ID, text: `Instagram token refresh failed: ${JSON.stringify(j)}` });
    }
  },
};
