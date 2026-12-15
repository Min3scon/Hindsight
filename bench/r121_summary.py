"""Summarise bench/r121_run_ab.sh output: per scenario and side, the best and the median of the
per-process medians (ms), and B/A of both."""
import json
import statistics
import sys

rows = [l.split(" ", 3) for l in open(sys.argv[1]) if l.strip()]
data = {}
for _i, side, _load, js in rows:
    for k, v in json.loads(js).items():
        data.setdefault(k, {"A": [], "B": []})[side].append(statistics.median(v))
print(f"pairs: {len(rows) // 2}")
for k, d in data.items():
    a, b = d["A"], d["B"]
    print(f"{k}: A best {min(a):.4f} median {statistics.median(a):.4f} | B best {min(b):.4f} median "
          f"{statistics.median(b):.4f} | B/A best {min(b) / min(a):.3f} median {statistics.median(b) / statistics.median(a):.3f}")
