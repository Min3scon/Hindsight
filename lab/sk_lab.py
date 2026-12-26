"""sk_lab.py CASES | TESTS name... | PRICE: in HS_W (me) and HS_BASE (base), short rows"""
import glob, os, subprocess, sys
E, here = os.environ, os.path.dirname(os.path.abspath(__file__))
def run(w, *a, t=900):
    e = "HS_ENG" if w == "HS_W" else "HS_BASE_ENG"
    r = subprocess.run([sys.executable, *a], cwd=E[w], env=dict(E, PYTHONPATH=os.pathsep.join((E[w], E[e])), HINDSIGHT_VERIFY="1" if a[0].startswith("tests") else ""), capture_output=True, text=True, errors="replace", timeout=t)
    return r.returncode, r.stdout + r.stderr
if sys.argv[1] == "CASES":
    for w in ("HS_W", "HS_BASE"):
        c, o = run(w, here + "/sk1.py", *sys.argv[2:])
        l = [x[7:] for x in o.splitlines() if x.startswith("RESULT ")]
        print("ROW", w, l[0] if l else o[-500:], l[-1] if l else "")
        for x in l[1:-1]:
            if " ok " not in x: print("  ", w, x[:330])
elif sys.argv[1] == "TESTS":
    for t in sys.argv[2:]:
        c, o = run("HS_W", "tests/%s.py" % t)
        print("ROW", t, "GREEN" if c == 0 else "RED %d" % c, "" if c == 0 else o[-700:], flush=True)
        if c:
            c, o = run("HS_BASE", "tests/%s.py" % t); print("   base", "GREEN" if c == 0 else "RED %d" % c, flush=True)
elif sys.argv[1] == "OLD":
    import runpy; sys.argv = ["of1_lab.py", "keys"]; runpy.run_path(here + "/of1_lab.py", run_name="__main__")
else:
    for _ in range(5):
        for w in ("HS_W", "HS_BASE"):
            c, o = run(w, here + "/sk_price.py"); print("ROW", w, [x for x in o.splitlines() if x.startswith("RESULT")] or o[-400:], flush=True)
print("END")
