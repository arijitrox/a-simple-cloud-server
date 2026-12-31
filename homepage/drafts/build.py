# Build full pages from reviewed bodies: python3 build.py  -> site/blog/*.html, index-items.html, feed-items.xml
import re, json, pathlib, datetime, email.utils
tpl = pathlib.Path("../html/blog/hello.html").read_text()
head_end = tpl.index('<article'); foot_start = tpl.index('</article>')
meta = json.loads(pathlib.Path("meta.json").read_text())   # slug -> {title,kicker,desc,date YYYY-MM-DD}
out = pathlib.Path("site/blog"); out.mkdir(parents=True, exist_ok=True)
idx, feed = [], []
for b in sorted(pathlib.Path(".").glob("[0-9][0-9]-*.body.html")):
    slug = b.name.split("-",1)[1].removesuffix(".body.html"); m = meta[slug]
    d = datetime.date.fromisoformat(m["date"]); nice = d.strftime("%B %-d, %Y")
    top = tpl[:head_end]
    top = re.sub(r"<title>.*?</title>", f"<title>{m['title']} — Arijit Roy</title>", top)
    top = re.sub(r'(<meta name="description" content=")[^"]*', lambda x: x.group(1)+m["desc"], top)
    top = re.sub(r'(<meta property="og:title" content=")[^"]*', lambda x: x.group(1)+m["title"].replace('"', "&quot;"), top)
    top = re.sub(r'(<meta property="og:description" content=")[^"]*', lambda x: x.group(1)+m["desc"], top)
    if m.get("image"):   # optional share picture for this post; the others keep the template's
        top = re.sub(r'(<meta property="og:image" content=")[^"]*', lambda x: x.group(1)+m["image"], top)
    top = top.replace("/blog/hello.html", f"/blog/{slug}.html")
    body = b.read_text().strip()
    art = f'''<article class="prose" style="padding: 3.5rem 0">
  <div class="wrap-text">
    <p class="kicker">{m['kicker']}</p>
    <h1>{m['title']}</h1>
    <p class="post-meta">{nice} · Arijit Roy</p>

{body}
  </div>
'''
    (out/f"{slug}.html").write_text(top + art + tpl[foot_start:])
    url = f"https://arijitroy.com/blog/{slug}.html"
    idx.append((d, f'''      <li>
        <a href="/blog/{slug}.html">
          <span>
            <span class="post-title">{m['title']}</span>
            <p>{m['desc']}</p>
          </span>
          <span class="post-date">{nice}</span>
        </a>
      </li>'''))
    pub = email.utils.format_datetime(datetime.datetime(d.year,d.month,d.day,12,tzinfo=datetime.timezone.utc))
    feed.append((d, f'''    <item>
      <title>{m['title']}</title>
      <link>{url}</link>
      <guid>{url}</guid>
      <pubDate>{pub}</pubDate>
      <description>{m['desc']}</description>
    </item>'''))
for name, items in (("index-items.html", idx), ("feed-items.xml", feed)):
    pathlib.Path(name).write_text("\n".join(x for _, x in sorted(items, reverse=True)) + "\n")
print("built", len(idx))
