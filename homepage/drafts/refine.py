#!/usr/bin/env python3
"""Refine every blog body with qwen3.8:27b, thinking ON (binary on this arch).

Two passes per post: (1) revise language/flow/structure, (2) fact-check the
revision against the original and repair it. Output goes to refined/ — never
to drafts/ (build.py publishes every NN-*.body.html there). Resumable: posts
with an existing refined/<name> are skipped. Automatic guards write
refined/REPORT.tsv so only flagged posts need a human read.

Run: nohup python3 refine.py > refined/run.log 2>&1 &
"""
import json, pathlib, re, subprocess, sys, time, urllib.request

M = "qwen3.8:27b"
URL = "http://localhost:11434/api/chat"
OUT = pathlib.Path("refined"); OUT.mkdir(exist_ok=True)

STYLE_T = """You are the editor of Arijit Roy's personal homelab blog. Arijit is a GPU
validation engineer who runs a home AI server. Voice: first person, calm, plain,
specific, British spelling, short paragraphs, dry rather than excited.

Hard rules:
- Keep EVERY fact, number, date, version, temperature, model name and link exactly.
  Do not add any fact, number, tool, event, person, place, time of day, feeling or
  scene that is not in the original. Do not add promises like "I now monitor".
- Do not add hostnames, IP addresses, usernames, passwords or security settings.
- Do not mention unreleased hardware, codenames or criticise any vendor.
- NEVER open with who the author is or what his job is. Remove sentences that
  introduce his job, employer (AMD) or "I validate/test GPUs for a living" style
  self-description{jobnote}. The reader already knows who he is.
  Hardware names are NOT job mentions: keep "AMD EPYC 7742", "Radeon RX 6700" etc.
- Open with a hook taken from the post's own facts: the failure, the number, the
  surprising result or the question the post answers. Every post must open
  differently; no stock openers ("There is a certain irony", "Looking back",
  "As someone who", "When I first", "In the world of").
- Keep every <a href="..."> link with the same href. Keep <code> spans verbatim.
- Keep every [[BLOCKn]] placeholder exactly once, in a sensible position (it is a diagram).
- Output raw HTML body only, using <p>, <h2>, <ul>, <ol>, <li>, <a>, <code>, <pre>,
  <strong>, <em>. No <h1>, no title, no markdown, no commentary before or after."""

def style(name):
    note = ("; in this origin-story post one short sentence about his job may stay, "
            "but not in the first paragraph") if "day-one" in name else ""
    return STYLE_T.replace("{jobnote}", note)


ARRANGE = {"hello": """This post is titled "Why I self-host my own AI". Restructure it
so the REASONS come first: open with the strongest reason (privacy: conversations
never leave the building), then the second (learning how the pieces fit by running
real infrastructure), then briefly what the setup is and how it serves those reasons,
then the honest trade-offs, then the closing line. Use a few short <h2> headings.
"""}

REVISE = """{arrange}Revise this blog post body. Goals: clearer and tighter sentences, better
flow between paragraphs, remove filler and clichés ("in conclusion", "a specific
kind of", "it's worth noting", "delve", "journey", "game-changer"), vary sentence
openings, make headings short and in sentence case, and make the opening paragraph
state what happened and why it matters. Keep roughly the same length (within 15%).

ORIGINAL:
{body}"""

CHECK = """Compare the REVISION against the ORIGINAL. Fix the REVISION so that it
(a) contains no fact, number, claim, event or detail absent from the ORIGINAL,
(b) drops nothing important from the ORIGINAL (removing the author's job or
employer self-introduction is REQUIRED, not a loss), (c) keeps every link href and
<code> span, and (d) follows the style rules. Output the corrected REVISION as
raw HTML only.

ORIGINAL:
{body}

REVISION:
{rev}"""


