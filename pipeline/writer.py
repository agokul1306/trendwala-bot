"""Gemini (free tier) picks stories and writes cards from evidence only."""
import json, os, re, time
import requests

MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_MODELS", "gemini-flash-latest,gemini-3.8-flash,gemini-3.6-flash,gemini-flash-lite-latest").split(",") if m.strip()]
URL = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
USE_SEARCH = os.environ.get("GEMINI_GROUNDING", "1") == "1"

BRAND = """You are the editor of Trendwala (@trendwala_in), an Instagram news page for young people in
Tamil Nadu and across India. Priority order: 1) Tamil Nadu news (Chennai, state politics, Kollywood,
TN sport and events), 2) sports, 3) cinema, 4) tech, 5) national politics, 6) big events,
7) viral moments, 8) major world news. Voice: plain English, punchy, factual,
no clickbait lies, no hate, no defamation. Fact first, then a short smart take."""

CF_TEXT_MODEL = os.environ.get("CF_TEXT_MODEL", "@cf/meta/llama-3.3-70b-instruct-fp8-fast")
GEMINI_BUDGET = int(os.environ.get("GEMINI_BUDGET_SECONDS", "150"))

def _cloudflare(prompt):
    """Free backup writer: Cloudflare Workers AI (same free 10k neurons/day as images)."""
    acct, token = os.environ["CF_ACCOUNT_ID"], os.environ["CF_API_TOKEN"]
    r = requests.post(
        f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{CF_TEXT_MODEL}",
        headers={"Authorization": f"Bearer {token}"}, timeout=120,
        json={"messages": [{"role": "system", "content": "Reply with valid JSON only, no prose."},
                           {"role": "user", "content": prompt}],
              "max_tokens": 2500, "temperature": 0.4})
    r.raise_for_status()
    res = r.json()["result"]
    out = res.get("response", res)
    return out if isinstance(out, str) else json.dumps(out)

# Groq free tier: each model has its own per-minute token limit, so on a limit (429) or a retired
# model (404) move to the next one. Big prompts (evidence) often exceed gpt-oss-120b's small limit.
GROQ_MODELS = [m for m in os.environ.get("GROQ_MODELS", "openai/gpt-oss-120b,meta-llama/llama-4-maverick-17b-128e-instruct,"
               "meta-llama/llama-4-scout-17b-16e-instruct,openai/gpt-oss-20b").split(",") if m]
_GROQ_SKIP = set()

def _groq_one(model, prompt, json_mode):
    body = {"model": model, "temperature": 0.4, "max_tokens": 6000,
            "messages": [{"role": "system", "content": "Reply with valid JSON only, no prose." if json_mode
                          else "You are a careful news editor."},
                         {"role": "user", "content": prompt}]}
    if json_mode: body["response_format"] = {"type": "json_object"}
    url, hdr = "https://api.groq.com/openai/v1/chat/completions", {"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"}
    r = requests.post(url, timeout=90, headers=hdr, json=body)
    if r.status_code == 400 and json_mode:
        # Groq rejects replies that fail its JSON check (json_validate_failed); retry without it, we parse ourselves
        print(f"[writer] Groq 400 ({model}): {r.text[:120]}; retrying without JSON mode")
        body.pop("response_format", None)
        r = requests.post(url, timeout=90, headers=hdr, json=body)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]

def _groq(prompt, json_mode=True):
    """Primary writer when GROQ_API_KEY is set: Groq's free tier, fast and rarely overloaded."""
    last = None
    for m in GROQ_MODELS:
        if m in _GROQ_SKIP: continue
        try:
            return _groq_one(m, prompt, json_mode)
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else 0
            last = e
            if code in (404, 429, 413):
                print(f"[writer] Groq {m}: {code}; trying the next Groq model")
                _GROQ_SKIP.add(m); continue
            raise
    raise last or RuntimeError("no Groq model available")

_GROQ_DOWN = not os.environ.get("GROQ_API_KEY")

_GEMINI_DOWN = False   # once Gemini fails in a run, skip it for the rest of the run
GEMINI_PAUSE_MIN = 90  # ...and for the next runs too, so each run doesn't waste minutes retrying it

def _gemini_paused():
    try:
        import kv, time
        return float(kv.get("gemini_down_until") or 0) > time.time()
    except Exception:
        return False

