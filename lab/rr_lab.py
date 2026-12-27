"""rr_lab.py VARIANT FILE..: test files on a copy of a tree with some lines changed.
base = HS_BASE as it is, cure = HS_W, others: see VAR (tree, [(file, old, new)])"""
import os, shutil, subprocess, sys
UPD = "    with _rt().suspended(), contextlib.suppress(Exception):"
VAR = {
    "base": ("HS_BASE", []), "cure": ("HS_W", []),
    "guard": ("HS_W", [("datarec.py", "        bpy.context.view_layer.update()\n    out = {}", "        _rt().IN_HANDLER[0] or bpy.context.view_layer.update()\n    out = {}")]),
    "noupd": ("HS_BASE", [("runtime.py", "            bpy.context.view_layer.update()      # what a script", "            pass      # what a script")]),
    "nogg": ("HS_BASE", [("runtime.py", "if final and not _SUSPEND[0] and commit_waiting():", "if False:")]),
    "noend": ("HS_BASE", [("runtime.py", "settle() and final and datarec.jump_ended", "settle() and False and datarec.jump_ended"),
                          ("runtime.py", "(settle() or more) and final and", "(settle() or more) and False and")]),
}
v, files = sys.argv[1], sys.argv[2:]
src, subs = VAR[v]
tree = os.path.abspath("rr_tree_" + v)
shutil.copytree(os.environ[src], tree, ignore=shutil.ignore_patterns(".git"))
for f, old, new in subs:
    p = tree + "/hindsight/bl/" + f
    t = open(p, encoding="utf-8").read()
    assert t.count(old) == 1, (f, old, t.count(old))
    open(p, "w", encoding="utf-8").write(t.replace(old, new))
env = dict(os.environ, PYTHONPATH=os.pathsep.join((tree, os.environ["HS_BASE_ENG" if src == "HS_BASE" else "HS_ENG"])))
for f in files:
    try:
        r = subprocess.run([sys.executable, "%s/tests/test_bl_%s.py" % (tree, f)], env=env, cwd=tree, capture_output=True, text=True, errors="replace", timeout=700)
        t, rc = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired:
        t, rc = "", "timeout"
    fails = [l[8:200] for l in t.splitlines() if l.startswith("FAILED:")]
    print("RESULT", f, v, "exit", rc, fails, flush=True)
    if rc:
        [print("  WHY", f, v, l[:170]) for l in t.splitlines() if l.startswith("AssertionError")][:4]
        open(os.path.join(os.environ["HS_OUT"], f + "_" + v + ".txt"), "w", encoding="utf-8").write(t[-60000:])
