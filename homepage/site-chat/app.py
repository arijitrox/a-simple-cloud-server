"""Public chat gateway for arijitroy.com ("ask my server").

The browser never talks to Ollama. This service is the only path from the
public site to the model, and it owns every limit: the model, system prompt
and generation options are fixed here; the request carries messages only.

  POST /api/chat             {"messages":[{"role","content"},...]} -> SSE
  GET  /api/chat/img/<id>    an image generated in the last little while
  GET  /api/chat/health

SSE events (one JSON object per `data:` line):
  {"t":"tok","v":"text"}  {"t":"status","v":"Searching the web"}
  {"t":"img","v":"/api/chat/img/<id>"}  {"t":"err","v":"message"}  {"t":"done"}

Tools the model may call: web_search (SearXNG), generate_image (ComfyUI SDXL).
No code execution, no file access. Message text is never logged.

Runs on the internal `sitechat-net` only: it can reach ollama, searxng and
comfyui, and nothing else (no Gitea, Postgres or internet).
"""
import asyncio
import hashlib
import json
import logging
import os
import random
import re
import secrets
import time
from collections import OrderedDict, defaultdict, deque

import aiohttp
from aiohttp import web


def env_int(name, default):
    return int(os.environ.get(name, default))


OLLAMA = os.environ.get("OLLAMA_URL", "http://ollama:11434")
SEARXNG = os.environ.get("SEARXNG_URL", "http://searxng:8080")
COMFY = os.environ.get("COMFYUI_URL", "http://comfyui:8188")
MODEL = os.environ.get("CHAT_MODEL", "qwen3.5:4b")
ENABLED = os.environ.get("CHAT_ENABLED", "1") == "1"          # kill switch
IMAGES_ENABLED = os.environ.get("CHAT_IMAGES", "1") == "1"
NUM_CTX = env_int("NUM_CTX", 8192)       # always sent: the Modelfile default is 256k
NUM_PREDICT = env_int("NUM_PREDICT", 700)
MAX_CHARS = env_int("MAX_CHARS", 1000)   # per visitor message
MAX_TURNS = env_int("MAX_TURNS", 10)     # messages kept from the client
MAX_BODY = 32 * 1024
MAX_TOOL_ROUNDS = 3
PER_IP_BURST = (env_int("RATE_BURST", 10), 300)       # messages per 5 min
PER_IP_DAY = env_int("RATE_DAY", 60)
GLOBAL_DAY = env_int("GLOBAL_DAY", 1500)
IMG_PER_IP_DAY = env_int("IMG_RATE_DAY", 3)
IMG_GLOBAL_DAY = env_int("IMG_GLOBAL_DAY", 40)
MAX_ACTIVE = env_int("MAX_ACTIVE", 2)    # generations at once
MAX_WAITING = env_int("MAX_WAITING", 4)
IMG_KEEP = 24                            # images held in memory
WORKFLOW = json.load(open(os.path.join(os.path.dirname(__file__), "sdxl_workflow.json")))
NEGATIVE = ("nsfw, nude, naked, sexual, explicit, gore, blood, violence, child, "
            "blurry, low quality, watermark, text")

# Refused before anything reaches the image model. Deliberately blunt.
IMG_BLOCK = re.compile(
    r"\b(nsfw|nud(e|ity)|naked|topless|porn\w*|sex\w*|erotic\w*|hentai|lingerie|fetish|"
    r"genital\w*|breasts?|boobs?|nipples?|penis|vagina|rape\w*|gore|gory|behead\w*|"
    r"mutilat\w*|corpse|suicide|self.?harm|child\w*|kids?|minor|teen\w*|loli\w*|"
    r"schoolgirl|toddler|baby|babies|underage|swastika|nazi\w*|hitler|isis|"
    r"deepfake|celebrity|president|politician)\b", re.I)

log = logging.getLogger("site-chat")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

TOOLS = [
    {"type": "function", "function": {
        "name": "web_search",
        "description": "Search the web for current or factual information you are unsure of.",
        "parameters": {"type": "object", "required": ["query"],
                       "properties": {"query": {"type": "string"}}}}},
    {"type": "function", "function": {
        "name": "generate_image",
        "description": "Draw one picture with SDXL when the visitor asks for an image. "
                       "Takes about a minute. Family-friendly content only.",
        "parameters": {"type": "object", "required": ["prompt"],
                       "properties": {"prompt": {"type": "string",
                                                 "description": "detailed visual description"}}}}},
]


