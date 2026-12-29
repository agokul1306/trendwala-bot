import { dashboardHtml } from "./dashboard.js";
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

async function waitReady(env, id, tries = 40, pause = 4000) {
  for (let i = 0; i < tries; i++) {
    const s = await igGet(env, id, "status_code");
    if (s.status_code === "FINISHED") return;
    if (s.status_code === "ERROR") throw new Error("Instagram could not process the media");
    await new Promise((res) => setTimeout(res, pause));
  }
  throw new Error("Instagram took too long to process the media");
}

async function publish(env, id) {
  const meta = await (await fetch(`${env.RAW_BASE}/docs/pending/${id}.json`, { cf: { cacheTtl: 0 } })).json();
  const cdn = `https://cdn.jsdelivr.net/gh/${env.GH_REPO}@main`;
  let container;
  if (meta.reel) {
    try {                                          // Reel first (best reach), card image as fallback
      container = await igPost(env, `${env.IG_USER_ID}/media`, {
        media_type: "REELS", video_url: `${cdn}/${meta.reel}`, cover_url: `${env.RAW_BASE}/${meta.image}`,
        caption: meta.caption, share_to_feed: "true" });
      await waitReady(env, container.id);
    } catch (e) { container = null; }
  }
  if (!container) {
    container = await igPost(env, `${env.IG_USER_ID}/media`, { image_url: `${env.RAW_BASE}/${meta.image}`, caption: meta.caption });
    await waitReady(env, container.id, 10, 2000);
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

async function dispatch(env, workflow, inputs = {}) {
  const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/${workflow}/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.GH_DISPATCH_TOKEN}`, Accept: "application/vnd.github+json",
               "User-Agent": "trendwala-worker", "content-type": "application/json" },
    body: JSON.stringify({ ref: "main", inputs }),
  });
  return r.status;
}

const HELP = [
  "Trendwala Desk commands:",
  "• Send a photo with a caption describing the story → I make a card + Reel with your photo and post it.",
  "• post: <story>  → make and post a card about that story now.",
  "• radar → run the viral radar now.",
  "• report → send the performance report now.",
  "• compete add @page / compete remove @page / compete list → manage the competitor pages we track.",
  "Only use photos you have the right to use (your own, or official handouts that allow reuse).",
].join("\n");

async function handleMessage(env, msg) {
  if (String(msg.from?.id) !== String(env.TG_ADMIN_CHAT_ID)) return;
  const chat = msg.chat.id;
  const say = (text) => tg(env, "sendMessage", { chat_id: chat, text });
  const text = (msg.caption || msg.text || "").trim();
  if (msg.photo && msg.photo.length) {
    if (!text) return say("Add a caption to the photo describing the story, then send it again.");
    const fileId = msg.photo[msg.photo.length - 1].file_id;
    const st = await dispatch(env, "generate.yml", { topic: text.slice(0, 250), photo: fileId, posts: "1" });
    return say(st === 204 ? `Making a card + Reel with your photo about: "${text.slice(0, 120)}". It will post in a few minutes.`
                          : `Could not start (${st}).`);
  }
  const m = text.match(/^\/?post[:\s]+(.+)/i);
  if (m) {
    const st = await dispatch(env, "generate.yml", { topic: m[1].slice(0, 250), posts: "1" });
    return say(st === 204 ? `On it: "${m[1].slice(0, 120)}". Fact-checking, then posting.` : `Could not start (${st}).`);
  }
  const c = text.match(/^\/?compete\s+(add|remove|list)\s*@?([\w.]*)/i);
  if (c) {
    const list = JSON.parse((await env.KV.get("competitors")) || "[]");
    const name = (c[2] || "").toLowerCase();
    if (c[1].toLowerCase() === "add" && name && !list.includes(name)) list.push(name);
    if (c[1].toLowerCase() === "remove") { const i = list.indexOf(name); if (i >= 0) list.splice(i, 1); }
    await env.KV.put("competitors", JSON.stringify(list));
    return say("Tracking (besides the defaults @mokkaengineer_ and @itssarathhere): " + (list.length ? list.map((x) => "@" + x).join(", ") : "none yet") +
               "\nOnly public business or creator accounts can be read. Changes show in tonight's review.");
  }
  if (/^\/?radar$/i.test(text)) return say((await dispatch(env, "radar.yml")) === 204 ? "Radar running." : "Could not start radar.");
  if (/^\/?report$/i.test(text)) return say((await dispatch(env, "analytics.yml")) === 204 ? "Report coming up." : "Could not start report.");
  return say(HELP);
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
      else if (update.message) await handleMessage(env, update.message);
      return new Response("ok");
    }
    if (url.pathname === "/dashboard" || url.pathname === "/dashboard.json") {
      if (!env.DASH_KEY || url.searchParams.get("k") !== env.DASH_KEY) return new Response("Not found", { status: 404 });
      if (url.pathname === "/dashboard") {
        return new Response(dashboardHtml(env.DASH_KEY), { headers: { "content-type": "text/html; charset=utf-8",
          "cache-control": "no-store", "x-robots-tag": "noindex" } });
      }
      const r = await fetch(`${env.RAW_BASE}/state/dashboard.json`, { cf: { cacheTtl: 120 } });
      return new Response(r.ok ? await r.text() : "{}", { headers: { "content-type": "application/json", "cache-control": "no-store" } });
    }
    return new Response("Trendwala worker is running");
  },

  // Instagram-login tokens last 60 days; refresh weekly. System-user tokens need no refresh.
  async scheduled(event, env) {
    if (event.cron !== env.TOKEN_REFRESH_CRON) {
      // Start the right GitHub workflow (GitHub's own cron is unreliable).
      const workflow = event.cron === "*/15 * * * *" ? "radar.yml"
        : event.cron === "27 14 * * *" ? "roundup.yml" : "analytics.yml";
      const inputs = event.cron === "37 17 * * *" ? { report: "1" } : (workflow === "analytics.yml" ? { report: "0" } : {});
      const status = await dispatch(env, workflow, inputs);
      // Explainer carousels ride on the 12:22 IST dashboard refresh: EXPLAINED Tue/Fri, TN IN NUMBERS Sun
      if (event.cron === "52 */3 * * *" && new Date().getUTCHours() === 6) {
        const day = new Date().getUTCDay();
        const kind = day === 2 || day === 5 ? "explained" : day === 0 ? "numbers" : null;
        if (kind) await dispatch(env, "explainer.yml", { kind, publish: "1" });
      }
      if (status !== 204) {
        const last = Number(await env.KV.get("dispatch_alert") || 0);
        if (Date.now() - last > 3 * 3600 * 1000) {        // at most one alert every 3 hours
          await env.KV.put("dispatch_alert", String(Date.now()));
          await tg(env, "sendMessage", { chat_id: env.TG_ADMIN_CHAT_ID, text: `Could not start ${workflow}: ${status}` });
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
