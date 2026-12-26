"""Parts: test (six versions, both systems; Linux 4.2, 4.5, 5.3 the seven files too) | faults N... | misc (names, library file, files from Windows, price)."""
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
real = sys.platform == "linux" and V in ((5, 3), (4, 2))
new = HERE + "/test_bl_other_slashes.py"       # the changed test goes into both trees
if os.path.exists(new):
    for t in (W, B): shutil.copy(new, t + "/tests")
if mode == "test": one("with", "test_bl_other_slashes.py")
elif mode == "red": one("without", "test_bl_other_slashes.py")
elif mode == "faults" and real: subprocess.run([sys.executable, HERE + "/l901h_f.py", *rest])
elif mode == "misc" and real:
    one("with", "l901j_tex.py")
    for f in ("l901j_lib.py", "l901j_cross.py", "l901i_prop.py"):
        for t in ("without", "with"): one(t, f)
sys.stdout.flush(); os._exit(0)
