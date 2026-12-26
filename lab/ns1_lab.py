"""ns1_lab.py new | TEST...: the new test on the base and on the cure; or whole test files on the cure"""
import os, re, shutil, subprocess, sys
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
NEW = "test_bl_material_name_back"
def run(tag, tree, eng, t):
    env = dict(os.environ, PYTHONHASHSEED="0", HINDSIGHT_VERIFY="1", PYTHONPATH=tree + os.pathsep + eng)
    f = os.path.join(tree, "tests", t + ".py")
    if not os.path.exists(f): print("RESULT", tag, t, "NO SUCH FILE", flush=True); return
    try:
        p = subprocess.run([sys.executable, f], cwd=tree, env=env, capture_output=True, text=True, errors="replace", timeout=1200); o, rc = p.stdout + p.stderr, p.returncode
    except subprocess.TimeoutExpired as e: o, rc = (e.stdout or b"").decode(errors="replace"), "TIMEOUT"
    print("RESULT", tag, t, "exit", rc, "passed", len(re.findall(r"^\s*(?:PASS|ok)\b", o, re.M)), "failed", len(re.findall(r"^\s*FAIL ", o, re.M)), flush=True)
    for l in [l[:300] for l in o.splitlines() if re.search(r"^product|^\s*FAIL |AssertionError", l)][:8]: print("RESULT   ", l, flush=True)
if sys.argv[1] == "new":
    shutil.copy(os.path.join(W, "tests", NEW + ".py"), os.path.join(B, "tests", NEW + ".py"))
    run("BASE", B, os.environ["HS_BASE_ENG"], NEW); run("CURE", W, os.environ["HS_ENG"], NEW)
else:
    for t in sys.argv[1:]: run("CURE", W, os.environ["HS_ENG"], t)
print("RESULT END", flush=True)