def _pause_gemini():
    try:
        import kv, time
        kv.put("gemini_down_until", str(time.time() + GEMINI_PAUSE_MIN * 60))
        print(f"[writer] pausing Gemini for {GEMINI_PAUSE_MIN} min")
    except Exception:
        pass

if _gemini_paused():
    _GEMINI_DOWN = True
    print("[writer] Gemini paused after recent failures; using Cloudflare")
LAST_ENGINE = None     # "gemini" or "cloudflare": the verifier uses the other one

def _call(prompt, json_mode=True, search=False):
    global _GEMINI_DOWN, _GROQ_DOWN, LAST_ENGINE
    if not search and not _GROQ_DOWN:
        try:
            out = _groq(prompt, json_mode); LAST_ENGINE = "groq"; return out
        except Exception as e:
            print(f"[writer] Groq failed ({str(e)[:120]}); trying Gemini")
            if len(_GROQ_SKIP) >= len(GROQ_MODELS) or not isinstance(e, requests.HTTPError): _GROQ_DOWN = True
    if _GEMINI_DOWN:
        if search: raise requests.HTTPError("gemini down this run")
        LAST_ENGINE = "cloudflare"; return _cloudflare(prompt)
    try:
        out = _gemini(prompt, json_mode, search); LAST_ENGINE = "gemini"; return out
    except requests.HTTPError:
        if search: raise          # writer() retries without search first
        print("[writer] Gemini failed; using Cloudflare backup")
        LAST_ENGINE = "cloudflare"; return _cloudflare(prompt)
    except (RuntimeError, requests.Timeout, requests.ConnectionError) as e:
        _GEMINI_DOWN = True
        _pause_gemini()
        if search: raise requests.HTTPError(str(e))
        print(f"[writer] Gemini unavailable ({e}); using Cloudflare backup")
        LAST_ENGINE = "cloudflare"; return _cloudflare(prompt)

def _gemini(prompt, json_mode=True, search=False):
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.4}}
    if search:
        body["tools"] = [{"google_search": {}}]
    elif json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    last, start = None, time.time()
    for model in MODELS:
        if time.time() - start > GEMINI_BUDGET:
            break                 # free-tier models get busy: try the next one
        for attempt in range(2):
            try:
                r = requests.post(URL.format(m=model), json=body, timeout=60,
                                  headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
            except requests.Timeout:
                last = f"{model}: timeout"; print(f"[gemini] {last}"); break
            if search and r.status_code == 429:   # search quota used up: answer without it
                raise requests.HTTPError(f"{model}: search quota {r.text[:150]}")
            if r.status_code in (429, 500, 503):
                last = f"{model}: {r.status_code} {r.text[:200]}"
                print(f"[gemini] {last}")
                time.sleep(8); continue
            if r.status_code == 404:
                last = f"{model}: not found"; break
            if r.status_code >= 400 and search:
                raise requests.HTTPError(f"{model}: {r.status_code} {r.text[:200]}")
            r.raise_for_status()
            parts = r.json()["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts)
    if search:
        raise requests.HTTPError(f"search unavailable: {last}")
    raise RuntimeError(f"All Gemini models busy or unavailable: {last}")

def _json(text):
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m: text = m.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=0)
    end = max(text.rfind("}"), text.rfind("]"))
    body = text[start:end + 1] if end > start else text[start:]
    return json.loads(body, strict=False)   # allow raw newlines inside strings (captions)

def _call_json(prompt, **kw):
    """Call the model and parse JSON; ask once more if the reply isn't valid JSON."""
    try:
        return _json(_call(prompt, **kw))
    except json.JSONDecodeError as e:
        print(f"[writer] reply was not valid JSON ({e}); retrying once")
        return _json(_call(prompt + "\n\nReturn ONLY one valid JSON object. Escape newlines inside strings as \\n.", **kw))

def fix_label_headline(card):
    """The model sometimes writes '[Label] rest of headline'. Rewrite those into one natural sentence."""
    h = (card.get("headline") or "").strip()
    if not h.startswith("["):
        return card
    prompt = (f"Rewrite this Instagram news headline as ONE natural English sentence of 6-9 words (max 60 "
              f"characters): who did what, with the most surprising detail. Keep every fact, add none. Put "
              f"[square brackets] around the 1-3 most striking words INSIDE the sentence, not at the start.\n"
              f"Headline: {h}\nContext: {card.get('context', '')}\n"
              f'Return JSON: {{"headline": str}}')
    try:
        new = (_call_json(prompt) or {}).get("headline", "").strip()
        if new and len(new) <= 64 and not new.startswith("["):
            print(f"[writer] headline rewritten: {h} -> {new}")
            card["headline"] = new
    except Exception as e:
        print(f"[writer] headline rewrite failed: {e}")
    return card


def learnings():
    """What the analytics loop has learned (state/learning.json), as a short prompt section."""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "state", "learning.json")
    try:
        L = json.load(open(p))
    except Exception:
        return ""
    lines = []
    if L.get("category_rank"):
        lines.append("Categories by audience response (best first): " + ", ".join(L["category_rank"]))
    if L.get("top_headlines"):
        lines.append("Headlines that performed best: " + " | ".join(L["top_headlines"][:5]))
    if L.get("weak_headlines"):
        lines.append("Headlines that performed worst (avoid this style): " + " | ".join(L["weak_headlines"][:3]))
    if L.get("notes"):
        lines.append("Notes: " + " ".join(L["notes"][:4]))
    if L.get("competitor_lessons"):
        lines.append("Lessons from bigger pages in our niche: " + " ".join(L["competitor_lessons"][:4]))
    if L.get("caption_style"):
        lines.append("Caption style that works in our niche: " + L["caption_style"])
    if L.get("post_review_changes"):
        lines.append("Changes our post reviews asked for: " + " ".join(L["post_review_changes"][-4:]))
    return ("\nWHAT OUR AUDIENCE RESPONDS TO (from our own Instagram insights):\n" + "\n".join(lines) + "\n") if lines else ""

