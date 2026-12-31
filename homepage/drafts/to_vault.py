# export live blog posts (drafts bodies + hello.html) to the Obsidian vault as Markdown
import json, re, pathlib, sys, difflib
from markdownify import markdownify as md
V = pathlib.Path("/srv/vault/Arijits Notes/03 Work/Homelab/Blogs")
H = pathlib.Path(__file__).resolve().parent.parent
meta = json.load(open(H/"drafts/meta.json"))
meta["hello"] = dict(title="Why I self-host my own AI", kicker="Homelab", desc="What it takes — and what it gives back — to run your own models on your own silicon.", date="2026-07-04")
bodies = {b.name.split("-",1)[1].removesuffix(".body.html"): b.read_text() for b in (H/"drafts").glob("[0-9][0-9]-*.body.html")}
h = (H/"html/blog/hello.html").read_text()
bodies["hello"] = re.sub(r'\s*<nav class="post-nav".*?</nav>', "", h[h.index('<p class="post-meta">'):h.index("  </div>\n</article>")].split("</p>",1)[1], flags=re.S)
write = "--write" in sys.argv; changed = 0
for slug, m in meta.items():
    if slug not in bodies: continue
    body = re.sub(r'<figure class="flow">.*?</figure>', '> [!info] Flowchart on the live page (generated from drafts/*.body.html)', bodies[slug], flags=re.S)
    body = re.sub(r'(<img\b[^>]*?\ssrc=")/', r'\1https://arijitroy.com/', body)   # pictures load from the live site inside Obsidian
    text = re.sub(r"\n{3,}", "\n\n", md(body, heading_style="ATX", bullets="-", code_language="").strip())
    t = m['title'].replace('"','\\"'); d = m['desc'].replace('"','\\"')
    note = f'---\ntitle: "{t}"\ndate: {m["date"]}\nkicker: {m["kicker"]}\ndescription: "{d}"\nurl: https://arijitroy.com/blog/{slug}.html\nslug: {slug}\nstatus: published\ntags: [blog]\n---\n\n# {m["title"]}\n\n{text}\n'
    f = V / f"{m['date']} {re.sub(r'[\\/:*?\"<>|]', '', m['title'])}.md"
    old = f.read_text() if f.exists() else ""
    if old != note:
        changed += 1
        diff = [l for l in difflib.unified_diff(old.splitlines(), note.splitlines(), lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("+++","---")]
        print(f"{'NEW' if not old else 'DIFF'} {f.name}: {len(diff)} lines"); [print("   ", l[:140]) for l in diff[:4]]
        if write: f.write_text(note)
print("changed", changed, "(written)" if write else "(dry run)")
