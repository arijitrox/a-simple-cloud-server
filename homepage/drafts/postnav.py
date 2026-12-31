# inject prev/next + back links into every post, ordered by feed.xml pubDate
import re, pathlib, email.utils, html
B = pathlib.Path(__file__).resolve().parent.parent / "html" / "blog"
items = re.findall(r"<item>\s*<title>(.*?)</title>\s*<link>https://arijitroy\.com/blog/(.*?)</link>.*?<pubDate>(.*?)</pubDate>", (B/"feed.xml").read_text(), re.S)
# the feed lists newest first; reversing it before the (stable) sort makes posts that share a day
# follow each other in the same order as on the blog index
posts = sorted(reversed(items), key=lambda x: email.utils.parsedate_to_datetime(x[2]))
for i, (title, fn, _) in enumerate(posts):
    f = B / fn
    if not f.exists(): continue
    prev = posts[i-1] if i > 0 else None; nxt = posts[i+1] if i+1 < len(posts) else None
    cell = lambda p, cls, lab: f'<a class="{cls}" href="/blog/{p[1]}"><span>{lab}</span>{p[0]}</a>' if p else f'<span class="{cls}"></span>'
    nav = ('<nav class="post-nav" aria-label="More posts">' + cell(prev, "pn-prev", "← Previous") +
           '<a class="pn-all" href="/blog/">All posts</a>' + cell(nxt, "pn-next", "Next →") + '</nav>\n')
    t = re.sub(r'[ \t]*<nav class="post-nav".*?</nav>\n', '', f.read_text(), flags=re.S)
    t = re.sub(r'(\n[ \t]*)+\n  </div>\n</article>', '\n  </div>\n</article>', t)
    t = t.replace("  </div>\n</article>", "    " + nav + "  </div>\n</article>", 1)
    f.write_text(t)
print("nav on", len(posts))
