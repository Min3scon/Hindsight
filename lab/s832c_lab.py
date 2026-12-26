"""s832c_lab.py gaps | tests NAME... | files | sweep MODE GROUP... | price : see handoff.md. Every line to believe starts with RESULT."""
import glob, os, re, shutil, subprocess, sys
E = os.environ; HERE = os.path.dirname(os.path.abspath(__file__)); W, B, O = E["HS_W"], E["HS_BASE"], E["HS_OUT"]
def run(cmd, tree, eng, **more):
    r = subprocess.run([sys.executable, *cmd], cwd=tree, env=dict(E, PYTHONPATH=os.pathsep.join((tree, eng)), PYTHONHASHSEED="0", HINDSIGHT_VERIFY="1", **more), capture_output=True, text=True, errors="replace")
    return r.returncode, r.stdout + r.stderr
what, args = sys.argv[1], sys.argv[2:]
if what in ("gaps", "tests"):
    for t in args or ("test_bl_every_setting", "test_bl_every_setting_fluid"):
        rc, o = run([os.path.join(W, "tests", t + ".py")], W, E["HS_ENG"], RT_OUT=os.path.join(O, t + ".tsv"))
        open(os.path.join(O, t + ".log"), "w", encoding="utf-8").write(o)
        fails = [x[:300] for x in o.splitlines() if re.match(r"\s*(FAIL|RESULT)", x)]
        print("RESULT", t, "exit", rc, "passed", len(re.findall(r"^\s*(?:PASS|ok)\b", o, re.M)), *fails[:12], sep=" | ", flush=True)
if what == "files":       # the base's files, opened by the base too: is the step at opening ours?
    src = open(os.path.join(HERE, "s9_old.py"), encoding="utf-8").read()
    a = 'one("L", "write", g); one("N", "open", g)'
    assert a in src
    p = os.path.join(HERE, "s832c_old.py"); open(p, "w", encoding="utf-8").write(src.replace(a, 'one("L", "write", g); one("L", "open", g); one("N", "open", g)'))
    print(run([p, "files"], W, E["HS_ENG"])[1])
if what == "price":
    for k in ("plain", "physics"): print("\n".join(x for x in run([os.path.join(HERE, "s9_old.py"), "price", k], W, E["HS_ENG"])[1].splitlines() if "RESULT PRICE" in x or "RESULT FROM" in x), flush=True)
if what == "sweep":       # s9_sweep.py with a cure for CompositorNodeImage: the walk names a property the node has only with an image
    src = open(os.path.join(HERE, "s9_sweep.py"), encoding="utf-8").read()
    a = "def turn(todo):\n"
    assert src.count(a) == 1
    src = src.replace(a, a + "    gone = [t[0] for t in todo if not hasattr(t[1](t[2]), t[3])]\n    if gone: print('RESULT GONE', gone, flush=True)\n    todo = [t for t in todo if t[0] not in gone]\n")
    p = os.path.join(HERE, "s832c_sweep.py"); open(p, "w", encoding="utf-8").write(src)
    print(run([p, *args], W, E["HS_ENG"])[1][-6000:])