def chat(prompt, name, n=12000):
    req = {"model": M, "stream": False, "think": True,
           "messages": [{"role": "system", "content": style(name)},
                        {"role": "user", "content": prompt}],
           "options": {"temperature": 0.4, "num_ctx": 24576, "num_predict": n},
           "keep_alive": "30m"}
    r = urllib.request.Request(URL, json.dumps(req).encode(),
                               {"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=3600) as f:
        d = json.load(f)
    return d["message"]["content"].strip()


def clean(t):
    t = re.sub(r"^```(?:html)?\s*|\s*```$", "", t.strip())
    return t.strip() + "\n"


def nums(t):
    return set(re.findall(r"\d+(?:[.,]\d+)?", re.sub(r"<[^>]+>", " ", t)))


def guards(orig, new, path):
    flags = []
    ho = sorted(re.findall(r'href="([^"]+)"', orig)); hn = sorted(re.findall(r'href="([^"]+)"', new))
    if ho != hn: flags.append(f"links {len(ho)}->{len(hn)}")
    co = sorted(re.findall(r"<code>(.*?)</code>", orig, re.S)); cn = sorted(re.findall(r"<code>(.*?)</code>", new, re.S))
    if co != cn: flags.append("code-changed")
    added = nums(new) - nums(orig); lost = nums(orig) - nums(new)
    if added: flags.append("new-numbers:" + ",".join(sorted(added)[:8]))
    if lost: flags.append("lost-numbers:" + ",".join(sorted(lost)[:8]))
    lo, ln = len(orig.split()), len(new.split())
    if not 0.8 <= ln / lo <= 1.2: flags.append(f"length {lo}->{ln}")
    nopre = re.sub(r"<pre>.*?</pre>", "", new, flags=re.S)
    if re.search(r"<h1|```|\*\*|^#", nopre, re.M): flags.append("format")
    if re.search(r"\bAMD\b(?! ?(EPYC|Radeon|Instinct|GPU))|for a living|by day|validat", new, re.I) and "day-one" not in path.name: flags.append("job-intro-left")
    first = re.sub(r"<[^>]+>", "", new.split("</p>")[0])
    if re.search(r"\bAMD\b(?! ?(EPYC|Radeon|Instinct|GPU))|for a living|by day|validat|engineer", first, re.I): flags.append("job-in-opening")
    def lint(f):
        out = subprocess.run(["sh", "lint.sh", str(f)], capture_output=True, text=True).stdout
        return {m.split(":")[-1].lower() for m in out.split()}
    tmp = OUT / ("_orig_" + path.name); tmp.write_text(orig)
    newlint = lint(path) - lint(tmp); tmp.unlink()
    if newlint: flags.append("lint-new:" + ",".join(sorted(newlint))[:200])
    return flags



COOL_START = 75  # C: wait until every GPU is below this before each request


def maxj():
    m = 0
    for f in pathlib.Path("/sys/class/drm").glob("card*/device/hwmon/hwmon*/temp2_input"):
        m = max(m, int(f.read_text()) // 1000)
    return m


def wait_cool():
    while maxj() >= COOL_START:
        time.sleep(10)


def split_chunks(html, limit=380):
    """Split at <h2> boundaries, merging small sections up to ~limit words."""
    secs = [s for s in re.split(r"(?=<h2\b)", html) if s.strip()]
    out, cur = [], ""
    for s in secs:
        if cur and len((cur + s).split()) > limit:
            out.append(cur); cur = s
        else:
            cur += s
    if cur: out.append(cur)
    return out


posts = [pathlib.Path("hello.src.html")] + sorted(pathlib.Path(".").glob("[0-9][0-9]-*.body.html"))
if len(sys.argv) > 1: posts = [p for p in posts if any(a in p.name for a in sys.argv[1:])]
for p in posts:
    dst = OUT / p.name
    if dst.exists():
        continue
    orig = p.read_text(); t0 = time.time()
    # Inline SVG/figures blow the output budget and must stay byte-identical:
    # swap them for placeholders the model keeps, restore afterwards.
    blocks = []
    def stash(m):
        blocks.append(m.group(0)); return f"<p>[[BLOCK{len(blocks)-1}]]</p>"
    work = re.sub(r"<figure\b.*?</figure>|<svg\b.*?</svg>", stash, orig, flags=re.S)
    try:
        chunks = split_chunks(work)
        pdir = OUT / ".parts" / p.name; pdir.mkdir(parents=True, exist_ok=True)
        outs = []
        for i, ch in enumerate(chunks):
            part = pdir / f"{i:02d}.html"
            if not part.exists():
                pos = ("This is the ONLY part of the post." if len(chunks) == 1 else
                       f"This is part {i+1} of {len(chunks)} of one post. "
                       + ("It is the opening: it must start with the hook. " if i == 0 else "It is NOT the opening: do not add an introduction or hook. ")
                       + ("It is the final part. " if i == len(chunks) - 1 else "Do not add a conclusion or summary. "))
                arrange = next((v for k, v in ARRANGE.items() if k in p.name), "")
                wait_cool()
                r = clean(chat(pos + "\n\n" + REVISE.format(body=ch, arrange=arrange), p.name))
                wait_cool()
                r = clean(chat(pos + "\n\n" + CHECK.format(body=ch, rev=r), p.name))
                part.write_text(r)
            outs.append(part.read_text().strip())
        rev = "\n\n".join(outs) + "\n"
        missing = [i for i in range(len(blocks)) if f"[[BLOCK{i}]]" not in rev]
        for i, b in enumerate(blocks):
            rev = re.sub(rf"<p>\s*\[\[BLOCK{i}\]\]\s*</p>|\[\[BLOCK{i}\]\]", lambda _m, b=b: b, rev, count=1)
    except Exception as e:
        print(f"{p.name}\tERROR {e}", flush=True); continue
    dst.write_text(rev)
    flags = guards(orig, rev, dst)
    if missing: flags.append(f"blocks-dropped:{missing}")
    line = f"{p.name}\t{int(time.time()-t0)}s\t{'OK' if not flags else '; '.join(flags)}"
    with open(OUT / "REPORT.tsv", "a") as f: f.write(line + "\n")
    print(line, flush=True)
print("DONE", flush=True)