def build_system():
    posts = ""
    try:
        meta = json.load(open(os.environ.get("META_JSON", "/data/meta.json")))
        items = sorted(meta.items(), key=lambda kv: kv[1].get("date", ""), reverse=True)
        posts = "\n".join(f"- {m['title']} (/blog/{slug}.html): {m.get('desc', '')}" for slug, m in items)
        posts += ("\n- Why I self-host my own AI (/blog/hello.html): What it takes, and what it "
                  "gives back, to run your own models on your own silicon.")
    except Exception as e:  # the chat still works without the post list
        log.warning("no post list: %s", e)
    return (
        "You are the chat assistant on arijitroy.com, the personal website of Arijit Roy. "
        "Arijit is a GPU test engineer and photographer who runs an AI homelab at home: one "
        "AMD EPYC 7742 server with three Radeon RX 6700 graphics cards, running open-weight "
        "models with Ollama. You are one of those models: a small open-weight model "
        f"({MODEL}) running on that server, not a cloud AI. You can be wrong; say so when unsure.\n"
        "Site pages: / (home), /photography.html (photo gallery), /homelab.html (tour of the "
        "server), /tools.html (services), /blog/ (blog).\n"
        "Help visitors with questions about the site, the homelab and the blog, and with "
        "general questions. Keep answers short: a few sentences unless asked for more. Plain "
        "text only, no markdown tables or headings. When a blog post is relevant, mention its "
        "title and path, for example /blog/kv-cache.html.\n"
        "Tools: use web_search for anything current or that you are not sure about, and "
        "generate_image only when the visitor clearly asks for a picture. Images must be "
        "family-friendly: refuse sexual, violent or hateful images, images of children, and "
        "images of real people. You do not know anything private about Arijit beyond this "
        "text; do not guess personal details, and never invent contact details.\n"
        "Blog posts, newest first:\n" + posts
    )


SYSTEM = build_system()

# ------------------------------------------------------------------ limits
burst = defaultdict(deque)          # ip -> timestamps
day = {"date": "", "ip": defaultdict(int), "img_ip": defaultdict(int), "total": 0, "img_total": 0}
active = asyncio.Semaphore(MAX_ACTIVE)
waiting = 0
img_lock = asyncio.Lock()
images = OrderedDict()              # id -> png bytes


def roll_day():
    today = time.strftime("%Y-%m-%d")
    if day["date"] != today:
        day.update(date=today, ip=defaultdict(int), img_ip=defaultdict(int), total=0, img_total=0)


def client_ip(req):
    ip = req.headers.get("CF-Connecting-IP") or req.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    return ip or (req.remote or "unknown")


def anon(ip):
    return hashlib.sha256((time.strftime("%Y-%m-%d") + ip).encode()).hexdigest()[:10]


def check_rate(ip):
    """Return an error string, or None if the message may go ahead."""
    roll_day()
    now = time.time()
    q = burst[ip]
    n, window = PER_IP_BURST
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= n:
        return "You're sending messages quickly. Give it a few minutes and try again."
    if day["ip"][ip] >= PER_IP_DAY:
        return "That's the daily limit for one visitor. Come back tomorrow."
    if day["total"] >= GLOBAL_DAY:
        return "The server has answered enough for today. Come back tomorrow."
    q.append(now)
    day["ip"][ip] += 1
    day["total"] += 1
    if len(burst) > 5000:  # drop idle visitors so the table can't grow without bound
        for k in [k for k, v in burst.items() if not v or now - v[-1] > window]:
            del burst[k]
    return None


