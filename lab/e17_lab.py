"""e15_lab.py price N ... | perf | silent | strict | drag | eve TL SEED | evedrag TL SEED : n (HS_W) and b (HS_BASE) in the same part"""
import os, re, statistics as st, subprocess, sys
H = os.path.dirname(os.path.abspath(__file__)); O = os.environ["HS_OUT"]; mode, *a = sys.argv[1:]
T = {"n": (os.environ["HS_W"], os.environ["HS_ENG"]), "b": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
def go(w, *c):
    p = subprocess.run([sys.executable, H + "/e17_who.py", *c], cwd=T[w][0], env=dict(os.environ, HSV=T[w][0], PYTHONHASHSEED="0", PYTHONPATH=os.pathsep.join((*T[w], H))), capture_output=True, text=True, errors="replace")
    f = re.findall(r"RESULT (?:FILE|WRONG TREE) .*", p.stdout); print(w, f[:1] or "NO FILE LINE", flush=True)
    assert f and f[0].startswith("RESULT FILE"), (w, f, p.stdout[-300:] + p.stderr[-300:])
    return p.returncode, p.stdout + p.stderr
if mode == "price":
    for n in a:
        for kind in ("move", "mix"):
            A = {}
            for _ in range(5):
                for w in T:
                    o = go(w, H + "/e17_price.py", n, kind)[1] + go(w, H + "/e17_price.py", n, kind, "drag")[1]
                    m = [("click", *re.findall(r"'jump': ([\d.]+)", o))] + re.findall(r"RESULT (press|frame|release) ([\d.]+)", o)
                    for x, v in m: A.setdefault(x, {"n": [], "b": []})[w].append(float(v))
            for x, J in A.items(): kind = f"{kind.split()[0]} {x}"; m = {w: st.median(v) for w, v in J.items()}; print("MIDDLE", n, kind, m, f"{m['n'] - m['b']:+.2f} ms {100 * (m['n'] / m['b'] - 1):+.1f} %", J, flush=True)
elif mode in ("eve", "evedrag", "evehold"):
    if mode != "eve":
        s = open(H + "/evening4.py").read(); old = "runtime.global_goto(C(), p)"; assert s.count(old) == 1
        open(H + "/evening4.py", "w").write(s.replace(old, ("(lambda c: (setattr(C().scene.hindsight, 'use_global', True), runtime.goto(C(), p, False, c), runtime.goto(C(), p, True, c or True)))([])" if mode == "evedrag" else
            "(setattr(C().scene.hindsight, 'use_global', True), runtime.drag_goto(C(), p // 2, 'slider', True), runtime.drag_goto(C(), p, 'slider', False))")))
    sys.exit(subprocess.run([sys.executable, H + "/ev12_lab.py", "eve", *a, "1"]).returncode)
elif mode == "silent": sys.exit(subprocess.run([sys.executable, H + "/ev12_lab.py", "silent"]).returncode)
else:
    for w in T:
        f = {"strict": H + "/e17_strict.py", "drag": H + "/e15_drag.py", "perf": T[w][0] + "/tests/test_bl_t1_perf.py"}[mode]
        if mode == "drag" and w == "b": continue        # that test file is only on n
        rc, o = go(w, f, *a); open(f"{O}/{w}_{mode}.txt", "w").write(o); print(w, mode, "exit", rc)
        print("\n".join(l[:300] for l in o.splitlines() if re.match(r"\s*(RESULT|SUM|FAIL|PERF|AssertionError|Traceback)", l)), flush=True)
