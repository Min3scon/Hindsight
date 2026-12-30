# ml_t.py [nocure] PATTERN... : runs the repo's tests whose file name holds a pattern, one short line each
import glob, os, subprocess, sys, tempfile
W = os.environ["HS_W"]; a = sys.argv[1:]
if a[0] == "nocure":
    a.pop(0); f = W + "/hindsight/bl/persistence.py"; t = open(f, encoding="utf-8").read(); assert t.count("datarec.stamp_values(reg.all())") == 1
    open(f, "w", encoding="utf-8").write(t.replace("datarec.stamp_values(reg.all())", "pass"))
if a[0] == "swap":
    a.pop(0); f = W + "/hindsight/bl/runtime.py"; t = open(f, encoding="utf-8").read(); x = "for x, b in ((end, multires._BASE[m]), (snap, bases[m])))"; assert t.count(x) == 1
    open(f, "w", encoding="utf-8").write(t.replace(x, "for x, b in ((snap, bases[m]), (end, multires._BASE[m])))"))
red = 0
for f in sorted({f for p in a for f in glob.glob(W + "/tests/test_*" + p + "*.py")}):
    e = dict(os.environ, PYTHONPATH=W + os.pathsep + os.environ["HS_ENG"], BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    try: r = subprocess.run([sys.executable, f], env=e, cwd=W, capture_output=True, text=True, errors="replace", timeout=900); rc, s = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired: rc, s = "timeout", ""
    red += rc != 0
    print("ML TEST", os.path.basename(f), rc, "" if rc == 0 else [l.strip()[:150] for l in s.splitlines() if "AssertionError" in l or l.startswith(("FAIL", "not ok"))][:3], flush=True)
sys.exit(red > 0)
