"""extra.py WHAT: the other checks, one line RESULT each; the whole output comes back"""
import os, re, shutil, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__)); W, B = os.environ["HS_W"], os.environ["HS_BASE"]
def run(name, w, eng, *a, t=900, **e):
    r = subprocess.run([sys.executable, "-X", "faulthandler", *a], cwd=w, env=dict(os.environ, HS_W=w, PYTHONPATH=os.pathsep.join((eng, w)), **e), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=t)
    o = r.stdout.decode("utf-8", "replace"); open(os.path.join(os.environ["HS_OUT"], name + ".txt"), "w").write(o); return r.returncode, o
for n in os.listdir(W + "/tests"):
    if n.endswith(".py") and not os.path.exists(B + "/tests/" + n): shutil.copy(W + "/tests/" + n, B + "/tests/")
sides = (("product", W, os.environ["HS_ENG"]), ("base", B, os.environ["HS_BASE_ENG"]))
what = sys.argv[1]
if what == "look":
    for who, w, e in sides[:1]:
        shutil.copy(here + "/before_look_t.py", w + "/tests/test_bl_stroke_before_look.py")
        c, o = run("look-" + who, w, e, w + "/tests/test_bl_stroke_before_look.py"); print("RESULT look", who, c, [l[:200] for l in o.splitlines() if " of " in l][-2:], flush=True)
elif what == "min":
    for who, w, e in sides:
        for s in ("", "same"):
            c, o = run(f"min-{who}{s}", w, e, here + "/min_b.py", w, *([s] if s else [])); r = [l for l in o.splitlines() if "| own" in l or " ERR " in l]
            print("RESULT min_b", who, s, c, len(r), "lines", sum("LOST" in l or " ERR " in l for l in r), "wrong", flush=True)
elif what in ("cases", "new7"):
    for n in sys.argv[2:]:
        out = []
        for who, w, e in sides:
            try: c, o = run(f"{what}-{n}-{who}", w, e, f"{here}/{what}.py", w, n, t=300)
            except subprocess.TimeoutExpired: c, o = "TIME", ""
            out.append((c, "\n".join(x[:300] for x in o.splitlines() if x.startswith(("DIAG", "   ", "Fatal")) or "Error" in x)))
        print("RESULT", what, n, "exits", out[0][0], out[1][0], "SAME" if out[0] == out[1] else "OTHER", flush=True)
else:
    a = int(what); c, o = run(f"lost-{a}", W, os.environ["HS_ENG"], here + "/lost.py", *map(str, range(a, a + 10)), HS_TEST_TMP_OWNER=f"l{a}")
    s = [l for l in o.splitlines() if l.startswith("SEED ")]
    print("RESULT lost", c, len(s), "wrong", [l.split()[1] for l in s if not re.search(r"(None|ok)$", l)], "LOST", sum("LOST" in l and not l.rstrip().endswith("LOST []") for l in o.splitlines()), flush=True)
