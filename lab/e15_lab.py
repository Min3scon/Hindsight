"""e15_lab.py price N ... | perf | silent | strict | drag | eve TL SEED | evedrag TL SEED : n (HS_W) and b (HS_BASE) in the same part"""
import os, re, statistics as st, subprocess, sys
H = os.path.dirname(os.path.abspath(__file__)); O = os.environ["HS_OUT"]; mode, *a = sys.argv[1:]
T = {"n": (os.environ["HS_W"], os.environ["HS_ENG"]), "b": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
def go(w, *c):
    p = subprocess.run([sys.executable, *c], cwd=T[w][0], env=dict(os.environ, HSV=T[w][0], PYTHONHASHSEED="0", PYTHONPATH=os.pathsep.join((*T[w], H))), capture_output=True, text=True, errors="replace")
    return p.returncode, p.stdout + p.stderr
if mode == "price":
    for n in a:
        for kind in ("move", "mix"):
            J = {"n": [], "b": []}
            for _ in range(5):
                for w in T:
                    o = go(w, H + "/e14_price.py", n, kind)[1]; m = re.search(r"'jump': ([\d.]+)", o)
                    J[w].append(float(m[1])) if m else print("NO RESULT", w, n, kind, o[-400:], flush=True)
            if all(J.values()): m = {w: st.median(v) for w, v in J.items()}; print("MIDDLE", n, kind, m, f"{m['n'] - m['b']:+.2f} ms {100 * (m['n'] / m['b'] - 1):+.1f} %", J, flush=True)
elif mode in ("eve", "evedrag"):
    if mode == "evedrag":
        s = open(H + "/evening4.py").read(); old = "runtime.global_goto(C(), p)"; assert s.count(old) == 1
        open(H + "/evening4.py", "w").write(s.replace(old, "(runtime.global_goto(C(), p, False), runtime.global_goto(C(), p, True, True))"))
    sys.exit(subprocess.run([sys.executable, H + "/ev12_lab.py", "eve", *a, "1"]).returncode)
elif mode == "silent": sys.exit(subprocess.run([sys.executable, H + "/ev12_lab.py", "silent"]).returncode)
else:
    for w in T:
        f = {"strict": H + "/e15_strict.py", "drag": H + "/e15_drag.py", "perf": T[w][0] + "/tests/test_bl_t1_perf.py"}[mode]
        if mode == "drag" and w == "b": continue        # that test file is only on n
        rc, o = go(w, f); open(f"{O}/{w}_{mode}.txt", "w").write(o); print(w, mode, "exit", rc)
        print("\n".join(l[:300] for l in o.splitlines() if re.match(r"\s*(RESULT|SUM|FAIL|PERF|AssertionError|Traceback)", l)), flush=True)