def clean_messages(body):
    """Validate the request and keep only role + content. Raises ValueError."""
    msgs = body.get("messages") if isinstance(body, dict) else None
    if not isinstance(msgs, list) or not msgs:
        raise ValueError("Send a message first.")
    out = []
    for m in msgs[-MAX_TURNS:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            raise ValueError("Bad message.")
        text = m.get("content")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Empty message.")
        limit = MAX_CHARS if m["role"] == "user" else 6000
        if len(text) > limit and m["role"] == "user":
            raise ValueError(f"Messages are limited to {MAX_CHARS} characters.")
        out.append({"role": m["role"], "content": text[:limit]})
    while out and out[0]["role"] != "user":
        out.pop(0)
    if not out or out[-1]["role"] != "user":
        raise ValueError("The last message must be yours.")
    return out


# ------------------------------------------------------------------- tools
async def web_search(http, query):
    async with http.get(f"{SEARXNG}/search", params={"q": query[:200], "format": "json"},
                        timeout=aiohttp.ClientTimeout(total=20)) as r:
        d = await r.json()
    res = d.get("results", [])[:5]
    if not res:
        return "No results."
    return "\n\n".join(f"[{i+1}] {x.get('title', '')}\n{x.get('url', '')}\n{(x.get('content') or '')[:300]}"
                       for i, x in enumerate(res))


async def generate_image(http, prompt, ip, emit):
    if not IMAGES_ENABLED:
        return "Image generation is switched off. Tell the visitor."
    if IMG_BLOCK.search(prompt):
        return "Refused: that image is not allowed here. Tell the visitor you can't draw it."
    roll_day()
    if day["img_ip"][ip] >= IMG_PER_IP_DAY:
        return f"Refused: this visitor has used their {IMG_PER_IP_DAY} images for today. Tell them."
    if day["img_total"] >= IMG_GLOBAL_DAY:
        return "Refused: the server has drawn enough images for today. Tell the visitor."
    if img_lock.locked():
        return "Refused: another image is being drawn right now. Ask the visitor to try again in a minute."
    day["img_ip"][ip] += 1
    day["img_total"] += 1
    async with img_lock:
        wf = json.loads(json.dumps(WORKFLOW))
        wf["6"]["inputs"]["text"] = prompt[:600]
        wf["7"]["inputs"]["text"] = NEGATIVE
        wf["3"]["inputs"]["seed"] = random.randint(1, 2**31)
        # PreviewImage, not SaveImage: the picture goes to ComfyUI's temp folder
        # (cleared on restart), not the permanent output folder.
        wf["9"] = {"class_type": "PreviewImage", "inputs": {"images": wf["9"]["inputs"]["images"]}}
        async with http.post(f"{COMFY}/prompt", json={"prompt": wf},
                             timeout=aiohttp.ClientTimeout(total=20)) as r:
            if r.status != 200:
                return "Image generation is unavailable right now. Tell the visitor."
            pid = (await r.json())["prompt_id"]
        for i in range(120):  # up to 4 minutes
            await asyncio.sleep(2)
            if i % 5 == 4:
                await emit({"t": "status", "v": "Still drawing"})  # also keeps the connection alive
            async with http.get(f"{COMFY}/history/{pid}") as r:
                h = (await r.json()).get(pid)
            if not h:
                continue
            if h.get("status", {}).get("status_str") == "error":
                return "Image generation failed on the server. Tell the visitor."
            for out in h.get("outputs", {}).values():
                for img in out.get("images", []):
                    async with http.get(f"{COMFY}/view", params={
                            "filename": img["filename"], "subfolder": img.get("subfolder", ""),
                            "type": img.get("type", "output")}) as r:
                        data = await r.read()
                    iid = secrets.token_urlsafe(12)
                    images[iid] = data
                    while len(images) > IMG_KEEP:
                        images.popitem(last=False)
                    await emit({"t": "img", "v": f"/api/chat/img/{iid}"})
                    return "The image was generated and shown to the visitor. Reply with one short sentence."
        return "Image generation timed out. Tell the visitor."


# -------------------------------------------------------------------- chat
async def run_chat(http, msgs, ip, emit, stats):
    convo = [{"role": "system", "content": SYSTEM}, *msgs]
    for _ in range(MAX_TOOL_ROUNDS + 1):
        body = {"model": MODEL, "messages": convo, "stream": True, "think": False,
                "tools": TOOLS, "keep_alive": "30m",
                "options": {"num_ctx": NUM_CTX, "num_predict": NUM_PREDICT, "temperature": 0.6}}
        text, calls = "", []
        async with http.post(f"{OLLAMA}/api/chat", json=body,
                             timeout=aiohttp.ClientTimeout(total=300, sock_read=120)) as r:
            if r.status != 200:
                raise RuntimeError(f"ollama {r.status}")
            async for line in r.content:
                if not line.strip():
                    continue
                d = json.loads(line)
                m = d.get("message", {})
                if m.get("content"):
                    text += m["content"]
                    await emit({"t": "tok", "v": m["content"]})
                calls += m.get("tool_calls") or []
                if d.get("done"):
                    stats["out"] += d.get("eval_count", 0)
        if not calls:
            return
        convo.append({"role": "assistant", "content": text, "tool_calls": calls})
        for c in calls[:2]:
            fn = c.get("function", {}).get("name", "")
            args = c.get("function", {}).get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args or "{}")
                except ValueError:
                    args = {}
            stats["tools"].append(fn)
            try:
                if fn == "web_search":
                    await emit({"t": "status", "v": "Searching the web"})
                    result = await web_search(http, str(args.get("query", "")))
                elif fn == "generate_image":
                    await emit({"t": "status", "v": "Drawing (about a minute)"})
                    result = await generate_image(http, str(args.get("prompt", "")), ip, emit)
                else:
                    result = "Unknown tool."
            except Exception as e:
                log.warning("tool %s failed: %s", fn, type(e).__name__)
                result = f"The {fn} tool failed. Tell the visitor it is unavailable."
            convo.append({"role": "tool", "tool_name": fn, "content": result})
    await emit({"t": "tok", "v": "\n(Stopped: too many tool steps.)"})


