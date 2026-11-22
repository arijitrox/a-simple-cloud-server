#!/usr/bin/env python3
"""Move uncategorised Flickr downloads (site-assets/flickr/more) into category dirs
using a {photo_id: category} JSON (from the qwen3-vl classifier). 'other' stays in more/."""
import json, sys, shutil
from pathlib import Path
SRC = Path(__file__).resolve().parent.parent / "homepage" / "site-assets" / "flickr"
classes = json.loads(Path(sys.argv[1]).read_text())
moved = 0
for pid, cat in classes.items():
    if cat == "other": continue
    for ext in (".jpg", ".title.txt"):
        f = SRC / "more" / f"{pid}{ext}"
        if f.exists():
            (SRC / cat).mkdir(exist_ok=True); shutil.move(f, SRC / cat / f.name); moved += ext == ".jpg"
print("moved", moved)
