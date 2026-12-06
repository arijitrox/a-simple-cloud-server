"""Discord DM bot backed by the local Ollama, with tools.

Replaces OpenClaw's Discord channel (removed 2026-12-01). Answers direct
messages from allow-listed user IDs only; everyone else is ignored.
History is per channel and in memory (lost on restart, by design).

Tools the model can call:
  web_search(query)      SearXNG JSON API
  generate_image(prompt) ComfyUI, same SDXL workflow as Open WebUI
  run_python(code)       separate sandbox container, NO network, 30 s CPU, 512 MB

Commands (in a DM): !reset  !model [name]  !think on|off  !tools on|off
"""
import asyncio
import io
import json
import logging
import os
import random
import re
from collections import defaultdict, deque

import aiohttp
import discord

TOKEN = os.environ["DISCORD_BOT_TOKEN"]
ALLOWED = {int(x) for x in os.environ.get("DISCORD_ALLOWED_USERS", "").replace(" ", "").split(",") if x}
OLLAMA = os.environ.get("OLLAMA_URL", "http://ollama:11434")
SEARXNG = os.environ.get("SEARXNG_URL", "http://searxng:8080")
COMFY = os.environ.get("COMFYUI_URL", "http://comfyui:8188")
DEFAULT_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3.8:27b")
HISTORY = int(os.environ.get("HISTORY_MESSAGES", "30"))
NUM_CTX = int(os.environ.get("NUM_CTX", "32768"))
MAX_TOOL_ROUNDS = 6
WORKFLOW = json.load(open(os.path.join(os.path.dirname(__file__), "sdxl_workflow.json")))
SYSTEM = os.environ.get(
    "SYSTEM_PROMPT",
    "You are a helpful assistant on Arijit's home server, chatting over Discord. "
    "You have tools: web_search for anything current or factual you are unsure of "
    "(cite the URLs you used), generate_image to draw pictures, and run_python to "
    "calculate or test code. Use a tool when it helps; otherwise just answer. "
    "Be concise; Discord markdown is fine.",
)

IDENTITY = (
    " Identity: you are Claw, a bot running entirely on Arijit's own server. Your replies come from "
    "the open-weight model `{model}` served locally by Ollama. You are NOT Claude, ChatGPT or Gemini "
    "and no cloud AI is involved; if asked what you are or which model you run, say exactly this."
)

TOOLS = [
    {"type": "function", "function": {
        "name": "web_search", "description": "Search the web via the private SearXNG instance.",
        "parameters": {"type": "object", "required": ["query"],
                       "properties": {"query": {"type": "string", "description": "search query"}}}}},
    {"type": "function", "function": {
        "name": "generate_image", "description": "Generate an image with SDXL and send it to the user.",
        "parameters": {"type": "object", "required": ["prompt"],
                       "properties": {"prompt": {"type": "string", "description": "detailed visual description"}}}}},
    {"type": "function", "function": {
        "name": "run_python", "description": "Run Python 3 code and return stdout/stderr. "
        "No network access, no persistent files, 30 s CPU limit. Print the results you need.",
        "parameters": {"type": "object", "required": ["code"],
                       "properties": {"code": {"type": "string"}}}}},
]

log = logging.getLogger("discord-bot")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

history = defaultdict(lambda: deque(maxlen=HISTORY))
model = defaultdict(lambda: DEFAULT_MODEL)
think = defaultdict(bool)
tools_on = defaultdict(lambda: True)
locks = defaultdict(asyncio.Lock)

intents = discord.Intents.default()
intents.dm_messages = True
client = discord.Client(intents=intents)


# ---------------------------------------------------------------- tools
async def web_search(http, query):
    async with http.get(f"{SEARXNG}/search", params={"q": query, "format": "json"},
                        timeout=aiohttp.ClientTimeout(total=30)) as r:
        d = await r.json()
    res = d.get("results", [])[:6]
    if not res:
        return "No results."
    return "\n\n".join(f"[{i+1}] {x.get('title','')}\n{x.get('url','')}\n{(x.get('content') or '')[:400]}"
                       for i, x in enumerate(res))


async def generate_image(http, prompt, files):
    wf = json.loads(json.dumps(WORKFLOW))
    wf["6"]["inputs"]["text"] = prompt
    wf["3"]["inputs"]["seed"] = random.randint(1, 2**31)
    async with http.post(f"{COMFY}/prompt", json={"prompt": wf}) as r:
        if r.status != 200:
            return f"ComfyUI rejected the job: {(await r.text())[:200]}"
        pid = (await r.json())["prompt_id"]
    for _ in range(300):  # up to 10 min (first image after a restart is slow)
        await asyncio.sleep(2)
        async with http.get(f"{COMFY}/history/{pid}") as r:
            h = (await r.json()).get(pid)
        if not h:
            continue
        if h.get("status", {}).get("status_str") == "error":
            return "Image generation failed in ComfyUI (often GPU out of memory)."
        for out in h.get("outputs", {}).values():
            for img in out.get("images", []):
                async with http.get(f"{COMFY}/view", params={
                        "filename": img["filename"], "subfolder": img.get("subfolder", ""),
                        "type": img.get("type", "output")}) as r:
                    files.append(discord.File(io.BytesIO(await r.read()), filename="image.png"))
                return "Image generated and attached to the reply. Do not describe it at length."
    return "Image generation timed out."


