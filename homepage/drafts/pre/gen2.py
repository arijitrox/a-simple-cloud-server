import json, sys, os, pathlib, urllib.request
H=os.environ.get("OLLAMA_HOST","http://192.168.2.84:11434")+"/api/chat"; M="qwen3.8:27b"
style=pathlib.Path("../style_sample.txt").read_text()
RULES="""RULES (strict):
1. Use ONLY facts in SOURCE. Never invent numbers, dates, tools, commands, events, quotes, people (family, colleagues), places (living room, office, basement, coffee), times of day or feelings.
2. Never claim Arijit did, monitors or changed something unless SOURCE says so. If unsure, leave it out.
3. Never output IP addresses, hostnames, IDs, file paths to credentials, or anything shown as <IP>, <ID>, <email>, <tunnel>, <REDACTED>.
4. His day job: at most one mention, only "I test GPUs at AMD". Never criticise AMD or any vendor.
5. Do not open with "There is a specific kind of" or similar. No "In conclusion". At most two em dashes in the whole post.
6. Output ONLY HTML fragments: <p>, <h2>, <ul>/<li>, <code>, <pre><code>. No markdown, no title."""
def chat(p, n):
    r={"model":M,"stream":False,"think":False,"messages":[{"role":"user","content":p}],"options":{"temperature":0.5,"num_ctx":16384,"num_predict":n}}
    return json.load(urllib.request.urlopen(urllib.request.Request(H,json.dumps(r).encode(),{"Content-Type":"application/json"}),timeout=7200))["message"]["content"].strip()
for line in pathlib.Path("posts.tsv").read_text().splitlines():
    num,slug,kick,title,date,desc=line.split("\t"); out=pathlib.Path(f"../{num}-{slug}.body.html")
    if out.exists(): continue
    src=pathlib.Path(f"src/{num}-{slug}.txt").read_text()
    d=chat(f"""Write a personal blog post for Arijit Roy's website titled "{title}" ({desc}).
Voice: first person, calm, wry, British spelling, concrete, for a technical reader who is not a specialist. Match this sample's voice:
---
{style}
---
{RULES}
Length 600-900 words. Hook first. End with a short honest takeaway.

SOURCE (his own notes and git history):
{src}""", 2200)
    c=chat(f"""You are a strict fact-checker. Below are SOURCE notes and a DRAFT blog post.
Check every sentence of DRAFT against SOURCE and the RULES. Delete or rewrite any sentence that is not supported by SOURCE or breaks a rule. Keep the rest unchanged.
{RULES}
Output ONLY the corrected HTML of the full post.

SOURCE:
{src}

DRAFT:
{d}""", 2400)
    out.write_text(c); print("done",num,slug,len(d.split()),"->",len(c.split()),flush=True)