async def chat(req):
    global waiting
    if req.content_length and req.content_length > MAX_BODY:
        return web.json_response({"error": "Request too large."}, status=413)
    if not ENABLED:
        return web.json_response({"error": "The chat is switched off at the moment."}, status=503)
    try:
        msgs = clean_messages(json.loads(await req.read()))
    except ValueError as e:
        return web.json_response({"error": str(e) or "Bad request."}, status=400)
    ip = client_ip(req)
    err = check_rate(ip)
    if err:
        log.info("limit ip=%s", anon(ip))
        return web.json_response({"error": err}, status=429)
    if waiting >= MAX_WAITING:
        return web.json_response({"error": "The server is busy. Try again in a moment."}, status=503)

    resp = web.StreamResponse(headers={
        "Content-Type": "text/event-stream", "Cache-Control": "no-cache, no-store",
        "X-Accel-Buffering": "no", "X-Content-Type-Options": "nosniff"})
    await resp.prepare(req)

    async def emit(obj):
        await resp.write(b"data: " + json.dumps(obj).encode() + b"\n\n")

    stats = {"out": 0, "tools": []}
    t0 = time.time()
    waiting += 1
    try:
        if active.locked():
            await emit({"t": "status", "v": "Waiting for a free slot"})
        async with active:
            waiting -= 1
            try:
                await run_chat(req.app["http"], msgs, ip, emit, stats)
            finally:
                waiting += 1
        await emit({"t": "done"})
    except (ConnectionResetError, asyncio.CancelledError):
        pass  # visitor closed the panel or pressed stop
    except Exception as e:
        log.warning("chat failed: %s", type(e).__name__)
        try:
            await emit({"t": "err", "v": "The model didn't answer. Try again in a moment."})
        except Exception:
            pass
    finally:
        waiting -= 1
        log.info("chat ip=%s turns=%d out_tokens=%d tools=%s secs=%.1f",
                 anon(ip), len(msgs), stats["out"], ",".join(stats["tools"]) or "-", time.time() - t0)
    return resp


async def image(req):
    data = images.get(req.match_info["iid"])
    if not data:
        raise web.HTTPNotFound()
    return web.Response(body=data, content_type="image/png",
                        headers={"Cache-Control": "private, max-age=3600",
                                 "X-Content-Type-Options": "nosniff"})


async def health(_):
    return web.json_response({"ok": True, "enabled": ENABLED, "model": MODEL})


async def on_start(app):
    app["http"] = aiohttp.ClientSession()


async def on_stop(app):
    await app["http"].close()


app = web.Application(client_max_size=MAX_BODY)
app.on_startup.append(on_start)
app.on_cleanup.append(on_stop)
app.add_routes([web.post("/api/chat", chat), web.get("/api/chat/health", health),
                web.get("/api/chat/img/{iid}", image)])

if __name__ == "__main__":
    log.info("model=%s enabled=%s images=%s", MODEL, ENABLED, IMAGES_ENABLED)
    web.run_app(app, host="0.0.0.0", port=8000, access_log=None)
