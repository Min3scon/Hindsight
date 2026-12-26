"""one lab part: the test file and the rows on the product, the rows on the base; only the lines that say something"""
import os, subprocess, sys
here, out = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_OUT"]


def go(name, tree, eng, script):
    env = dict(os.environ, HS_TREE=tree, PYTHONPATH=os.pathsep.join((tree, eng)))
    try:
        r = subprocess.run([sys.executable, script], env=env, capture_output=True, text=True, errors="replace", timeout=900, cwd=tree)
        t = r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        t = "TIMEOUT " + str(e.stdout)[-2000:]
    open(os.path.join(out, name + ".txt"), "w").write(t)
    return t


W, B, E, F = (os.environ[k] for k in ("HS_W", "HS_BASE", "HS_ENG", "HS_BASE_ENG"))
if "price" in sys.argv:
    for i in range(5):
        for name, tree, eng in ("new", W, E), ("base", B, F):
            t = go(f"price_{name}{i}", tree, eng, os.path.join(here, "ab3_price.py"))
            print("\n".join(name + " " + x for x in t.splitlines() if x.startswith("RESULT")) or name + t[-600:], flush=True)
    sys.exit()
if "test" in sys.argv:
    for f in sys.argv[2:]:
        t = go(f, W, E, os.path.join(W, "tests", f + ".py"))
        print("TEST", f, *[x for x in t.splitlines() if "FAIL" in x or "Error" in x or "passed" in x or x.startswith("OK")][-8:], sep="\n  ", flush=True)
    sys.exit()
t = go("test", W, E, os.path.join(W, "tests/test_bl_keyed_number.py"))
print("TEST", t[-1500:], flush=True)
rows = {}
for name, tree, eng in ("new", W, E), ("base", B, F):
    t = go("say_" + name, tree, eng, os.path.join(here, "ab3_say.py"))
    for x in t.splitlines():
        if x.startswith("RESULT"):
            if x.count("|") >= 2:
                a, b, c = x[7:].split("|", 2)
                rows.setdefault((a.strip(), b.strip()), {})[name] = c.strip()
            else:
                print(name, x[7:480], flush=True)
for (g, r), d in rows.items():
    n, b = d.get("new"), d.get("base")
    print(g, "|", r, "|", n, "" if n == b else "  <- BASE: %s" % b)
