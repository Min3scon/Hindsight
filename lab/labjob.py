"""labjob.py suite now|base K N | seeds now|base A B | tries now|base | plants"""
import concurrent.futures as cf, glob, os, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); a = sys.argv[1:] if len(sys.argv) > 2 or sys.argv[1:] == ["plants"] else sys.argv[1].split()
NOW, BASE, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
tree = {"now": NOW, "base": BASE}.get(a[1] if len(a) > 1 else "now"); eng = os.environ["HS_ENG" if tree == NOW else "HS_BASE_ENG"]
if tree == BASE: shutil.copy(NOW + "/tests/test_bl_undone_delete.py", BASE + "/tests/test_bl_undone_delete.py")
def run(f, W=tree, limit=900, **k):
    e = dict(os.environ, PYTHONPATH=W + os.pathsep + eng, HS_W=W, PYTHONIOENCODING="utf-8", **k)
    try: p = subprocess.run([sys.executable, f], cwd=W, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit); rc, o = p.returncode, p.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as x: rc, o = "TIMEOUT", (x.stdout or b"").decode("utf-8", "replace")
    return rc, [l[:220] for l in o.splitlines() if l.startswith(("FAIL ", "GENERATOR", "WRONG", "AssertionError"))]
def say(*x): print("RESULT", *a, *x, flush=True)
if a[0] == "suite":
    fs = sorted(glob.glob(tree + "/tests/test_*.py"))[int(a[2])::int(a[3])]
    with cf.ThreadPoolExecutor(3) as ex:
        for f, (rc, o) in zip(fs, ex.map(run, fs)):
            if rc: rc, o = run(f)          # alone once more
            say("ok" if rc == 0 else "RED", os.path.basename(f), rc, "" if rc == 0 else o[:6])
elif a[0] == "seeds":
    r = [(n, n + 5) for n in range(int(a[2]), int(a[3]), 5)]
    with cf.ThreadPoolExecutor(3) as ex:
        for q, (rc, o) in zip(r, ex.map(lambda q: run(tree + "/tests/test_bl_undone_delete.py", HS_SEEDS=f"{q[0]},{q[1]}"), r)):
            say(q, rc, [l for l in o if not l.startswith("FAIL")])
elif a[0] == "tries":
    rc, o = run(HERE + "/tries.py"); say("rc", rc, "red", sum(l.startswith("FAIL ") for l in o), "of 10", o)
else:
    D, R = "/hindsight/bl/datarec.py", "/hindsight/bl/runtime.py"
    for f, x, y in ((D, "        leave_undone(steps)\n", ""), (R, "    datarec.leave_undone([step])\n", ""), (D, "            _read_body(uid, ob)     #", "            pass     #"),
                    (D, "        _MADE.add(uid)\n\n\ndef _scene_deleted", "        pass\n\n\ndef _scene_deleted"), (D, '[(steps[0].extra or {}).get("op", steps[0].seq)]', "None"),
                    ("/hindsight/core/types.py", "self._nbytes = step.nbytes()", "self._nbytes = step.nbytes() + 1")):
        t = open(NOW + f, encoding="utf-8").read()
        if t.count(x) != 1: say("NOT PLANTED", t.count(x), x[:50]); continue
        open(NOW + f, "w", encoding="utf-8").write(t.replace(x, y))
        bad = [l for n in ("test_bl_undone_delete.py", "test_core_store.py") for l in run(NOW + "/tests/" + n)[1] if l.startswith("FAIL ")]
        open(NOW + f, "w", encoding="utf-8").write(t); say("CAUGHT" if bad else "MISSED", repr(x.strip()[:45]), len(bad), bad[:2])
