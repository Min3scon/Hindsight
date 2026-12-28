"""files: the seven files on this version, the journal test on the base and with the cure taken out. prev k/n: whole suite, 5.3 and 4.2 only."""
import os, shutil, subprocess, sys, time
import bpy
E, HERE = os.environ, os.path.dirname(os.path.abspath(__file__))
V = "%d.%d" % bpy.app.version[:2]


def run(name, tree, eng, test):
    t = time.time()
    r = subprocess.run([sys.executable, "tests/" + test + ".py"], cwd=tree, capture_output=True, text=True, errors="replace",
                       env=dict(E, HS_W=tree, HINDSIGHT_VERIFY="1", PYTHONPATH=tree + os.pathsep + eng))
    ls = (r.stdout + r.stderr).splitlines()
    fails = sorted({l.strip()[:150] for l in ls if l.startswith(("FAIL ", "FAILED"))})
    passes = sum(l.startswith(("PASS ", "ok ")) for l in ls)
    print("RESULT", V, name, test, "rc", r.returncode, "pass", passes, "%d s" % (time.time() - t), fails[:6], flush=True)


if sys.argv[1] == "prev":
    if V not in ("5.3", "4.2"):
        print("RESULT", V, "prev: not on this version", flush=True)
        sys.exit(0)
    sys.exit(subprocess.run([sys.executable, HERE + "/typed3_suite.py", sys.argv[2]], env=dict(E, HS_PREVIEWS="1")).returncode)

N, ENG = E["HS_W"], E["HS_ENG"]
for test in ("test_core_journal", "test_core_journal_codec", "test_core_journal_faults", "test_core_journal_orders",
             "test_bl_big_step", "test_bl_crash_damaged", "test_bl_crash_twice"):
    run("ours", N, ENG, test)
run("base", E["HS_BASE"], E["HS_BASE_ENG"], "test_core_journal")
F, P = N + "-fault", "hindsight/core/persist.py"
shutil.copytree(N, F, ignore=shutil.ignore_patterns(".git", "dev", "native", "target"))
s = open(N + "/" + P, encoding="utf8").read()
old = "h and isinstance(p, bytes) and is_wall(p)"
assert s.count(old) == 1
for name, new, test in (("fault: cure out", "h and is_wall(p)", "test_core_journal"), ("fault: never placed", "h and False", "test_bl_big_step")):
    open(F + "/" + P, "w", encoding="utf8").write(s.replace(old, new))
    run(name, F, ENG, test)
print("RESULT END", V, flush=True)