def pick(cands, recent_titles, n=3):
    prompt = f"""{BRAND}
{learnings()}
Below are today's trending candidates (Google Trends India + Google News India/world sections).
Pick the {n} best stories for an Instagram news card right now.

Score each 0-100 on: broad interest to Indians aged 18-35, freshness (last 24h), shareability,
a clear concrete number or fact for the sticker, and visual potential.
Skip: stories we already covered (list below), pure speculation or rumours, graphic crime,
celebrity personal tragedies, anything only one outlet reports, and stories that need a real
person's photo to make sense.
Prefer Tamil Nadu stories when they are genuinely big; otherwise keep a mix of categories.

Already covered recently:
{json.dumps(recent_titles[-60:], ensure_ascii=False)}

Candidates:
{json.dumps(cands, ensure_ascii=False)}

Return JSON: {{"picks": [{{"title": str, "search_query": "3-6 word news search query",
"category": one of ["Tamil Nadu","Politics","Sports","Cinema","Tech","Business","Events","Viral","India","World"],
"score": int, "sensitive": bool (politics, religion, death, crime, disaster), "why": str}}]}}"""
    return _call_json(prompt)["picks"]

def write(pick, evidence, today):
    prompt = f"""{BRAND}

{learnings()}
Write one Trendwala news card about: {pick['title']}
First decide if this is worth a post: skip pure rumours, graphic crime, celebrity personal
tragedies, and anything you cannot confirm. Return {{"skip": "reason"}} in that case.
Our page grows on stories people FEEL something about and want to share: human stories, big wins,
shocking incidents, money in people's pockets, big film moments. Also skip ("routine") anything that
is only: a party meeting or resolution, one leader criticising another, a petition or memorandum,
daily gold/petrol/vegetable prices, a routine weather alert, a minor appointment. Post those only if
they are truly big news across Tamil Nadu (e.g. a record price, a cyclone, a government falling).
Today's date: {today}

EVIDENCE (headlines and snippets from different outlets):
{json.dumps(evidence, ensure_ascii=False)}

{"You may also use Google Search to confirm facts." if USE_SEARCH else ""}

{"THIS STORY WAS SENT BY OUR OWN TEAM. The item from 'Trendwala team' is a first-hand source: you may use it as one of the sources (write it as 'Trendwala'). Still never invent numbers or quotes." if pick.get("manual") else ""}
HARD RULES
- Read ALL the reports below, not just the first one. They are sorted newest first; items with
  "article" contain the full report. Use the LATEST confirmed figures (death tolls, scores, counts
  change over time) and say "so far" when a number is still rising.
- Polls, predictions, leaks, "sources say" and social-media claims are not confirmed facts: never
  state them as fact. If the story rests only on such a claim, return {{"skip": "unconfirmed"}}.
- Every fact and number on the card must be supported by at least TWO different outlets
  (in the evidence or your search results). If two outlets disagree on a number, leave it out.
- If you cannot confirm the core fact from two outlets, return {{"skip": "reason"}}.
- Never invent quotes. No real person's words in quotation marks.
- The "take" is our opinion: one witty or insightful line, fair, no insults, no political side-taking.
- For political, religious, death, crime or disaster stories keep the take neutral and factual.

CARD FIELDS (keep within limits)
- headline: 6-9 words, max 60 characters, one natural English sentence a person would say out loud:
  WHO did WHAT, with the most surprising detail. Put [square brackets] around the 1-3 most striking
  words INSIDE the sentence (never a label stuck on the front, never the first word alone).
  GOOD: "4 TN students [drown] in Kerala's Bhavani river" | "Kohli chants: Gambhir's [reaction] goes viral"
        "Gold falls to [₹11,545] in Coimbatore today" | "TN wins [double gold] at national basketball"
  BAD (never write like this): "[Gold] Coimbatore price drops to ₹11,545" | "[Clash] DMK, Congress workers
        in Thoothukudi" | "[Temp Drop] Cold snap expected" | "[Chip worries] US strike lifts dollar"
- sticker_label: max 22 characters, e.g. "Record IPL bid"
- sticker_value: max 7 characters and MUST contain a digit: the key number, e.g. "₹28 Cr",
  "2 Bn", "#1", "99%", "28.5K". If the story has no confirmed number, use "" (no sticker).
- context: 1-2 sentences, max 150 characters total. Extra facts that explain the headline.
- take: max 95 characters.
- sources: 2-3 outlet names that confirm the facts, comma separated.
- date: the date of the event, like "16 Dec 2026".
- caption: Instagram caption. Line 1: a hook under 90 characters that makes people tap "more"
  (a surprising fact or a question, 1 emoji). Then 2 short paragraphs: the news, why it matters to
  people in Tamil Nadu / India. Then ONE easy question people can answer in a word or emoji,
  like "Who's winning this series? 🏏 Comment below" or "Fair decision? Reply YES or NO 👇". Then "Sources: ..." line, then 8-12 relevant hashtags including #trendwala. Max 1500 chars.
- image_prompt: a realistic, news-photo-style SCENE of where/what the story is about: the stadium under
  lights, the film premiere stage, the Chennai street, the assembly building, the factory floor, the
  phone on a desk. Shot like a press photographer: natural light or floodlights, shallow depth of field,
  35mm look. People only as distant silhouettes or from behind; no recognisable faces, no logos, no text,
  no party flags. Main subject in the upper-middle of the frame.
- template: pick ONE:
    "score"     sports results. Fill "score": {{"team_a","score_a","team_b","score_b","result",
                "stars": up to 3 short chips like "Gill 112*"}}. Every score and figure must be confirmed by
                two outlets; if not, use "standard".
    "poster"    cinema / OTT / box office. Fill "poster": {{"title": film name, "figure": the key number
                (e.g. "₹230 Cr", "4.5/5", "Jan 14"), "label": what the figure is (e.g. "India gross, 2 days")}}.
                Figure must be confirmed by two outlets; if outlets differ, give the range or use "standard".
    "statement" politics / government decisions. Fill "statement": {{"who": the person, party or body,
                "point": the decision or claim summarised in your own words (max 110 characters)}}. This is
                a summary, NEVER a quotation.
    "standard"  everything else (uses sticker_value / sticker_label).
- focus_y: 0.3-0.6, where the main subject sits vertically in the image.
- voiceover: what a news presenter says over the Reel, in natural spoken Indian English, 25-40 words:
  a hook first ("Big news from Chennai..."), then the facts, then end with "Follow Trendwala for more."
  Write numbers the way people say them ("twenty-eight crore rupees", "two to one"), no symbols or brackets.
- mood: background music for the Reel: "energetic" (sport, big wins, breaking), "news" (serious,
  politics, policy, tragedy), or "upbeat" (cinema, tech, viral, celebrations).

Return JSON only:
{{"category": {json.dumps(pick['category']) if pick.get('category') else 'one of ["Tamil Nadu","Politics","Sports","Cinema","Tech","Business","Events","Viral","India","World"]'},
"sensitive": bool (politics, religion, death, crime, disaster), "date": str, "sticker_label": str, "sticker_value": str,
"headline": str, "context": str, "take": str, "sources": str, "caption": str,
"image_prompt": str, "focus_y": float, "mood": str, "voiceover": str, "template": str, "score": {{}}, "poster": {{}}, "statement": {{}}, "facts_checked": [{{"fact": str, "outlets": [str]}}]}}"""
    try:
        return _call_json(prompt, search=USE_SEARCH)
    except requests.HTTPError as e:
        if USE_SEARCH:  # grounding unavailable on this key/tier: retry on evidence alone
            print(f"[writer] search grounding failed ({e}); using RSS evidence only")
            return _call_json(prompt.replace("You may also use Google Search to confirm facts.", ""))
        raise


