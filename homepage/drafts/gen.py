import json, re, sys, os, urllib.request, pathlib
HOST=os.environ.get("OLLAMA_HOST","http://192.168.2.84:11434"); MODEL=sys.argv[1] if len(sys.argv)>1 else "qwen3.8:27b"
style=pathlib.Path("style_sample.txt").read_text()
secs=re.split(r'^=== ', pathlib.Path("facts.txt").read_text(), flags=re.M)[1:]
for s in secs:
    head, body = s.split("\n",1)
    num, slug, kicker, title = [x.strip() for x in head.split("|")]
    out = pathlib.Path(f"{num}-{slug}.body.html")
    if out.exists(): continue
    prompt=f"""Write a personal blog post for Arijit Roy's website, titled "{title}".
Voice: first person, calm, reflective, wry, British spelling, concrete. Arijit validates GPUs at AMD by day and runs an AI homelab at home. Here is a sample of his existing post, match this voice:
---
{style}
---
Use ONLY the facts below. Do not invent numbers, dates, tools, events or feelings that are not given. If a personal detail is needed but not given, write [TODO: ...] instead.
Length 700-1000 words. Open with a hook, not a definition. Explain the technical chain clearly for a technical reader who is not a specialist. End with a short, honest takeaway (no "In conclusion").
Output ONLY HTML body fragments: <p>, <h2>, <ul>/<li>, <code>, <pre><code>. No <html>, no title, no markdown, no code fences around the whole thing. Never use em dashes more than twice in the whole post.

{body}"""
    req={"model":MODEL,"stream":False,"think":False,"messages":[{"role":"user","content":prompt}],
         "options":{"temperature":0.6,"num_ctx":8192,"num_predict":2200}}
    r=urllib.request.urlopen(urllib.request.Request(HOST+"/api/chat",json.dumps(req).encode(),{"Content-Type":"application/json"}),timeout=3600)
    txt=json.load(r)["message"]["content"]
    out.write_text(txt); print("done", out, len(txt.split()), "words", flush=True)
