"""sess.py PART PARTS: every session of the test file on two trees, one JSON line per session"""
import json, os, subprocess, sys
OUT = os.environ["HS_OUT"]
if sys.argv[1] != "child":
    for name, w, eng in (("product", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ.get("HS_BASE"), os.environ.get("HS_BASE_ENG"))):
        if not w:
            continue
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((eng, w)), TREE=w, TREENAME=name)
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "child", *sys.argv[1:3]], cwd=w, env=env, capture_output=True, text=True, errors="replace", timeout=900)
        o = r.stdout + r.stderr
        open(os.path.join(OUT, name + ".txt"), "w").write(o[-400000:])
        print(name, r.returncode, "\n".join([l for l in o.splitlines() if l.startswith(("RESULT", "FILE"))][-3:]))
    sys.exit()
w = os.environ["TREE"]
path = os.path.join(w, "tests", "test_bl_mesh_own.py")
g = {"__name__": "own", "__file__": path}
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "own_t.py"), encoding="utf-8").read()
exec(compile(src, path, "exec"), g)
import hindsight
print("FILE", hindsight.__file__)
import itertools
both = (False, True)
every = [c for c in itertools.product(g["WAYS"], both, both, both, both, both, ("", "off")) if not c[6] or not c[4] and not c[5]]
part, parts = int(sys.argv[2]), int(sys.argv[3])
n = 0
for i in range(part, len(every), parts):
    c = every[i]
    g["STOPPED"][0] = 0
    try:
        bad = g["session"](*c)
    except Exception as e:
        bad = [f"{type(e).__name__}: {e}"[:200]]
    n += 1
    print("SESSION " + json.dumps([i, " ".join([c[0], c[6], *(t for t, on in zip(("same", "global", "tracked", "z_steps", "shared"), c[1:]) if on)]), g["STOPPED"][0], bad]), flush=True)
print("RESULT", n, "sessions run of", len(every))
