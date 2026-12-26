"""Both trees in turn, five times, then the middle ones."""
import os, re, statistics as S, subprocess, sys
E = os.environ; here = os.path.dirname(os.path.abspath(__file__)); got = {}
for i in range(5):
    for name, tree, eng in (("ours", E["HS_W"], E["HS_ENG"]), ("base", E["HS_BASE"], E["HS_BASE_ENG"])):
        p = subprocess.run([sys.executable, here + "/f830d_price.py", tree], env=dict(E, PYTHONPATH=tree + os.pathsep + eng), capture_output=True, text=True, errors="replace")
        line = next((l for l in p.stdout.splitlines() if l.startswith("RESULT")), None)
        print(name, line or (p.stdout + p.stderr)[-1500:], flush=True)
        for k, v in re.findall(r"(pose|move|delete|back|forward) ([\d.]+)", line or ""): got.setdefault(k, {}).setdefault(name, []).append(float(v))
for k, d in got.items():
    a, b = S.median(d["ours"]), S.median(d["base"]); print("RESULT", k, "ours", a, "base", b, "ms more", round(a - b, 2), "%", round(100 * (a / b - 1), 1), flush=True)
