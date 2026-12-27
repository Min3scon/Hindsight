"""rb3_redslab.py FILE..: each test file on HS_BASE and HS_W in turn; which tests fail on which"""
import os, subprocess, sys
for f in sys.argv[1:]:
    for name in ("HS_BASE", "HS_W"):
        tree = os.environ[name]; p = tree + "/tests/test_bl_%s.py" % f
        if not os.path.exists(p): print("RESULT", f, name, "no such file", flush=True); continue
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((tree, os.environ["HS_BASE_ENG" if name == "HS_BASE" else "HS_ENG"])))
        try:
            r = subprocess.run([sys.executable, p], env=env, cwd=tree, capture_output=True, text=True, errors="replace", timeout=700); t, rc = r.stdout + r.stderr, r.returncode
        except subprocess.TimeoutExpired: t, rc = "", "timeout"
        print("RESULT", f, name, "exit", rc, [l[8:260] for l in t.splitlines() if l.startswith("FAILED:")], flush=True)
        if rc: open(os.path.join(os.environ["HS_OUT"], f + name + ".txt"), "w", encoding="utf-8").write(t[-60000:])
