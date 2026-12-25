"""speed.py: speed1.py five times on each tree, one at a time, the order turned round each time"""
import os, subprocess, sys, statistics as st
HERE = os.path.dirname(os.path.abspath(__file__)); E = os.environ
T = {"base": (E["HS_BASE"], E["HS_BASE_ENG"]), "head": (E["HS_W"], E["HS_ENG"])}
for sc in sys.argv[2:]:
    got = {}
    for i in range(int(sys.argv[1])):
        for t in (list(T) if i % 2 else list(T)[::-1]):
            r = subprocess.run([sys.executable, os.path.join(HERE, "speed1.py"), sc], env=dict(E, PYTHONPATH=os.pathsep.join(T[t])), capture_output=True, text=True, errors="replace")
            rows = [l.split() for l in r.stdout.splitlines() if l.startswith("RESULT")]
            if r.returncode or len(rows) < 5: print("RESULT FAILED", sc, t, r.returncode, (r.stdout + r.stderr)[-600:], flush=True)
            for _, n, v in rows: got.setdefault(n, {}).setdefault(t, []).append(float(v))
    for n, d in got.items():
        b, h = (d.get(k, [0]) for k in ("base", "head")); mb, mh = st.median(b), st.median(h)
        print("RESULT", sc, n, f"base {mb:.2f} {b} head {mh:.2f} {h} {100 * (mh / (mb or 1) - 1):+.1f} %", flush=True)
