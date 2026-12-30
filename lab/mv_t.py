# mv_t.py [main] [only=TEST,TEST] PATTERN... : the repo's tests whose name holds a pattern; main = the base commit with this commit's test_bl_multires.py
import glob, os, re, shutil, subprocess, sys, tempfile
a = sys.argv[1:]; W, G = os.environ["HS_W"], os.environ["HS_ENG"]
if a[0] == "main":
    a.pop(0); B = os.environ["HS_BASE"]; shutil.copy(W + "/tests/test_bl_multires.py", B + "/tests/test_bl_multires.py"); W, G = B, os.environ["HS_BASE_ENG"]
if a[0].startswith("only="):
    f = W + "/tests/test_bl_multires.py"; t = open(f, encoding="utf-8").read()
    t, n = re.subn(r"(?s)    for t in \(.*?\):\n        H\.run\(t\)", "    for t in (%s,):\n        H.run(t)" % a.pop(0)[5:], t); assert n == 1; open(f, "w", encoding="utf-8").write(t)
red = 0
for f in sorted({f for p in a for f in glob.glob(W + "/tests/test_*" + p + "*.py")}):
    e = dict(os.environ, PYTHONPATH=W + os.pathsep + G, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    try: r = subprocess.run([sys.executable, f], env=e, cwd=W, capture_output=True, text=True, errors="replace", timeout=1200); rc, s = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired: rc, s = "timeout", ""
    red += rc != 0
    print("ML TEST", os.path.basename(f), rc, flush=True)
    if rc: print("\n".join("ML . " + x.strip()[:420] for x in [l for l in s.splitlines() if re.search("Error|^FAIL|not ok", l)][:4]) or "ML . " + s[-300:].replace("\n", " / "), flush=True)
sys.exit(red > 0)
