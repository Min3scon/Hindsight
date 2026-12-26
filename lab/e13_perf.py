"""e13_perf.py : test_bl_t1_perf five times on each tree, n and b in turn (so a slow machine hits both); RESULT = every number, and the middle one per tree"""
import os, re, statistics, subprocess, sys
O = os.environ["HS_OUT"]; T = {"n": (os.environ["HS_W"], os.environ["HS_ENG"]), "b": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}; R = {"n": [], "b": []}
for i in range(5):
    for w in ("nb" if i % 2 else "bn"):
        p = subprocess.run([sys.executable, T[w][0] + "/tests/test_bl_t1_perf.py"], env=dict(os.environ, PYTHONHASHSEED="0", PYTHONPATH=os.pathsep.join(T[w])), cwd=T[w][0], capture_output=True, text=True, errors="replace")
        t = p.stdout + p.stderr; open(f"{O}/{w}{i}.txt", "w").write(t)
        l = next((x for x in t.splitlines() if x.startswith("PERF")), ""); R[w].append(l)
        print("RUN", w, i, "exit", p.returncode, l[:900], [x.strip()[:160] for x in t.splitlines() if " ms > " in x][:3], flush=True)
N = {w: [[float(x) for x in re.findall(r"(?<![\w.])\d+\.\d+", l)] for l in R[w]] for w in R}
for w in N: print("RESULT middle", w, [round(statistics.median(c), 2) for c in zip(*N[w])], flush=True)
