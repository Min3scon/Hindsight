"""mv5_pl.py N S: both trees in turn, five times; the middle one of each."""
import os, re, subprocess, sys, statistics as st
here = os.path.dirname(os.path.abspath(__file__)); T = {"base": ("HS_BASE", "HS_BASE_ENG"), "new": ("HS_W", "HS_ENG")}; got = {"base": [], "new": []}
for i in range(5):
    for k, (w, e) in T.items():
        t, en = os.environ[w], os.environ[e]
        env = dict(os.environ, HS_W=t, PYTHONPATH=t + os.pathsep + en, HS_N=sys.argv[1], HS_S=sys.argv[2])
        p = subprocess.run([sys.executable, here + "/mv5_price.py"], env=env, cwd=t, capture_output=True, text=True, errors="replace")
        m = re.search(r"^RESULT .*tick ([\d.]+) jump ([\d.]+) note ([\d.]+) (\w+)", p.stdout, re.M)
        if not m: print("RESULT NONE", (p.stdout + p.stderr)[-700:], flush=True); continue
        got[k].append([float(m[j]) for j in (1, 2, 3)]); print(k, m[0], flush=True)
b, n = ([st.median(c) for c in zip(*got[k])] for k in ("base", "new"))
print("RESULT", sys.argv[1:], "tick %.4f to %.4f (+%.4f ms), note %.4f; jump %.2f to %.2f (%+.1f %%)" % (b[0], n[0], n[0] - b[0], n[2], b[1], n[1], (n[1] / b[1] - 1) * 100))
