"""Packs recordings of `dte tui --demo` (made by tools/record.py) and of a first use (tools/first.py) into public/data/tui-{wide,narrow}.json.
usage: python tools/tui.py DIR_WITH_RECORDINGS      Two frames a second; equal rows are stored once."""
import json, sys
from pathlib import Path
src, out = Path(sys.argv[1]), Path(__file__).resolve().parents[1] / "public/data"
TITLES = {"1": "Overview", "2": "Agents", "3": "Tasks", "4": "Usage", "5": "Research", "6": "Metrics", "8": "Team", "s": "First use"}
for name, prefix, keys in (("wide", "w", "s1234568"), ("narrow", "n", "s134")):
    styles, rows, screens = {}, {}, {}
    for k in keys:
        # "s" is a person's first use, recorded by tools/first.py; the others are the demo, and share its minute
        rec, frames, i = json.loads((src / f"cap-{prefix}{k}.json").read_text()), [], 0
        if k == "s": rec = rec["frames"]
        for step in range(1, int(rec[-1][0] * 2) + 1) if k == "s" else range(2, 126):
            while i + 1 < len(rec) and rec[i + 1][0] <= step / 2: i += 1
            f = []
            for row in rec[i][1]:
                enc = []
                for fg, bg, bold, text in row: enc += [styles.setdefault((fg, bg, bold), len(styles)), text]
                f.append(rows.setdefault(json.dumps(enc, ensure_ascii=False), len(rows)))
            frames.append(f)
        # each frame keeps only the rows that changed: [y, row, y, row, ...]
        delta, last = [], [None] * len(frames[0])
        for f in frames:
            delta.append([v for y, r in enumerate(f) if r != last[y] for v in (y, r)]); last = f
        screens[k] = {"title": TITLES[k], "frames": delta}
    doc = {"cols": sum(len(t) for t in json.loads(next(iter(rows)))[1::2]), "lines": len(last), "fps": 2,
           "styles": [list(s) for s in styles], "rows": [json.loads(r) for r in rows], "screens": screens}
    p = out / f"tui-{name}.json"; p.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    print(p.name, doc["cols"], "x", doc["lines"], len(rows), "rows", p.stat().st_size)
