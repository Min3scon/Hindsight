"""rb3_lab.py suite I N normal|prev | price KIND | ev FIRST LAST EVERY : what a lab part does"""
import concurrent.futures as cf, glob, os, subprocess, sys, time
W, OUT, HERE = os.environ["HS_W"], os.environ["HS_OUT"], os.path.dirname(os.path.abspath(__file__))
def run(cmd, env=None, t=1500):
    try:
        r = subprocess.run(cmd, cwd=W, env=env, capture_output=True, text=True, errors="replace", timeout=t)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        return "timeout", (e.stdout or b"").decode(errors="replace")
if sys.argv[1] == "suite":
    i, n, how = int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    files = sorted(glob.glob(W + "/tests/test_bl_*.py") + glob.glob(W + "/tests/test_core_*.py"))[i::n]
    plain = {k: v for k, v in os.environ.items() if k != "HS_PREVIEWS"}
    env = dict(plain, HS_PREVIEWS="1") if how == "prev" else plain
    red = 0
    with cf.ThreadPoolExecutor(2) as p:
        for f, (rc, o) in zip(files, p.map(lambda f: run([sys.executable, f], env), files)):
            if rc:
                red += 1
                b = os.path.basename(f)
                open(os.path.join(OUT, b + ".txt"), "w", encoding="utf-8").write(o[-60000:])
                print("RESULT RED", how, b, rc, [l[:260] for l in o.splitlines() if l.startswith(("FAIL", "AssertionError"))][:5], flush=True)
    print("RESULT part", how, i, "files", len(files), "red", red, flush=True)
elif sys.argv[1] == "price":
    print(run([sys.executable, HERE + "/rb3_price.py", sys.argv[2]])[1][-3000:], flush=True)
else:
    rc, o = run([sys.executable, HERE + "/rb3_ev.py", *sys.argv[2:]], dict(os.environ, HS_PREVIEWS="1", PYTHONHASHSEED="0"))
    print("\n".join(l for l in o.splitlines() if l.startswith("RESULT")), flush=True)
    print("RESULT ev exit", rc, o[-1500:] if rc else "", flush=True)
