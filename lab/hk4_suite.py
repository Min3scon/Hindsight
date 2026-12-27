"""j2_suite.py I N : every N-th test file (bl and core) of HS_W, two at a time, 1300 s each; RESULT lines; red logs into HS_OUT"""
import concurrent.futures as cf, glob, os, subprocess, sys, time
i, n = map(int, sys.argv[1:3]); W = os.environ["HS_W"]; OUT = os.environ["HS_OUT"]
files = sorted(glob.glob(W + "/tests/test_bl_*.py") + glob.glob(W + "/tests/test_core_*.py"))[i::n]
E = {}
def one(f):
    t = time.time()
    try: r = subprocess.run([sys.executable, f], cwd=W, env=E.get(f), capture_output=True, text=True, errors="replace", timeout=1300); rc, o = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e: rc, o = "timeout", (e.stdout or b"").decode(errors="replace")
    return f, rc, o, time.time() - t
os.environ["HS_PREVIEWS"] = "1"
red = 0
with cf.ThreadPoolExecutor(2) as p:
    for j in cf.as_completed([p.submit(one, f) for f in files]):
        f, rc, o, t = j.result(); b = os.path.basename(f)
        if t > 300: print("SLOW", b, int(t), flush=True)
        if rc:
            red += 1; open(os.path.join(OUT, b + ".txt"), "w", encoding="utf-8").write(o[-60000:])
            E[f] = {k: v for k, v in os.environ.items() if k != "HS_PREVIEWS"}
            print("RESULT RED", "without too" if one(f)[1] else "ONLY WITH PREVIEWS", b, rc, [l[:260] for l in o.splitlines() if l.startswith(("FAIL", "AssertionError"))][:5], flush=True)
print("RESULT part", i, "files", len(files), "red", red, flush=True)
