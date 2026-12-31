# Rebuild ../html/sitemap.xml from the pages that exist: python3 sitemap.py (publish.sh runs it).
# Posts carry their publication date. Other pages carry the date of their last commit, or
# today while they have uncommitted changes. Left out on purpose: tools.html and lab.html
# (robots.txt disallows them), the 404 page and the app privacy pages.
import datetime, pathlib, re, subprocess

HTML = pathlib.Path(__file__).resolve().parent.parent / "html"
BASE = "https://arijitroy.com"
TODAY = datetime.date.today().isoformat()

def changed(rel):
    git = lambda *a: subprocess.run(["git", *a, "--", rel], cwd=HTML, capture_output=True, text=True).stdout.strip()
    return TODAY if git("status", "--porcelain") else (git("log", "-1", "--format=%cs") or TODAY)

posts = []
for f in (HTML / "blog").glob("*.html"):
    if f.name == "index.html":
        continue
    m = re.search(r'<p class="post-meta">([A-Z][a-z]+ \d{1,2}, \d{4})', f.read_text(encoding="utf-8"))
    day = datetime.datetime.strptime(m.group(1), "%B %d, %Y").date().isoformat() if m else changed(f"blog/{f.name}")
    posts.append((day, f"/blog/{f.name}"))
posts.sort(reverse=True)

urls = [("/", changed("index.html")),
        ("/photography.html", changed("photography.html")),
        ("/homelab.html", changed("homelab.html")),
        ("/voice-studio/", changed("voice-studio/index.html")),
        ("/blog/", posts[0][0] if posts else changed("blog/index.html"))]
urls += [(u, d) for d, u in posts]

lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
lines += [f"  <url><loc>{BASE}{u}</loc><lastmod>{d}</lastmod></url>" for u, d in urls]
lines.append("</urlset>")
(HTML / "sitemap.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("sitemap:", len(urls), "urls")
