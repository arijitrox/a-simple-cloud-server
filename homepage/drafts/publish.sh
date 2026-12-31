#!/bin/sh
# rebuild + republish all drafts; index/feed rebuilt from pristine backups
set -e; cd "$(dirname "$0")"
python3 build.py
cp site/blog/*.html ../html/blog/
python3 - <<'PY'
import pathlib
t=pathlib.Path("index.html.bak").read_text(); a='    <ul class="post-list">\n'
pathlib.Path("../html/blog/index.html").write_text(t.replace(a,a+pathlib.Path("index-items.html").read_text(),1))
t=pathlib.Path("feed.xml.bak").read_text(); k=t.index('    <item>')
pathlib.Path("../html/blog/feed.xml").write_text(t[:k]+pathlib.Path("feed-items.xml").read_text()+t[k:])
PY
python3 postnav.py
python3 sitemap.py
# cache-bust site.css / site.js by content hash (Cloudflare caches them 4h)
cd ../html
for a in css/site.css js/site.js js/chat.js; do h=$(md5sum assets/$a | cut -c1-8); grep -rl "/assets/$a" --include=*.html . | xargs sed -i -E "s#/assets/$a(\?v=[0-9a-f]+)?\"#/assets/$a?v=$h\"#g"; done