VERIFY = """You are a strict fact-checker for a news page. Another editor wrote the post below from the
evidence below. Check EVERY claim: names, numbers, scores, dates, places, who did what, and the voiceover.
A claim is OK only if the evidence (or, for team-sent stories, the 'Trendwala team' note) supports it.
Opinion in the 'take' is fine unless it states a false fact. Flag anything defamatory or that reads as a
quote of a real person when the evidence has no such quote.

EVIDENCE:
{evidence}

POST:
{post}

Return JSON only: {{"ok": true/false, "problems": ["short description of each unsupported or wrong claim"]}}"""


def verify(card, evidence):
    """Second, independent check by the other model. Returns {"ok": bool, "problems": [...], "by": engine}."""
    post = {k: card.get(k) for k in ("headline", "context", "take", "sticker_label", "sticker_value", "score",
                                     "poster", "statement", "voiceover", "sources", "date")}
    prompt = VERIFY.format(evidence=json.dumps(evidence, ensure_ascii=False)[:9000],
                           post=json.dumps(post, ensure_ascii=False))
    writer_engine = LAST_ENGINE
    try:
        if writer_engine == "groq" and not _GEMINI_DOWN:
            try:
                out, by = _json(_gemini(prompt, json_mode=True)), "gemini"
            except Exception as e:
                print(f"[verify] Gemini unavailable ({str(e)[:80]}); checking with Cloudflare")
                out, by = _json(_cloudflare(prompt)), "cloudflare"
        elif writer_engine == "groq":
            out, by = _json(_cloudflare(prompt)), "cloudflare"
        elif writer_engine == "gemini" or _GEMINI_DOWN:
            if not _GROQ_DOWN:
                out, by = _json(_groq(prompt, True)), "groq"
            else:
                out, by = _json(_cloudflare(prompt)), "cloudflare"
        else:
            out, by = _json(_gemini(prompt, json_mode=True)), "gemini"
    except Exception as e:
        print(f"[verify] other model unavailable ({e}); checking with the backup")
        try:
            out, by = _json(_cloudflare(prompt)), "cloudflare"
        except Exception as e2:
            return {"ok": False, "problems": [f"verifier unavailable: {e2}"], "by": None}
    out["ok"] = bool(out.get("ok")) and not out.get("problems")
    out["by"] = by
    return out


FIX = """A fact-checker found problems in this news post. Rewrite ONLY what is needed so every remaining
claim is supported by the evidence: remove or soften unsupported numbers, names, scores or details.
Keep the same JSON fields and style, keep the limits (headline <= 60 chars, context <= 150, take <= 95).
If the core story itself is unsupported, return {{"skip": "reason"}}.

PROBLEMS: {problems}

EVIDENCE:
{evidence}

POST (JSON):
{post}

Return the corrected post as JSON only."""


def fix(card, evidence, problems):
    prompt = FIX.format(problems=json.dumps(problems, ensure_ascii=False),
                        evidence=json.dumps(evidence, ensure_ascii=False)[:9000],
                        post=json.dumps(card, ensure_ascii=False))
    out = _call_json(prompt)
    if "skip" in out:
        return out
    return {**card, **out}
