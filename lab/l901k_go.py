"""Parts: test | red | table with | table without."""
import os, re, shutil, subprocess, sys, time, bpy
W, B, HERE, V = os.environ["HS_W"], os.environ["HS_BASE"], os.path.dirname(os.path.abspath(__file__)), bpy.app.version[:2]
def one(tag, f, *args):
    tree, eng = (W, "HS_ENG") if tag == "with" else (B, "HS_BASE_ENG")
    env = {**os.environ, "HS_TAG": tag, "PYTHONPATH": tree + os.pathsep + os.environ[eng], "PYTHONIOENCODING": "utf-8"}; a = time.time()
    r = subprocess.run([sys.executable, tree + "/tests/" + f if f.startswith("test_") else HERE + "/" + f, *args], cwd=tree, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    o = r.stdout + r.stderr
    print("SUM", sys.platform, V, tag, f, *args, "exit", r.returncode, "pass", len(re.findall(r"^PASS", o, re.M)), "fail", len(re.findall(r"^FAIL ", o, re.M)), f"{time.time() - a:.0f} s", flush=True)
    for l in re.findall(r"^(?:RESULT|FAIL |AssertionError).*", o, re.M)[:60]: print("SUM   ", l[:500], flush=True)
mode, *rest = sys.argv[1:]
new = HERE + "/test_bl_unseen_change.py"
for t in (W, B): shutil.copy(new, t + "/tests"); shutil.copy(HERE + "/test_bl_other_slashes.py", t + "/tests")
if mode == "test": one("with", "test_bl_unseen_change.py"); one("without", "test_bl_unseen_change.py")
elif mode == "prop":
    for t in ("without", "with"): one(t, "l901k_prop.py")
else: one(rest[0], "l901k_table.py")
sys.stdout.flush(); os._exit(0)
