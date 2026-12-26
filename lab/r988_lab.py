"""r988_lab.py NAME...: r988_a.py in HS_W (join) and HS_BASE; prints counts and only the lines that differ"""
import os, subprocess, sys
E, here = os.environ, os.path.dirname(os.path.abspath(__file__))
def run(w, e, n):
    r = subprocess.run([sys.executable, here + "/r988_a.py", n], cwd=E[w], env=dict(E, PYTHONPATH=os.pathsep.join((E[w], E[e]))), capture_output=True, text=True, errors="replace", timeout=800)
    l = [x[7:] for x in r.stdout.splitlines() if x.startswith("RESULT ")]
    open(os.path.join(E["HS_OUT"], n + "-" + w + ".txt"), "w").write("\n".join(l) + "\nexit %s\n" % r.returncode + r.stderr[-1500:])
    ok = l and os.path.realpath(l[0].split()[1]).startswith(os.path.realpath(E[w]))
    print("PRODUCT", w, l[0] if l else r.stderr[-300:], "RIGHT" if ok else "WRONG TREE", "END" if l and l[-1] == "END" else "NO END exit %s" % r.returncode)
    return l[1:]
bad = lambda l: sum("lost [] made []" not in x and " lost " in x for x in l)
for n in sys.argv[1:]:
    me, base = run("HS_W", "HS_ENG", n), run("HS_BASE", "HS_BASE_ENG", n)
    d = [(a, b) for a, b in zip(me, base) if a != b]
    print("ROW", n, "lines", len(me), len(base), "with lost or made: me", bad(me), "base", bad(base), "differ", len(d), "errors", sum("ERROR" in x for x in me), sum("ERROR" in x for x in base), flush=True)
    for a, b in d[:6]: print("   ME  ", a[:230]); print("   BASE", b[:230], flush=True)
