import sys, pathlib
# usage: fix.py file <<< JSON list of [old,new]
import json
f = pathlib.Path(sys.argv[1]); t = f.read_text()
for old, new in json.load(sys.stdin):
    if old not in t: print("MISS:", old[:70]); continue
    t = t.replace(old, new)
f.write_text(t); print("ok", f)