SANDBOX = os.environ.get("SANDBOX_SOCKET", "/sock/run.sock")


async def run_python(code):
    """Send code to the network-less sandbox container (sandbox.py)."""
    try:
        reader, writer = await asyncio.open_unix_connection(SANDBOX)
    except OSError as e:
        return f"Python sandbox unavailable: {e}"
    writer.write(code.encode()); await writer.drain(); writer.write_eof()
    out = await asyncio.wait_for(reader.read(), timeout=60)
    writer.close()
    return out.decode("utf-8", "replace")


async def run_tool(http, name, args, files):
    try:
        if name == "web_search":
            return await web_search(http, args.get("query", ""))
        if name == "generate_image":
            return await generate_image(http, args.get("prompt", ""), files)
        if name == "run_python":
            return await run_python(args.get("code", ""))
        return f"Unknown tool {name}"
    except Exception as e:
        log.exception("tool %s failed", name)
        return f"Tool {name} failed: {e}"


# ---------------------------------------------------------------- chat
async def ollama(http, cid, msgs):
    body = {"model": model[cid], "messages": msgs, "stream": False, "think": think[cid],
            "options": {"num_ctx": NUM_CTX}}
    if tools_on[cid]:
        body["tools"] = TOOLS
    async with http.post(f"{OLLAMA}/api/chat", json=body,
                         timeout=aiohttp.ClientTimeout(total=900)) as r:
        if r.status != 200:
            raise RuntimeError(f"ollama {r.status}: {(await r.text())[:200]}")
        return (await r.json())["message"]


async def answer(cid, status):
    files, used = [], []
    async with aiohttp.ClientSession() as http:
        msgs = [{"role": "system", "content": SYSTEM + IDENTITY.format(model=model[cid])}, *history[cid]]
        for _ in range(MAX_TOOL_ROUNDS):
            m = await ollama(http, cid, msgs)
            calls = m.get("tool_calls") or []
            if not calls:
                text = re.sub(r"<think>.*?</think>", "", m.get("content") or "", flags=re.S).strip()
                return text or ("Here you go." if files else "(empty reply)"), files, used
            msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
            for c in calls:
                fn = c["function"]["name"]; args = c["function"].get("arguments") or {}
                if isinstance(args, str):
                    args = json.loads(args or "{}")
                used.append(fn)
                await status(f"`{fn}` …")
                result = await run_tool(http, fn, args, files)
                msgs.append({"role": "tool", "tool_name": fn, "content": result})
        return "Stopped after too many tool calls.", files, used


def chunks(text, n=1900):
    while text:
        cut = text.rfind("\n", 0, n) if len(text) > n else len(text)
        cut = cut if cut > 0 else n
        yield text[:cut]
        text = text[cut:].lstrip("\n")


@client.event
async def on_ready():
    log.info("logged in as %s; allowed users: %s; model: %s", client.user, ALLOWED, DEFAULT_MODEL)


@client.event
async def on_message(msg: discord.Message):
    if msg.author.bot or not isinstance(msg.channel, discord.DMChannel):
        return
    if msg.author.id not in ALLOWED:
        log.warning("ignored DM from %s (%s)", msg.author, msg.author.id)
        return
    cid, text = msg.channel.id, msg.content.strip()
    if not text:
        return

    if text == "!reset":
        history[cid].clear()
        return await msg.reply("Conversation cleared.")
    if text.startswith("!think"):
        think[cid] = text.endswith("on")
        return await msg.reply(f"Thinking {'on' if think[cid] else 'off'}.")
    if text.startswith("!tools"):
        tools_on[cid] = text.endswith("on")
        return await msg.reply(f"Tools {'on' if tools_on[cid] else 'off'}.")
    if text.startswith("!model"):
        parts = text.split(maxsplit=1)
        if len(parts) == 1:
            return await msg.reply(f"Model: `{model[cid]}`")
        async with aiohttp.ClientSession() as http, http.get(f"{OLLAMA}/api/tags") as r:
            avail = {m["name"] for m in (await r.json())["models"]}
        if parts[1] not in avail:
            return await msg.reply("Unknown model. Available: " + ", ".join(f"`{m}`" for m in sorted(avail)))
        model[cid] = parts[1]
        return await msg.reply(f"Model set to `{model[cid]}`.")

    async with locks[cid]:
        history[cid].append({"role": "user", "content": text})
        status_msg = None

        async def status(s):
            nonlocal status_msg
            try:
                status_msg = await (status_msg.edit(content=s) if status_msg else msg.channel.send(s))
            except discord.HTTPException:
                pass

        try:
            async with msg.channel.typing():
                reply, files, used = await answer(cid, status)
        except Exception as e:
            history[cid].pop()
            log.exception("chat failed")
            return await msg.reply(f"Error: {e}")
        if status_msg:
            try:
                await status_msg.delete()
            except discord.HTTPException:
                pass
        history[cid].append({"role": "assistant", "content": reply})
        parts = list(chunks(reply))
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            kw = {"files": files} if last and files else {}
            await (msg.reply(part, **kw) if i == 0 else msg.channel.send(part, **kw))


if not ALLOWED:
    raise SystemExit("DISCORD_ALLOWED_USERS is empty; refusing to start")
client.run(TOKEN, log_handler=None)
